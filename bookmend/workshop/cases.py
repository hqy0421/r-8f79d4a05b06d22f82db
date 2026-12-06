"""Native dialogs for saving a working case and preparing a survey from field tables."""

from dataclasses import asdict
from datetime import date

from tkinter import ttk

from bookmend.case.documents import CaseNotes, read_notes, write_case
from bookmend.case.intake import csv_text, intake
from bookmend.case.job import Job
from bookmend.case.sewing import csv_holes as sewing_csv_holes, csv_stitches as sewing_csv_stitches
from bookmend.case.sewing import holes_csv, stitches_csv
from bookmend.workshop.panes import Pane


class CoverPane(Pane):
    def __init__(self, owner, job, initial: CaseNotes):
        super().__init__(owner, "Save a repair case",
                         "Store the original survey, working measurements and material choices together.", "760x445")
        self.job = job
        fields = self.row()
        self.number = self.entry(fields, "Accession or case label", initial.accession, 28)
        self.conservator = self.entry(fields, "Conservator", initial.contact, 26)
        self.on = self.entry(fields, "Date (YYYY-MM-DD)", initial.bench_date, 14)
        voice = self.row()
        self.summary = self.entry(voice, "Repair cover note", initial.summary, 74)
        counts = self.row()
        ttk.Label(counts, text=f"{job.original.name} · spine {job.survey.height} mm · {len(job.survey.losses)} marked losses").pack(anchor="w")
        ttk.Label(counts, text="A working case may be saved before it is ready to cut.").pack(anchor="w", pady=5)
        self.commit = self.button(self.row(), "Choose case file and save", self.save, "Export.TButton")

    def save(self):
        data = read_notes(asdict(CaseNotes(self.number.get(), self.conservator.get(), self.on.get(), self.summary.get())))
        path = self.save_file("bookmend-case.json", ".json", "BookMend case")
        if path is None:
            return
        write_case(path, data, self.job)
        self.owner.case_notes = data
        self.owner.notice.set(f"Working case saved as {path.name}.")
        self.notice.set(f"Saved to {path.name}.")


class IntakePane(Pane):
    def __init__(self, owner, original):
        super().__init__(owner, "Survey intake", "Enter exact head-to-tail measurements and leaf references before opening a trial.")
        fields = self.row()
        self.name = self.entry(fields, "Survey title", original.name + " copy", 29)
        self.height = self.entry(fields, "Spine length mm", original.height, 14)
        self.saddle = self.entry(fields, "Saddle width mm", original.saddle, 14)
        self.readings = self.spreadsheet(self.surface, "Clearance measurement table",
                                        csv_text(original, "readings"))
        self.losses = self.spreadsheet(self.surface, "Measured edge losses",
                                      csv_text(original, "losses"))
        controls = self.row()
        self.check = self.button(controls, "Check survey", self.verify)
        self.accept = self.button(controls, "Open as new trial", self.adopt, "Export.TButton")
        self.accept.state(["disabled"])
        self.candidate = None
        self.checked = None
        for editor in (self.readings, self.losses):
            editor.bind("<KeyRelease>", lambda event: self.invalidate(), add="+")
        for field in (self.name, self.height, self.saddle):
            field.trace_add("write", lambda *_: self.invalidate())

    def invalidate(self):
        self.accept.state(["disabled"])
        self.candidate = self.checked = None

    def value(self):
        return (self.name.get(), int(self.height.get()), int(self.saddle.get()),
                self.readings.get("1.0", "end-1c"), self.losses.get("1.0", "end-1c"))

    def verify(self):
        self.invalidate()
        self.checked = self.value()
        self.candidate = intake(*self.checked)
        self.accept.state(["!disabled"])
        self.notice.set(f"Checked {len(self.candidate.readings)} clearance intervals and {len(self.candidate.losses)} losses.")

    def adopt(self):
        if self.candidate is None or self.value() != self.checked:
            raise ValueError("Check the current measurements before opening a trial.")
        job = Job(self.candidate, dict(self.owner.catalog))
        self.owner.install_job(job, CaseNotes(self.candidate.name, "", date.today().isoformat(), ""))
        self.destroy()


class SewingPane(Pane):
    def __init__(self, owner, job):
        super().__init__(owner, "Old needle holes and stitch requests",
                         "Choose load-bearing old holes for the conservation sewing and check each "
                         "request against the gap and the guard's free edge.")
        self.job = job
        self.height = job.survey.height
        self.holes = self.spreadsheet(self.surface, "Old needle holes (key, position, across, diameter, edge)",
                                      sewing_csv_holes(job.holes))
        self.stitches = self.spreadsheet(self.surface, "Stitch requests (key, position)",
                                         sewing_csv_stitches(job.stitches))
        controls = self.row()
        self.check = self.button(controls, "Check against guard edges", self.verify, "Export.TButton")
        self.accept = self.button(controls, "Use in this trial", self.adopt)
        self.accept.state(["disabled"])
        self.candidate = None
        self.checked = None
        for editor in (self.holes, self.stitches):
            editor.bind("<KeyRelease>", lambda event: self.invalidate(), add="+")

    def invalidate(self):
        self.accept.state(["disabled"])
        self.candidate = self.checked = None

    def value(self):
        return self.holes.get("1.0", "end-1c"), self.stitches.get("1.0", "end-1c")

    def verify(self):
        self.invalidate()
        self.checked = self.value()
        self.candidate = (holes_csv(self.checked[0], self.height), stitches_csv(self.checked[1], self.height))
        self.notice.set(f"Checked {len(self.candidate[0])} old holes and {len(self.candidate[1])} stitch requests.")

    def adopt(self):
        if self.candidate is None or self.value() != self.checked:
            raise ValueError("Check the current tables before using them.")
        self.job.set_sewing(*self.candidate)
        self.owner._refresh()
        self.destroy()
