"""Old needle holes and the stitch requests that reuse them on a guard edge."""

from dataclasses import dataclass
import csv
import io
import json
import math
from pathlib import Path
import re


# Synthetic sewing rules.  These are physical millimetres, not the µm tension
# reserve used for the dry fit: a reused hole needs a sound rim of guard and leaf
# left between itself, the gap it guards, the guard's free edge and its ends.
SEW_CLEARANCE_MM = {"easy": 2, "normal": 3, "firm": 4}

# A stitch request may only reuse a hole close to where the stitch is wanted.
STITCH_REACH_MM = 6

HOLE_EDGES = ("sound", "split")
MAX_HOLES = 150
MAX_STITCHES = 150
PART_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,31}")
SAMPLE_FILE = Path(__file__).resolve().parents[2] / "samples" / "sewing.json"


def _key(value, label):
    if not isinstance(value, str) or not PART_KEY.fullmatch(value):
        raise ValueError(f"{label} is not a valid key.")
    return value


def _whole(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be a whole number between {low} and {high}.")
    return value


@dataclass(frozen=True)
class Hole:
    """A reusable old needle hole on the bound edge of a leaf."""

    key: str
    position: int
    across: int
    diameter: int
    edge: str

    @property
    def radius(self) -> float:
        return self.diameter / 2

    @property
    def load_bearing(self) -> bool:
        return self.edge == "sound"

    @property
    def start(self) -> float:
        return self.position - self.radius

    @property
    def end(self) -> float:
        return self.position + self.radius


@dataclass(frozen=True)
class Stitch:
    """A place where the conservation sewing wants a stitch."""

    key: str
    position: int


@dataclass(frozen=True)
class GuardEdge:
    """The strip of guard that can carry a reused stitch, with its gap beside it."""

    key: str
    start: int
    end: int
    width: int
    gap_start: int
    gap_end: int
    gap_depth: int

    @classmethod
    def from_part(cls, part, loss):
        return cls(part.key, part.start, part.end, part.width, loss.start, loss.end, loss.depth)

    @property
    def length(self) -> int:
        return self.end - self.start


def make_hole(key, position, across, diameter, edge, height):
    if edge not in HOLE_EDGES:
        raise ValueError("Old hole edge must be sound or split.")
    return Hole(_key(key, "Old hole key"), _whole(position, 0, height, "Old hole position"),
                _whole(across, 0, 1500, "Old hole offset from the bound edge"),
                _whole(diameter, 1, 10, "Old hole diameter"), edge)


def make_stitch(key, position, height):
    return Stitch(_key(key, "Stitch key"), _whole(position, 0, height, "Stitch position"))


def _object(raw, keys, label):
    if not isinstance(raw, dict) or set(raw) != set(keys):
        raise ValueError(f"{label} fields do not match the sewing format.")
    return raw


def holes_from(rows, height):
    if not isinstance(rows, list) or len(rows) > MAX_HOLES:
        raise ValueError(f"Old needle holes must contain at most {MAX_HOLES} items.")
    values = []
    found = set()
    for row in rows:
        _object(row, ("key", "position", "across", "diameter", "edge"), "Old needle hole")
        hole = make_hole(row["key"], row["position"], row["across"], row["diameter"], row["edge"], height)
        if hole.key in found:
            raise ValueError("An old hole key is entered twice.")
        found.add(hole.key)
        values.append(hole)
    return tuple(values)


def stitches_from(rows, height):
    if not isinstance(rows, list) or len(rows) > MAX_STITCHES:
        raise ValueError(f"Stitch requests must contain at most {MAX_STITCHES} items.")
    values = []
    found = set()
    for row in rows:
        _object(row, ("key", "position"), "Stitch request")
        stitch = make_stitch(row["key"], row["position"], height)
        if stitch.key in found:
            raise ValueError("A stitch key is entered twice.")
        found.add(stitch.key)
        values.append(stitch)
    return tuple(values)


def _table(text, header):
    if not isinstance(text, str) or len(text) > 29000:
        raise ValueError("Enter a table of at most 29,000 characters.")
    buffer = io.StringIO(text.removeprefix("﻿"), newline="")
    parser = csv.reader(buffer, strict=True)
    try:
        headings = next(parser, [])
        if [item.strip().lower() for item in headings] != list(header):
            raise ValueError("Expected columns: " + ", ".join(header))
        rows = []
        for row in parser:
            if not row or not any(item.strip() for item in row):
                continue
            if len(row) != len(header):
                raise ValueError(f"Line {parser.line_num} has {len(row)} cells; expected {len(header)}.")
            cleaned = [item.strip() for item in row]
            if any("\n" in cell or "\r" in cell for cell in cleaned):
                raise ValueError(f"Line {parser.line_num} has a line break inside one cell.")
            rows.append((parser.line_num, dict(zip(header, cleaned, strict=True))))
        if not 1 <= len(rows) <= MAX_HOLES:
            raise ValueError(f"The table needs 1 to {MAX_HOLES} data rows.")
        return rows
    except csv.Error as error:
        raise ValueError(f"The sewing CSV is invalid near line {parser.line_num}.") from error


def _whole_cell(cells, name, line):
    value = cells[name]
    if not value or not value.isdigit():
        raise ValueError(f"Line {line}: {name} must be a nonnegative whole number.")
    return int(value)


def holes_csv(text, height):
    rows = _table(text, ("key", "position", "across", "diameter", "edge"))
    return holes_from([
        {"key": cells["key"], "position": _whole_cell(cells, "position", line),
         "across": _whole_cell(cells, "across", line), "diameter": _whole_cell(cells, "diameter", line),
         "edge": cells["edge"]}
        for line, cells in rows
    ], height)


def stitches_csv(text, height):
    rows = _table(text, ("key", "position"))
    return stitches_from([
        {"key": cells["key"], "position": _whole_cell(cells, "position", line)} for line, cells in rows
    ], height)


def csv_holes(holes):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("key", "position", "across", "diameter", "edge"))
    writer.writerows((hole.key, hole.position, hole.across, hole.diameter, hole.edge) for hole in holes)
    return output.getvalue()


def csv_stitches(stitches):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(("key", "position"))
    writer.writerows((stitch.key, stitch.position) for stitch in stitches)
    return output.getvalue()


def load_sewing(name, height):
    """Return the synthetic old holes and stitch requests for a surveyed volume."""
    raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    for row in raw:
        if row.get("survey") == name:
            return holes_from(row["holes"], height), stitches_from(row["stitches"], height)
    return (), ()


def clearance_mm(tension: str) -> int:
    if tension not in SEW_CLEARANCE_MM:
        raise ValueError("Choose a known tension before checking the sewing.")
    return SEW_CLEARANCE_MM[tension]


def rect_distance(along: float, across: float, along0: int, along1: int, across0: int, across1: int) -> float:
    """Shortest distance from a point to an axis-aligned rectangle."""
    dy = 0 if along0 <= along <= along1 else (along0 - along if along < along0 else along - along1)
    dx = 0 if across0 <= across <= across1 else (across0 - across if across < across0 else across - across1)
    return math.hypot(dx, dy)
