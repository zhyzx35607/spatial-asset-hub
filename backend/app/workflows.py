"""Five-Lifecycle Spatial Asset Workflow State Machine, RBAC & Optimistic Locking.

Lifecycle Workflow Types:
1. `ownership_registration` - Property certificate & ownership mode change
2. `space_configuration`    - Room function, workstation capacity & reserved configuration
3. `usage_allocation`       - Department assignment / release of office or lab space
4. `maintenance_order`      - Facility repair dispatch & restoration
5. `asset_disposal`         - External lease-out, lending, or asset retirement

State Machine:
- `draft`     --(submit)-->  `submitted`
- `submitted` --(approve)--> `approved`
- `submitted` --(reject)-->  `rejected`
- `approved`  --(execute)--> `executed` (atomically mutates target room ledger + increments room version)

Security & Concurrency:
- Strict RBAC per action (`auditor` is strictly read-only; `requester` may create/submit; `manager`/`admin` approve/reject/execute).
- Integer `version` optimistic lock on `workflow_orders`: stale `expected_version` raises HTTP 409 Conflict.
- Append-only `audit_logs` records every creation and state transition with actor, role, status delta, and room ledger diff.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from .analytics import capture_utilization
from .schemas import (
    AuditLogOut,
    OwnershipType,
    Role,
    RoomStatus,
    WorkflowCreateRequest,
    WorkflowOrderOut,
    WorkflowStatus,
    WorkflowTransitionRequest,
    WorkflowType,
)

ACTION_TARGET_STATUS: dict[str, WorkflowStatus] = {
    "submit": WorkflowStatus.SUBMITTED,
    "approve": WorkflowStatus.APPROVED,
    "reject": WorkflowStatus.REJECTED,
    "execute": WorkflowStatus.EXECUTED,
}

ALLOWED_TRANSITIONS: dict[tuple[WorkflowStatus, str], WorkflowStatus] = {
    (WorkflowStatus.DRAFT, "submit"): WorkflowStatus.SUBMITTED,
    (WorkflowStatus.SUBMITTED, "approve"): WorkflowStatus.APPROVED,
    (WorkflowStatus.SUBMITTED, "reject"): WorkflowStatus.REJECTED,
    (WorkflowStatus.APPROVED, "execute"): WorkflowStatus.EXECUTED,
}

ACTION_PERMISSIONS: dict[str, set[Role]] = {
    "create": {Role.ADMIN, Role.MANAGER, Role.REQUESTER},
    "submit": {Role.ADMIN, Role.MANAGER, Role.REQUESTER},
    "approve": {Role.ADMIN, Role.MANAGER},
    "reject": {Role.ADMIN, Role.MANAGER},
    "execute": {Role.ADMIN, Role.MANAGER},
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_rbac(role: Role, action: str) -> None:
    allowed = ACTION_PERMISSIONS.get(action, set())
    if role not in allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{role.value}' is not authorized to perform '{action}'.",
        )


def _append_audit_log(
    conn: sqlite3.Connection,
    *,
    entity_type: str,
    entity_id: int,
    workflow_no: str | None,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor: str,
    actor_role: Role,
    version_snapshot: int,
    comment: str,
    diff: dict[str, Any],
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (
            entity_type, entity_id, workflow_no, action,
            from_status, to_status, actor, actor_role,
            version_snapshot, comment, diff_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            entity_id,
            workflow_no,
            action,
            from_status,
            to_status,
            actor,
            actor_role.value,
            version_snapshot,
            comment,
            json.dumps(diff, ensure_ascii=False),
            created_at,
        ),
    )


def _fetch_workflow_out(conn: sqlite3.Connection, order_id: int) -> WorkflowOrderOut:
    row = conn.execute(
        """
        SELECT
            w.*,
            r.room_code,
            r.room_name,
            d.name AS target_department_name
        FROM workflow_orders w
        JOIN rooms r ON r.id = w.room_id
        LEFT JOIN departments d ON d.id = w.target_department_id
        WHERE w.id = ?
        """,
        (order_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Workflow order {order_id} not found.")
    return WorkflowOrderOut(
        id=int(row["id"]),
        workflow_no=str(row["workflow_no"]),
        workflow_type=WorkflowType(row["workflow_type"]),
        title=str(row["title"]),
        room_id=int(row["room_id"]),
        room_code=str(row["room_code"]),
        room_name=str(row["room_name"]),
        target_department_id=(
            int(row["target_department_id"]) if row["target_department_id"] is not None else None
        ),
        target_department_name=(
            str(row["target_department_name"])
            if row["target_department_name"] is not None
            else None
        ),
        status=WorkflowStatus(row["status"]),
        applicant=str(row["applicant"]),
        approver=str(row["approver"]) if row["approver"] is not None else None,
        reason=str(row["reason"]),
        payload=json.loads(row["payload_json"] or "{}"),
        version=int(row["version"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def create_workflow_order(
    conn: sqlite3.Connection,
    req: WorkflowCreateRequest,
    *,
    actor: str,
    actor_role: Role,
) -> WorkflowOrderOut:
    check_rbac(actor_role, "create")

    room_row = conn.execute("SELECT id, room_code FROM rooms WHERE id = ?", (req.room_id,)).fetchone()
    if room_row is None:
        raise HTTPException(status_code=404, detail=f"Room {req.room_id} does not exist.")

    if req.workflow_type == WorkflowType.USAGE_ALLOCATION:
        if req.payload.get("expected_room_version") is not None and conn.execute(
            "SELECT 1 FROM workflow_orders WHERE room_id = ? AND workflow_type = 'usage_allocation' "
            "AND status IN ('draft', 'submitted', 'approved')",
            (req.room_id,),
        ).fetchone():
            raise HTTPException(409, "Room already has an active allocation order.")
        expected_version = req.payload.get("expected_room_version")
        if expected_version is not None:
            current = conn.execute("SELECT version FROM rooms WHERE id = ?", (req.room_id,)).fetchone()
            if current["version"] != expected_version:
                raise HTTPException(409, "Room changed after allocation preview.")

    if req.target_department_id is not None:
        dept_row = conn.execute(
            "SELECT id FROM departments WHERE id = ?", (req.target_department_id,)
        ).fetchone()
        if dept_row is None:
            raise HTTPException(
                status_code=404,
                detail=f"Target department {req.target_department_id} does not exist.",
            )

    if req.workflow_type == WorkflowType.USAGE_ALLOCATION and req.target_department_id is None:
        action_mode = req.payload.get("allocation_mode", "assign")
        if action_mode != "release":
            raise HTTPException(
                status_code=422,
                detail="usage_allocation requires target_department_id unless payload.allocation_mode == 'release'.",
            )

    now = utc_now_iso()
    seq = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM workflow_orders").fetchone()[
        "next_id"
    ]
    prefix_map = {
        WorkflowType.OWNERSHIP_REGISTRATION: "OWN",
        WorkflowType.SPACE_CONFIGURATION: "CFG",
        WorkflowType.USAGE_ALLOCATION: "ALC",
        WorkflowType.MAINTENANCE_ORDER: "MNT",
        WorkflowType.ASSET_DISPOSAL: "DSP",
    }
    workflow_no = f"WF-{prefix_map[req.workflow_type]}-2026{int(seq):04d}"
    initial_status = WorkflowStatus.SUBMITTED if req.auto_submit else WorkflowStatus.DRAFT

    cur = conn.execute(
        """
        INSERT INTO workflow_orders (
            workflow_no, workflow_type, title, room_id, target_department_id,
            status, applicant, reason, payload_json, version, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            workflow_no,
            req.workflow_type.value,
            req.title,
            req.room_id,
            req.target_department_id,
            initial_status.value,
            req.applicant or actor,
            req.reason,
            json.dumps(req.payload, ensure_ascii=False),
            now,
            now,
        ),
    )
    order_id = int(cur.lastrowid)

    _append_audit_log(
        conn,
        entity_type="workflow_order",
        entity_id=order_id,
        workflow_no=workflow_no,
        action="create_and_submit" if req.auto_submit else "create",
        from_status=None,
        to_status=initial_status.value,
        actor=actor,
        actor_role=actor_role,
        version_snapshot=1,
        comment=req.reason or req.title,
        diff={"workflow_type": req.workflow_type.value, "room_id": req.room_id, "payload": req.payload},
        created_at=now,
    )
    return _fetch_workflow_out(conn, order_id)


