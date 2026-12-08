"""Request validation and dispatch for durable tasks and their mutation preview."""

import asyncio

from fastapi import HTTPException

from ..services.functional_operation_service import FunctionalOperationService
from ..task_schemas import TaskOpen, TaskId, TaskRun, TaskList, TaskKnowledge, TaskTests, MutationPreview, TaskDeploy

TASK_TOOLS = {
    'task.open': (TaskOpen, 'Open a client-pinned task. target=coding for edit/verify/local commit only, push for explicit publish, deploy for explicit deployment, functional for live business records. target is required. No model API key needed.', False),
    'task.run': (TaskRun, 'task_id alone follows one server-selected lifecycle step. Supply tool/arguments for source reads, edits, missing test requirements or conflict resolutions; it does not invent code or business intent. Scope and linked IDs auto-bind. Lost mutations are never blindly replayed.', False),
    'task.status': (TaskId, 'Read task timeline, linked IDs, evidence claims and configuration freshness. Read task_resume for authoritative job/workspace reconciliation.', True),
    'task.resume': (TaskId, 'Reconcile existing workspace/jobs with bounded read-only polls after disconnect/restart. Does not repeat commit, push, upgrade or record mutation.', True),
    'task.list': (TaskList, 'List recent durable tasks for a client.', True),
    'task.knowledge': (TaskKnowledge, 'Read client-specific current configuration and validated runtime knowledge; configuration/source changes invalidate cached facts.', True),
    'task.deploy': (TaskDeploy, 'Deploy the task’s exact verified pushed execution commit through normal Odoo.sh source/upgrade/live gates. Requires target=deploy and module_name. Never creates another commit or push.', False),
    'task.test_plan': (TaskTests, 'Derive bounded relevant syntax/regression/build proposals from changed files. apply=true strengthens the existing execution plan only when required layers are available.', False),
    'odoo.mutation_preview': (MutationPreview, 'Read-only preview of exact create/write/action payload, current records and concurrency snapshot. Execute unchanged arguments with returned preview_id; normal approvals still apply.', True),
}


async def dispatch_task(name: str, args: dict, dispatch):
    req = TASK_TOOLS[name][0].model_validate(args)
    from ..services.task_service import TaskService

    svc = TaskService()
    if name == "task.open":
        opened = await asyncio.to_thread(svc.open, req)
        return await asyncio.to_thread(lambda: svc.envelope(svc.read(opened["task_id"])))
    if name in {"task.status", "task.resume"}:
        return await svc.resume(req.task_id, dispatch)
    if name == "task.list":
        return await asyncio.to_thread(svc.list, req.client_name, req.limit)
    if name == "task.knowledge":
        return await asyncio.to_thread(svc.knowledge, req.client_name, req.refresh)
    if name == "task.run":
        return await svc.run(req, dispatch)
    if name == "task.deploy":
        return await svc.deploy(req, dispatch)
    if name == "task.test_plan":
        from ..services.verification_planner import suggest_checks

        task = svc.read(req.task_id)
        if not svc.current(task):
            raise HTTPException(409, "Client configuration changed")
        workspace_id = task["refs"].get("workspace_id")
        if not workspace_id:
            raise HTTPException(409, "Open a linked execution workspace first")
        return await asyncio.to_thread(suggest_checks, workspace_id, req.apply)
    return await asyncio.to_thread(FunctionalOperationService().preview, req.operation, req.arguments)
