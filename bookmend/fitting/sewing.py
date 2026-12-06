"""Reuse load-bearing old holes for stitch requests on proposed guard edges."""

from dataclasses import dataclass

from bookmend.case.sewing import (
    STITCH_REACH_MM,
    GuardEdge,
    Hole,
    Stitch,
    clearance_mm,
    rect_distance,
)


@dataclass(frozen=True)
class Collision:
    """A physical spot on the guard where a stitch cannot be carried."""

    stitch_key: str
    hole_key: str | None
    position: int
    across: int
    kind: str
    margin_mm: float | None
    need_mm: int


@dataclass(frozen=True)
class StitchResult:
    stitch: Stitch
    edge_key: str | None
    hole: Hole | None
    accepted: bool
    gap_mm: float | None
    free_mm: float | None
    reason: str

    @property
    def point(self) -> int | None:
        """Where the thread actually passes when accepted: the reused hole centre."""
        return self.hole.position if self.accepted and self.hole is not None else None


@dataclass(frozen=True)
class SewingPlan:
    edge: GuardEdge
    clearance_mm: int
    results: tuple[StitchResult, ...]
    collisions: tuple[Collision, ...]

    @property
    def accepted(self) -> tuple[StitchResult, ...]:
        return tuple(row for row in self.results if row.accepted)

    @property
    def unplaced(self) -> tuple[StitchResult, ...]:
        return tuple(row for row in self.results if not row.accepted)

    @property
    def punches(self) -> tuple[Hole, ...]:
        return tuple(row.hole for row in self.accepted if row.hole is not None)


@dataclass(frozen=True)
class SewingReport:
    tension: str
    clearance_mm: int
    holes: tuple[Hole, ...]
    plans: tuple[SewingPlan, ...]
    results: tuple[StitchResult, ...]
    collisions: tuple[Collision, ...]

    @property
    def punches(self) -> tuple[Hole, ...]:
        return tuple(hole for plan in self.plans for hole in plan.punches)

    @property
    def accepted(self) -> tuple[StitchResult, ...]:
        return tuple(row for row in self.results if row.accepted)

    @property
    def unplaced(self) -> tuple[StitchResult, ...]:
        return tuple(row for row in self.results if not row.accepted)

    @property
    def ready(self) -> bool:
        return bool(self.accepted) and not self.unplaced

    def plan_for(self, key):
        return next((plan for plan in self.plans if plan.edge.key == key), None)

    def collision_at(self, position, across):
        """Collisions nearest a picked spot on the guard, for the bench map."""
        return tuple(
            row for row in self.collisions
            if abs(row.position - position) <= 2 and abs(row.across - across) <= 3
        )


def _measure(edge, hole):
    """Net rim: the hole edge to the measured gap, and to the guard's free edge."""
    radius = hole.radius
    gap = rect_distance(hole.position, hole.across, edge.gap_start, edge.gap_end, 0, edge.gap_depth) - radius
    free = edge.width - hole.across - radius
    return gap, free


def _inside(edge, hole):
    return edge.start <= hole.start and hole.end <= edge.end


def _candidate(hole, stitch):
    return abs(hole.position - stitch.position) <= STITCH_REACH_MM


def _plan_edge(edge, holes, stitches, need, used) -> SewingPlan:
    results = []
    collisions = []
    for stitch in sorted(stitches, key=lambda row: (row.position, row.key)):
        nearby = sorted(
            (hole for hole in holes if _candidate(hole, stitch)),
            key=lambda hole: (abs(hole.position - stitch.position), hole.key),
        )
        placed = None
        note = ""
        for hole in nearby:
            kind, margin = _blocked(edge, hole, need, used)
            if kind:
                collisions.append(Collision(stitch.key, hole.key, hole.position, hole.across, kind, margin, need))
                note = note or _REASONS[kind]
                continue
            placed = (hole, *_measure(edge, hole))
            break
        if placed is not None:
            used.add(placed[0].key)
            results.append(StitchResult(stitch, edge.key, placed[0], True,
                                        round(placed[1], 1), round(placed[2], 1), ""))
        else:
            if not nearby or not note:
                note = "No reusable old hole is within reach of this stitch."
            results.append(StitchResult(stitch, edge.key, None, False, None, None, note))
    return SewingPlan(edge, need, tuple(results), tuple(collisions))


_REASONS = {
    "cracked rim": "The nearest old hole has a cracked rim.",
    "outside guard edge": "The nearest old hole does not lie fully on the guard edge.",
    "hole already used": "The nearest reusable hole already carries another stitch.",
    "gap rim": "The hole rim is too close to the measured gap.",
    "free edge": "The hole rim is too close to the guard's free edge.",
}


def _blocked(edge, hole, need, used):
    """Return (reason, measured rim) when this hole cannot serve, else (None, None)."""
    if not hole.load_bearing:
        return "cracked rim", None
    if not _inside(edge, hole):
        return "outside guard edge", None
    if hole.key in used:
        return "hole already used", None
    gap, free = _measure(edge, hole)
    if gap < need:
        return "gap rim", round(gap, 1)
    if free < need:
        return "free edge", round(free, 1)
    return None, None


def plan_sewing(edges, holes, stitches, tension) -> SewingReport:
    need = clearance_mm(tension)
    edges = tuple(edges)
    assigned = {}
    for stitch in stitches:
        covering = [edge for edge in edges if edge.start <= stitch.position <= edge.end]
        if not covering:
            continue
        edge = min(covering, key=lambda row: (abs(stitch.position - (row.gap_start + row.gap_end) / 2), row.key))
        assigned.setdefault(edge.key, []).append(stitch)

    plans = []
    used = set()
    for edge in edges:
        if edge.key in assigned:
            plans.append(_plan_edge(edge, holes, assigned[edge.key], need, used))

    covered = {stitch.key for edge in edges for stitch in assigned.get(edge.key, ())}
    results = [
        StitchResult(stitch, None, None, False, None, None, "No accepted guard edge covers this stitch position.")
        for stitch in stitches if stitch.key not in covered
    ]
    for plan in plans:
        results.extend(plan.results)
    results.sort(key=lambda row: (row.stitch.position, row.stitch.key))
    collisions = tuple(row for plan in plans for row in plan.collisions)
    return SewingReport(tension, need, tuple(holes), tuple(plans), tuple(results), collisions)


def edges_from_fit(fit) -> tuple[GuardEdge, ...]:
    """Accepted guard edges in the current dry fit, with their measured gaps."""
    guards = {part.key: part for part in fit.parts if part.role == "guard" and not part.problems}
    edges = []
    for loss in fit.survey.losses:
        part = guards.get(loss.key)
        if part is not None:
            edges.append(GuardEdge.from_part(part, loss))
    return tuple(edges)


def from_fit(fit, holes, stitches, tension) -> SewingReport:
    return plan_sewing(edges_from_fit(fit), holes, stitches, tension)


def punch_points(plan: SewingPlan):
    """True-size marks on the guard blank: across the guard, along from its head."""
    return tuple(
        (row.hole, row.hole.across, row.hole.position - plan.edge.start, row.hole.radius)
        for row in plan.accepted if row.hole is not None
    )


def collision_points(plan: SewingPlan):
    """Spots on the guard where a rejected hole rim is too close to a boundary."""
    return tuple((row.position, row.across, row.kind) for row in plan.collisions
                 if row.kind in ("gap rim", "free edge"))

