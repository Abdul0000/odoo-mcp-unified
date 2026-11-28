"""Small, read-only references to the evidence behind an MCP tool result."""

import re

from fastapi import HTTPException


def task_uri(task_id):
    if isinstance(task_id, str) and re.fullmatch(r"[a-f0-9]{32}", task_id):
        return f"odoo-mcp://tasks/{task_id}/evidence"
    return None


def task_evidence(task):
    names = ("coding_verified", "push_verified", "debug_verified", "deployment_verified", "functional_verified")
    claims = task.get("claims") or {}
    review = task.get("review") or {}
    refs = task.get("refs") or {}
    return {
        "kind": "task",
        "task_id": task["task_id"],
        "status": task.get("status"),
        "target": task.get("target"),
        "client_name": task.get("client_name"),
        "configuration_current": task.get("configuration_current") is True,
        "claims": {name: claims.get(name) is True for name in names},
        "published_commit": task.get("published_commit_sha"),
        "review_state": review.get("state"),
        "reviewed_commit": review.get("merged_sha"),
        "deploy_job_id": refs.get("deploy_job_id"),
        "uri": task_uri(task["task_id"]),
    }


def read_task_evidence(task_id):
    from .task_service import TaskService

    ledger = TaskService()
    task = ledger.public(ledger.read(task_id))
    if not task["configuration_current"]:
        raise HTTPException(409, "Task evidence belongs to an outdated client configuration")
    return task_evidence(task)


def attach_evidence(result):
    task = result.get("task")
    if isinstance(task, dict) and task_uri(task.get("task_id")):
        return task_evidence(task)
    if task_uri(result.get("task_id")) and isinstance(result.get("claims"), dict):
        return task_evidence(result)
    if type(result.get("deploy_confirmed")) is bool:
        return {"kind": "deployment", "confirmed": result["deploy_confirmed"] is True and result.get("success_allowed") is True,
                "job_id": result.get("job_id") or result.get("id"), "commit": result.get("sha") or result.get("commit")}
    odoo = result.get("odoo")
    if not isinstance(odoo, dict):
        odoo = result
    if isinstance(odoo.get("database"), str) and isinstance(odoo.get("result"), list):
        return {"kind": "odoo_read", "read_succeeded": odoo.get("status") == "ok",
                "row_count": len(odoo["result"])}
    return None
