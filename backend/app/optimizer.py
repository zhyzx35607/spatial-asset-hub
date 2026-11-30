"""Lexicographic room allocation with hard quota and preservation constraints."""

from collections import defaultdict

import numpy as np
from pydantic import BaseModel, Field
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix, vstack

from .quota_engine import ACTIVE_DEPARTMENT_STATUSES, evaluate_department_quotas


class PlanningConstraints(BaseModel):
    protected_room_ids: list[int] = Field(default_factory=list)
    preserve_public_meetings: bool = True
    cluster_by_floor: bool = True
    allow_release: bool = True
    max_moves: int | None = Field(default=None, ge=0)
    floor_ids: list[int] = Field(default_factory=list)


def optimize_allocation(departments, rooms, constraints=None):
    options = constraints or PlanningConstraints()
    departments = sorted(departments, key=lambda dept: dept["id"])
    rooms = sorted(rooms, key=lambda room: room["id"])
    before = evaluate_department_quotas(departments, rooms)
    quota = {d.department_id: d.standard_quota_sqm for d in before.items}
    protected = set(options.protected_room_ids)
    unknown = protected - {r["id"] for r in rooms}
    if unknown:
        raise ValueError(f"Unknown protected room IDs: {sorted(unknown)}")
    fixed_load = defaultdict(int)
    fixed_floors = set()
    candidates = []

    def area(room):
        return float(room["usable_area_sqm"])

    if set(options.floor_ids) - {r["floor_id"] for r in rooms}:
        raise ValueError("Planning scope contains an unknown floor.")
    if before.over_quota_department_count == 0:
        return dict(before=before, constraints=options, status="optimal", after=before, moves=[])

    for room in rooms:
        dept = room["department_id"]
        active = room["status"] in ACTIVE_DEPARTMENT_STATUSES
        public_meeting = dept is None and any(
            word in room.get("room_type", "").lower() or word in room.get("room_name", "").lower()
            for word in ("meeting", "conference", "会议")
        )
        if (
            room["id"] not in protected
            and (not options.floor_ids or room["floor_id"] in options.floor_ids)
            and not (options.preserve_public_meetings and public_meeting)
            and room["status"] in {"occupied", "reserved", "vacant"}
            and (dept is not None or room["status"] == "vacant")
        ):
            candidates.append(room)
        elif active and dept in quota:
            fixed_load[dept] += area(room)
            fixed_floors.add((dept, room["floor_id"]))

    result_base = dict(before=before, constraints=options)
    if any(fixed_load[d] > capacity + 1e-8 for d, capacity in quota.items()):
        return dict(**result_base, status="infeasible", after=None, moves=[])
    if not candidates or not quota:
        return dict(**result_base, status="optimal", after=before, moves=[])

    objective = []
    assignments = []
    floors = {}
    constraints_rows = []
    dept_terms = defaultdict(dict)
    move_terms = {}
    # One moved room outweighs every possible floor-fragmentation penalty.
    max_floors = len(quota) * len({r["floor_id"] for r in candidates})
    for room in candidates:
        original = room["department_id"]
        targets = list(quota)
        if options.allow_release or original is None:
            targets.append(None)
        assignment = {}
        for dept in targets:
            index = len(objective)
            assignment[dept] = index
            moved = int(dept != original)
            objective.append(moved * (max_floors + 1))
            if moved:
                move_terms[index] = 1
            if dept is None:
                continue
            dept_terms[dept][index] = area(room)
            key = (dept, room["floor_id"])
            if options.cluster_by_floor and key not in fixed_floors:
                if key not in floors:
                    floors[key] = len(objective)
                    objective.append(1)
                constraints_rows.append(({index: 1, floors[key]: -1}, -np.inf, 0))
        assignments.append(assignment)
        constraints_rows.append((dict.fromkeys(assignment.values(), 1), 1, 1))
    for dept, capacity in quota.items():
        constraints_rows.append((dept_terms[dept], -np.inf, capacity - fixed_load[dept]))
    if options.max_moves is not None:
        constraints_rows.append((move_terms, -np.inf, options.max_moves))

    row_indices, columns, coefficients = [], [], []
    for row, (terms, _, _) in enumerate(constraints_rows):
        for column, coefficient in terms.items():
            row_indices.append(row)
            columns.append(column)
            coefficients.append(coefficient)
    count = len(objective)
    matrix = coo_matrix((coefficients, (row_indices, columns)), shape=(len(constraints_rows), count)).tocsc()
    lower = [r[1] for r in constraints_rows]
    upper = [r[2] for r in constraints_rows]
    fixed = np.zeros(count)

    def solve(cost):
        return milp(
            c=cost,
            integrality=np.ones(count),
            bounds=Bounds(fixed, 1),
            constraints=LinearConstraint(matrix, lower, upper),
            options={"mip_rel_gap": 0.0},
        )

    solved = solve(objective)
    if solved.status == 2:
        return dict(**result_base, status="infeasible", after=None, moves=[])
    if not solved.success:
        raise RuntimeError(f"Allocation solver failed: {solved.message}")

    # Keep the primary optimum fixed. In room ID order, prefer retaining the
    # current assignment, then the lowest department ID, then releasing.
    optimum = round(solved.fun)
    matrix = vstack((matrix, np.array([objective])), format="csc")
    lower.append(optimum)
    upper.append(optimum)
    for room, assignment in zip(candidates, assignments):
        original = room["department_id"]
        targets = sorted(assignment, key=lambda dept: (dept != original, dept is None, dept or 0))
        if solved.x[assignment[targets[0]]] < 0.5:
            ranks = np.zeros(count)
            for rank, dept in enumerate(targets):
                ranks[assignment[dept]] = rank
            solved = solve(ranks)
            if not solved.success:
                raise RuntimeError(f"Allocation tie resolution failed: {solved.message}")
        chosen = next(index for index in assignment.values() if solved.x[index] > 0.5)
        fixed[chosen] = 1

    moves = []
    planned = {room["id"]: dict(room) for room in rooms}
    for room, assignment in zip(candidates, assignments):
        department = next(dept for dept, index in assignment.items() if solved.x[index] > 0.5)
        if department != room["department_id"]:
            moves.append(dict(room_id=room["id"], room_code=room["room_code"],
                              floor_id=room["floor_id"], from_department_id=room["department_id"],
                              to_department_id=department, room_version=room["version"],
                              usable_area_sqm=room["usable_area_sqm"]))
            planned[room["id"]].update(department_id=department, status="vacant" if department is None else "occupied")
    after = evaluate_department_quotas(departments, list(planned.values()))
    return dict(**result_base, status="optimal", after=after, moves=moves)