def _apply_room_side_effect(
    conn: sqlite3.Connection,
    order_row: sqlite3.Row,
) -> dict[str, Any]:
    """Mutate spatial ledger upon `execute` transition according to workflow_type."""
    room_id = int(order_row["room_id"])
    room = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
    if room is None:
        raise HTTPException(status_code=404, detail=f"Room {room_id} not found during execution.")

    wf_type = WorkflowType(order_row["workflow_type"])
    payload = json.loads(order_row["payload_json"] or "{}")
    expected_room_version = payload.get("expected_room_version")
    if expected_room_version is not None and room["version"] != expected_room_version:
        raise HTTPException(409, f"Room {room_id} changed after the draft was created.")
    target_dept_id = order_row["target_department_id"]

    updates: dict[str, Any] = {}
    before: dict[str, Any] = {}

    if wf_type == WorkflowType.OWNERSHIP_REGISTRATION:
        new_ownership = payload.get("ownership_type", OwnershipType.SELF_OWNED.value)
        if new_ownership not in {e.value for e in OwnershipType}:
            raise HTTPException(status_code=422, detail=f"Invalid ownership_type '{new_ownership}'.")
        before["ownership_type"] = room["ownership_type"]
        before["certificate_no"] = room["certificate_no"]
        updates["ownership_type"] = new_ownership
        if "certificate_no" in payload:
            updates["certificate_no"] = str(payload["certificate_no"])
        if "asset_original_value" in payload:
            before["asset_original_value"] = room["asset_original_value"]
            updates["asset_original_value"] = float(payload["asset_original_value"])

    elif wf_type == WorkflowType.SPACE_CONFIGURATION:
        before["room_type"] = room["room_type"]
        before["workstation_capacity"] = room["workstation_capacity"]
        before["status"] = room["status"]
        if "room_type" in payload:
            updates["room_type"] = str(payload["room_type"])
        if "workstation_capacity" in payload:
            updates["workstation_capacity"] = max(0, int(payload["workstation_capacity"]))
        if payload.get("reserve_space"):
            updates["status"] = RoomStatus.RESERVED.value
        elif target_dept_id is not None:
            before["department_id"] = room["department_id"]
            updates["department_id"] = int(target_dept_id)
            updates["status"] = RoomStatus.RESERVED.value

    elif wf_type == WorkflowType.USAGE_ALLOCATION:
        before["department_id"] = room["department_id"]
        before["status"] = room["status"]
        mode = payload.get("allocation_mode", "assign")
        if mode == "release":
            updates["department_id"] = None
            updates["status"] = RoomStatus.VACANT.value
        else:
            updates["department_id"] = int(target_dept_id) if target_dept_id is not None else None
            updates["status"] = RoomStatus.OCCUPIED.value
            if "workstation_capacity" in payload:
                before["workstation_capacity"] = room["workstation_capacity"]
                updates["workstation_capacity"] = max(0, int(payload["workstation_capacity"]))

    elif wf_type == WorkflowType.MAINTENANCE_ORDER:
        before["status"] = room["status"]
        resolution = payload.get("maintenance_stage", "in_maintenance")
        if resolution == "completed":
            updates["status"] = (
                RoomStatus.OCCUPIED.value
                if room["department_id"] is not None
                else RoomStatus.VACANT.value
            )
        else:
            updates["status"] = RoomStatus.MAINTENANCE.value

    elif wf_type == WorkflowType.ASSET_DISPOSAL:
        before["status"] = room["status"]
        before["department_id"] = room["department_id"]
        disposal_mode = payload.get("disposal_mode", "lease_out")
        updates["department_id"] = None
        if disposal_mode == "retire":
            updates["status"] = RoomStatus.RETIRED.value
        else:
            updates["status"] = RoomStatus.LEASED_OUT.value

    if updates:
        set_clauses = [f"{col} = ?" for col in updates]
        set_clauses.append("version = version + 1")
        params = list(updates.values()) + [room_id]
        conn.execute(
            f"UPDATE rooms SET {', '.join(set_clauses)} WHERE id = ?",
            params,
        )

    capture_utilization(conn)
    return {"room_id": room_id, "before": before, "after": updates}


