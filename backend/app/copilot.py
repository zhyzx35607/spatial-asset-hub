"""Compile planning instructions and stage version-checked allocation drafts."""

import json
import os
import re

import httpx
from fastapi import HTTPException

from .optimizer import PlanningConstraints
from .schemas import WorkflowCreateRequest, WorkflowType
from .workflows import check_rbac, create_workflow_order


def parse_constraints(prompt, rooms, base=None):
    options = (base or PlanningConstraints()).model_dump()
    text = prompt.lower()
    if re.search(r"不(?:得|要|允许)?腾退|no releases?|do not release", text):
        options["allow_release"] = False
    if re.search(r"不(?:必|用|要)聚拢|不限制楼层|no clustering|ignore floors", text):
        options["cluster_by_floor"] = False
    if re.search(r"保留.{0,12}会议室|preserve.{0,20}meeting", text):
        options["preserve_public_meetings"] = True
    if match := re.search(r"(?:至多|最多搬迁|最多移动|最多|不超过|max(?:imum)?(?: of)?|at most)\s*(\d+)", text):
        options["max_moves"] = int(match[1])
    for segment in re.split(r"[，。;；\n]", text):
        if re.search(r"保留|保护|锁定|keep|protect|preserve", segment):
            options["protected_room_ids"].extend(
                room["id"] for room in rooms
                if re.search(rf"(?<![\w-]){re.escape(room['room_code'].lower())}(?![\w-])", segment, re.ASCII)
            )
        if match := re.search(r"(?:floor ids?|楼层编号)\s*[:：]?\s*(\d+(?:\s*[/ ]\s*\d+)*)", segment):
            options["floor_ids"].extend(int(value) for value in re.findall(r"\d+", match[1]))
    for key in ("protected_room_ids", "floor_ids"):
        options[key] = sorted(set(options[key]))
    return PlanningConstraints.model_validate(options)


def compile_constraints(prompt, rooms, base=None, use_llm=False):
    rules = parse_constraints(prompt, rooms, base)
    if not use_llm:
        return rules
    endpoint = os.environ.get("PLANNING_LLM_BASE_URL")
    model = os.environ.get("PLANNING_LLM_MODEL")
    if not endpoint or not model:
        raise ValueError("The planning LLM adapter is not configured.")
    key = os.environ.get("PLANNING_LLM_API_KEY")
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    response = httpx.post(
        endpoint.rstrip("/") + "/chat/completions",
        headers=headers, timeout=20,
        json={
            "model": model, "temperature": 0, "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Extract planning constraints as JSON using this schema: "
                 + json.dumps(PlanningConstraints.model_json_schema())},
                {"role": "user", "content": json.dumps({
                    "instruction": prompt,
                    "rooms": [[r["id"], r["room_code"], r["floor_id"]] for r in rooms],
                }, ensure_ascii=False)},
            ],
        },
    )
    response.raise_for_status()
    extracted = PlanningConstraints.model_validate_json(response.json()["choices"][0]["message"]["content"])
    # Explicit and rule-based protections remain in effect when the adapter is enabled.
    limits = [limit for limit in (rules.max_moves, extracted.max_moves) if limit is not None]
    return rules.model_copy(update={
        "protected_room_ids": sorted(set(rules.protected_room_ids + extracted.protected_room_ids)),
        "floor_ids": rules.floor_ids or extracted.floor_ids,
        "allow_release": rules.allow_release and extracted.allow_release,
        "max_moves": min(limits, default=None),
    })


def stage_allocations(conn, moves, actor, role, reason="空间调配"):
    check_rbac(role, "create")
    orders = []
    for move in moves:
        room = conn.execute("SELECT * FROM rooms WHERE id = ?", (move.room_id,)).fetchone()
        if room is None or room["version"] != move.room_version:
            raise HTTPException(409, f"Room {move.room_id} changed after preview.")
        if conn.execute(
            "SELECT 1 FROM workflow_orders WHERE room_id = ? AND workflow_type = 'usage_allocation' "
            "AND status IN ('draft','submitted','approved')", (move.room_id,),
        ).fetchone():
            raise HTTPException(409, f"Room {move.room_id} already has an active allocation order.")
        request = WorkflowCreateRequest(
            workflow_type=WorkflowType.USAGE_ALLOCATION,
            title=f"空间调配 · {room['room_code']}"[:160],
            room_id=move.room_id,
            target_department_id=move.to_department_id,
            applicant=actor[:64] if len(actor) >= 2 else "planner",
            reason=reason[:800],
            payload={"allocation_mode": "release" if move.to_department_id is None else "assign",
                     "expected_room_version": move.room_version},
        )
        orders.append(create_workflow_order(conn, request, actor=actor, actor_role=role))
    return orders
