"""Reuse of old needle holes for stitch requests on accepted guards."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET

from bookmend.case.documents import CaseNotes, open_case, write_case
from bookmend.case.job import Job
from bookmend.case.survey import load_bench
from bookmend.case.sewing import (
    SEW_CLEARANCE_MM, clearance_mm, csv_holes, csv_stitches, holes_csv, load_sewing, stitches_csv,
)
from bookmend.desktop import BenchWindow
from bookmend.worksheet import make_sheet


NS = {"s": "http://www.w3.org/2000/svg"}


class SewingPlannerTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.surveys = load_bench()
        self.job = Job(self.surveys[0], self.catalog)

    def test_clearance_follows_tension_and_tighter_rejects_more(self):
        report = self.job.sewing()
        self.assertEqual(report.clearance_mm, SEW_CLEARANCE_MM["normal"])
        self.job.configure("tissue", "firm", True)
        tighter = self.job.sewing()
        self.assertEqual(tighter.clearance_mm, SEW_CLEARANCE_MM["firm"])
        self.assertLess(len(tighter.accepted), len(report.accepted))
        with self.assertRaises(ValueError):
            clearance_mm("gentle")

    def test_only_sound_holes_are_punched_and_no_hole_serves_two_stitches(self):
        report = self.job.sewing()
        punched = {row.hole.key for row in report.accepted}
        self.assertEqual(len(punched), len(report.accepted))
        for row in report.accepted:
            self.assertEqual(row.hole.edge, "sound")
        for row in report.results:
            if row.hole is not None:
                self.assertNotEqual(row.hole.edge, "split")

    def test_split_rim_and_shared_hole_are_reported_with_positions(self):
        report = self.job.sewing()
        kinds = {row.kind for row in report.collisions}
        self.assertIn("cracked rim", kinds)
        self.assertIn("hole already used", kinds)
        for row in report.collisions:
            self.assertGreaterEqual(row.position, 0)
            self.assertLessEqual(row.position, self.job.survey.height)
            self.assertIn(row.kind, {"cracked rim", "gap rim", "free edge", "outside guard edge",
                                     "hole already used"})

    def test_gap_and_free_edge_clearance_values_are_measured(self):
        report = self.job.sewing()
        measured = [row for row in report.collisions if row.kind in ("gap rim", "free edge")]
        self.assertTrue(measured)
        for row in measured:
            self.assertIsNotNone(row.margin_mm)
            self.assertLess(row.margin_mm, report.clearance_mm)

    def test_collision_positions_lie_next_to_the_spot_on_the_guard(self):
        report = self.job.sewing()
        for row in report.collisions:
            near = [candidate for candidate in report.collisions
                    if candidate.stitch_key == row.stitch_key]
            self.assertTrue(any(abs(candidate.position - row.position) <= 6 for candidate in near))

    def test_every_request_is_either_placed_or_listed(self):
        report = self.job.sewing()
        self.assertEqual(len(report.accepted) + len(report.unplaced), len(self.job.stitches))
        for row in report.unplaced:
            self.assertTrue(row.reason)


class SewingSheetTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.surveys = load_bench()
        self.job = Job(self.surveys[0], self.catalog)

    def test_punch_marks_match_the_passed_stitches_at_scale(self):
        report = self.job.sewing()
        tree = ET.fromstring(make_sheet(self.job))
        marks = tree.findall(".//s:circle[@data-punch-point]", NS)
        self.assertEqual({mark.attrib["data-punch-point"] for mark in marks},
                         {row.hole.key for row in report.accepted})
        for plan in report.plans:
            group = next(part for part in tree.findall("s:g", NS) if part.attrib.get("id") == plan.edge.key)
            rect = group.find("s:rect", NS)
            left, top = float(rect.attrib["x"]), float(rect.attrib["y"])
            for row in plan.accepted:
                mark = next(circle for circle in group.findall(".//s:circle", NS)
                            if circle.attrib["data-punch-point"] == row.hole.key)
                self.assertAlmostEqual(float(mark.attrib["cx"]) - left, row.hole.across, places=6)
                self.assertAlmostEqual(float(mark.attrib["cy"]) - top, row.hole.position - plan.edge.start, places=6)
                self.assertAlmostEqual(float(mark.attrib["r"]), row.hole.radius, places=6)

    def test_unplaced_requests_are_named_on_the_sheet(self):
        report = self.job.sewing()
        self.assertTrue(report.unplaced)
        text = make_sheet(self.job)
        tree = ET.fromstring(text)
        self.assertIsNotNone(tree.find("s:g[@id='unplaced']", NS))
        for row in report.unplaced:
            self.assertIn(row.stitch.key, text)

    def test_sheet_stays_blocked_while_the_dry_fit_is_blocked(self):
        previous = self.job.sewing().accepted
        self.job.change_guard("G06", 70, 80, 9, "strong", 6)
        with self.assertRaises(ValueError):
            make_sheet(self.job)
        self.job.configure("tissue", "normal", True)
        self.job.change_guard("G06", 45, 69, 3, "kozo", 5)
        self.assertEqual(len(self.job.sewing().accepted), len(previous))


class SewingCaseTests(unittest.TestCase):
    def setUp(self):
        self.catalog, self.surveys = load_bench()
        self.job = Job(self.surveys[0], self.catalog)

    def test_case_keeps_old_holes_and_stitch_requests(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sewing-case.json"
            notes = CaseNotes("Archive 203", "Bench worker", "2026-12-04", "")
            write_case(path, notes, self.job)
            cover, restored = open_case(path)
            self.assertEqual(cover, notes)
            self.assertEqual(restored.holes, self.job.holes)
            self.assertEqual(restored.stitches, self.job.stitches)
            self.assertEqual(restored.sewing(), self.job.sewing())

    def test_csv_round_trip_rejects_bad_positions(self):
        holes, stitches = load_sewing("Estuary ledger", 180)
        parsed = holes_csv(csv_holes(holes), 180)
        self.assertEqual(parsed, holes)
        parsed = stitches_csv(csv_stitches(stitches), 180)
        self.assertEqual(parsed, stitches)
        with self.assertRaises(ValueError):
            holes_csv(csv_holes(holes).replace("H01,41,2,2,sound", "H01,999,2,2,sound"), 180)
        with self.assertRaises(ValueError):
            stitches_csv("key,position\nX01,181\n", 180)


class SewingDesktopTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.window = BenchWindow(self.root)
        self.root.update()

    def test_map_marks_punches_and_names_collision_on_click(self):
        window = self.window
        window._refresh()
        punches = window.canvas.find_withtag("punch")
        collisions = window.canvas.find_withtag("collision")
        self.assertTrue(punches)
        self.assertTrue(collisions)
        first = next(row for row in window.sewing.unplaced)
        left, span = window._axis()
        x = round(left + span * first.stitch.position / window.fit.survey.height)
        window.canvas.event_generate("<Button-1>", x=x, y=123)
        self.root.update()
        self.assertIn("cannot reuse", window.notice.get())


if __name__ == "__main__":
    unittest.main()
