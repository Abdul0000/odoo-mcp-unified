"""Request validation and dispatch for Git-provider workspace tools."""

import asyncio
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel

from ..schemas import (
    WsExtendRequest,
    WsOutlineRequest,
    WsScaffoldRequest,
    WsSymbolRequest,
    WsCommitRequest,
    WsDiffRequest,
    WsEditRequest,
    WsGrepRequest,
    WsIdRequest,
    WsOpenRequest,
    WsReadRequest,
)
from ..services.workspace_factory import run_ws


def _fields(req) -> list[dict]:
    return [f.model_dump(exclude_none=True) for f in req.fields]


# One row per workspace tool: (request model, handler(service, request)). Adding a tool is one row
# here plus its descriptor; there is no per-tool branching to keep in sync.
WS_HANDLERS: dict[str, tuple[type[BaseModel], Callable[[Any, Any], dict]]] = {
    "ws.open": (WsOpenRequest, lambda svc, r: svc.open(r.client_name or "", r.module_name, create=r.create, fresh=r.fresh, branch=r.branch)),
    "ws.status": (WsIdRequest, lambda svc, r: svc.status(r.ws_id)),
    "ws.outline": (WsOutlineRequest, lambda svc, r: svc.outline(r.ws_id, r.paths)),
    "ws.scaffold": (WsScaffoldRequest, lambda svc, r: svc.scaffold(r.ws_id, r.model, _fields(r), with_views=r.with_views, mail=r.mail, menu=r.menu, menu_parent=r.menu_parent, access_group=r.access_group, series=r.series, description=r.description)),
    "ws.extend": (WsExtendRequest, lambda svc, r: svc.extend(r.ws_id, r.model, _fields(r), view_ref=r.view_ref, after_field=r.after_field, position=r.position, view_type=r.view_type, file_name=r.file_name, series=r.series)),
    "ws.symbol": (WsSymbolRequest, lambda svc, r: svc.symbol(r.ws_id, r.model, r.field, r.series)),
    "ws.read": (WsReadRequest, lambda svc, r: svc.read(r.ws_id, r.paths, start_line=r.start_line, max_lines=r.max_lines)),
    "ws.grep": (WsGrepRequest, lambda svc, r: svc.grep(r.ws_id, r.pattern, glob=r.glob, regex=r.regex, scope=r.scope, context=r.context, max_matches=r.max_matches)),
    "ws.edit": (WsEditRequest, lambda svc, r: svc.edit(r.ws_id, [e.model_dump(exclude_none=True) for e in r.edits], strict=r.strict, autofix=r.autofix)),
    "ws.diff": (WsDiffRequest, lambda svc, r: svc.diff(r.ws_id, r.path)),
    "ws.lint": (WsIdRequest, lambda svc, r: svc.lint(r.ws_id)),
    "ws.commit": (WsCommitRequest, lambda svc, r: svc.commit(r.ws_id, r.message, push=r.push, branch=r.branch, deploy_after_push=r.deploy_after_push, allow_lint_errors=r.allow_lint_errors)),
    "ws.discard": (WsIdRequest, lambda svc, r: svc.discard(r.ws_id)),
}


async def dispatch_ws(name: str, args: dict) -> dict:
    """Workspace tools do blocking GitHub I/O: run off the event loop; errors come back as structured results."""
    entry = WS_HANDLERS.get(name)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"unknown workspace tool {name}")
    model, handler = entry
    req = model.model_validate(args)
    return await asyncio.to_thread(run_ws, lambda svc: handler(svc, req))
