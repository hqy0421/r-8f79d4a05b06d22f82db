"""Produce a physical-scale cutting sheet from the current assemblable trial."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET

from bookmend.job import Job


def _element(parent, tag, **attributes):
    attrs = {name.replace("_", "-"): str(value) for name, value in attributes.items()}
    return ET.SubElement(parent, tag, attrs)


def _label(parent, x, y, content, size):
    _element(parent, "text", x=x, y=y, font_size=size).text = content


def _punch(group, cx, cy, radius, key):
    """A hole mark at true size; the centre is the existing hole's centre."""
    mark = _element(group, "g", **{"data-punch": key})
    _element(mark, "circle", cx=cx, cy=cy, r=radius, fill="none", stroke="#9c4a34",
             stroke_width="0.3", **{"data-punch-point": key})
    _element(mark, "path", d=f"M {cx - radius - 0.5} {cy} H {cx + radius + 0.5} "
                            f"M {cx} {cy - radius - 0.5} V {cy + radius + 0.5}",
             fill="none", stroke="#9c4a34", stroke_width="0.18")


def _collision(group, cx, cy, label):
    mark = _element(group, "g", **{"data-collision": label})
    _element(mark, "path", d=f"M {cx - 0.8} {cy - 0.8} L {cx + 0.8} {cy + 0.8} "
                            f"M {cx + 0.8} {cy - 0.8} L {cx - 0.8} {cy + 0.8}",
             fill="none", stroke="#b0301f", stroke_width="0.3")


def make_sheet(job: Job) -> str:
    fit = job.preview()
    if not fit.ready:
        raise ValueError("Resolve the trial conflicts before cutting stock.")

    sewing = job.sewing()
    parts = fit.parts
    width = max(140, 16 + sum(max(37, part.width + 8) for part in parts))
    longest = max((part.length for part in parts), default=10)
    unplaced = sewing.unplaced
    height = 49 + longest + (0 if not unplaced else 12 + 4 * len(unplaced))
    svg = ET.Element("svg", {
        "xmlns": "http://www.w3.org/2000/svg",
        "width": f"{width}mm",
        "height": f"{height}mm",
        "viewBox": f"0 0 {width} {height}",
        "font-family": "sans-serif",
    })
    _label(svg, 8, 10, fit.survey.name + " · Repair blanks", 5)
    summary = f"Spine {fit.survey.height} mm / {job.tension} tension"
    if job.reversible:
        summary += " / reversible interface"
    _label(svg, 8, 17, summary, 3)
    if sewing.results:
        _label(svg, 8, 22, f"Reused stitch holes at {sewing.clearance_mm} mm rim clearance: "
                          f"{len(sewing.accepted)} placed / {len(unplaced)} not placed.", 2.6)
    x = 8
    for part in parts:
        group = _element(svg, "g", id=part.key)
        _label(group, x, 25, f"{part.key} · {part.material.key}", 3)
        _label(group, x, 30, f"{part.start}–{part.end} mm on spine", 2.6)
        _element(group, "rect", x=x, y=33, width=part.width, height=part.length,
                 fill="none", stroke="#172d2c", stroke_width="0.25")
        tip = x + part.width / 2
        end = 33 + part.length - 2
        _element(group, "path", d=f"M {tip} 35 V {end} m -1 -1 l 1 1 l 1 -1",
                 fill="none", stroke="#2d6d62", stroke_width="0.3")
        plan = sewing.plan_for(part.key)
        if plan is not None:
            _punches(group, plan, x, 33)
            _collisions(group, plan, x, 33, part)
        x += max(37, part.width + 8)
    y = 33 + longest + 6
    _element(svg, "line", x1=8, y1=y, x2=28, y2=y, stroke="#172d2c", stroke_width="0.3")
    for tick in (8, 28):
        _element(svg, "line", x1=tick, x2=tick, y1=y - 1, y2=y + 1, stroke="#172d2c", stroke_width="0.3")
    _label(svg, 31, y + 1, "20 mm · print at actual size", 3)
    _label(svg, 8, y + 5, "Crosses mark a stitch request that cannot reuse a hole here.", 2.4)
    if unplaced:
        lines = [f"{row.stitch.key} at {row.stitch.position} mm: {row.reason}" for row in unplaced]
        _element(svg, "g", id="unplaced")
        _label(svg, 8, y + 10, "Stitch requests not placed", 2.8)
        for index, line in enumerate(lines):
            _label(svg, 8, y + 14 + 4 * index, line, 2.3)
    ET.indent(svg)
    return ET.tostring(svg, encoding="unicode") + "\n"


def _punches(group, plan, x0, y0):
    for hole, across, along, radius in _punch_points(plan):
        cx, cy = x0 + across, y0 + along
        _punch(group, cx, cy, radius, hole.key)


def _collisions(group, plan, x0, y0, part):
    seen = set()
    for position, across, kind in _collision_points(plan):
        along = position - part.start
        if not (0 <= across <= part.width and 0 <= along <= part.length):
            continue
        spot = (round(across, 1), round(along, 1))
        if spot in seen:
            continue
        seen.add(spot)
        _collision(group, x0 + across, y0 + along, kind)


def _punch_points(plan):
    return tuple(
        (row.hole, row.hole.across, row.hole.position - plan.edge.start, row.hole.radius)
        for row in plan.accepted if row.hole is not None
    )


def _collision_points(plan):
    return tuple((row.position, row.across, row.kind) for row in plan.collisions)


def write_sheet(job: Job, destination: Path) -> None:
    content = make_sheet(job)
    temporary = None
    try:
        with NamedTemporaryFile(
            dir=destination.parent, prefix=".bookmend-", delete=False, mode="w", encoding="utf-8",
        ) as target:
            temporary = Path(target.name)
            target.write(content)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