def transition_workflow_order(
    conn: sqlite3.Connection,
    order_id: int,
    req: WorkflowTransitionRequest,
    *,
    actor: str,
    actor_role: Role,
) -> WorkflowOrderOut:
    check_rbac(actor_role, req.action)

    row = conn.execute("SELECT * FROM workflow_orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Workflow order {order_id} not found.")

    current_version = int(row["version"])
    if current_version != req.expected_version:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Optimistic lock conflict on workflow {row['workflow_no']}: "
                f"expected version {req.expected_version}, actual version is {current_version}."
            ),
        )

    current_status = WorkflowStatus(row["status"])
    next_status = ALLOWED_TRANSITIONS.get((current_status, req.action))
    if next_status is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Illegal workflow state transition: cannot perform '{req.action}' "
                f"when order is in '{current_status.value}' status."
            ),
        )

    now = utc_now_iso()
    approver = actor if req.action in {"approve", "reject"} else row["approver"]

    cur = conn.execute(
        """
        UPDATE workflow_orders
        SET status = ?, approver = ?, version = version + 1, updated_at = ?
        WHERE id = ? AND version = ?
        """,
        (next_status.value, approver, now, order_id, req.expected_version),
    )
    if cur.rowcount != 1:
        raise HTTPException(
            status_code=409,
            detail="Concurrent modification detected while updating workflow order.",
        )

    ledger_diff: dict[str, Any] = {}
    if req.action == "execute":
        ledger_diff = _apply_room_side_effect(conn, row)

    new_version = current_version + 1
    _append_audit_log(
        conn,
        entity_type="workflow_order",
        entity_id=order_id,
        workflow_no=str(row["workflow_no"]),
        action=req.action,
        from_status=current_status.value,
        to_status=next_status.value,
        actor=actor,
        actor_role=actor_role,
        version_snapshot=new_version,
        comment=req.comment,
        diff=ledger_diff,
        created_at=now,
    )
    return _fetch_workflow_out(conn, order_id)


def list_audit_logs(
    conn: sqlite3.Connection,
    *,
    workflow_id: int | None = None,
    limit: int = 100,
) -> list[AuditLogOut]:
    if workflow_id is not None:
        rows = conn.execute(
            """
            SELECT * FROM audit_logs
            WHERE entity_type = 'workflow_order' AND entity_id = ?
            ORDER BY id ASC
            """,
            (workflow_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    return [
        AuditLogOut(
            id=int(r["id"]),
            entity_type=str(r["entity_type"]),
            entity_id=int(r["entity_id"]),
            workflow_no=str(r["workflow_no"]) if r["workflow_no"] is not None else None,
            action=str(r["action"]),
            from_status=str(r["from_status"]) if r["from_status"] is not None else None,
            to_status=str(r["to_status"]) if r["to_status"] is not None else None,
            actor=str(r["actor"]),
            actor_role=str(r["actor_role"]),
            version_snapshot=int(r["version_snapshot"]),
            comment=str(r["comment"]),
            diff_json=json.loads(r["diff_json"] or "{}"),
            created_at=str(r["created_at"]),
        )
        for r in rows
    ]
