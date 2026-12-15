from __future__ import annotations

import os
import time
import json
from pathlib import Path
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import settings

from .routers.client_admin import router as client_admin_router
from .routers.approvals import router as approvals_router
from .routers.browser import router as browser_router
from .routers.browser_extension import router as browser_extension_router
from .routers.git import router as git_router
from .routers.jobs import router as jobs_router
from .routers.mcp import (
    router as mcp_router,
    qwen_router as qwen_mcp_router,
    claude_router as claude_mcp_router,
    chatgpt_router as chatgpt_mcp_router,
    grok_router as grok_mcp_router,
    provider_tool_names_safe,
)
from .routers.odoo import router as odoo_router
from .routers.odoosh import router as odoosh_router
from .routers.oauth import router as oauth_router
from .routers.qa import router as qa_router
from .routers.repo import router as repo_router
from .routers.tools import router as tools_router
from .routers.workflow import router as workflow_router
from .services.prompt_service import load_mcp_system_prompt, load_client_check_system_prompt
from .services.runtime_identity_service import SERVICE_VERSION, runtime_identity
from .services.workflow_progress_service import WorkflowProgressService
from .mcp_sdk import MCPTransportMiddleware, create_sdk_app

_HOSTED_MARKERS = ("RENDER", "KOYEB_APP_NAME", "FLY_APP_NAME", "DYNO", "K_SERVICE", "ODOO_AGENT_REQUIRE_STRONG_TOKEN")
if any(os.getenv(name, "").lower() not in {"", "0", "false", "no"} for name in _HOSTED_MARKERS) and settings.api_token == "change-me":
    raise RuntimeError("ODOO_AGENT_API_TOKEN must be set to a non-default secret on a hosted deployment")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_required_tool_registry()
    sdk_app = create_sdk_app()
    try:
        async with sdk_app.router.lifespan_context(sdk_app):
            _app.state.mcp_sdk_app = sdk_app
            yield
    finally:
        _app.state.mcp_sdk_app = None
        from .services.http_client_pool import odoo_http_clients
        odoo_http_clients.close()


app = FastAPI(
    lifespan=lifespan,
    title="Odoo MCP Agent Connector",
    version=SERVICE_VERSION,
    description=(
        "Provider-safe Odoo 16-19 development connector with server-owned source discovery, "
        "verification, Git, Odoo.sh deployment, recovery jobs, OAuth, and on-demand skills."
    ),
)


REQUIRED_CODING_TOOLS = {
    "workflow_odoo_code_change",
    "workflow_odoo_debug_and_fix",
    "workflow_resume_continuation",
    "workflow_resume_job",
}


def tool_registry_status() -> dict[str, object]:
    registered = set(provider_tool_names_safe())
    missing = sorted(REQUIRED_CODING_TOOLS - registered)
    return {
        "registered_tools": sorted(registered),
        "missing_tools": missing,
        "coding_workflow_ready": not missing,
    }


def validate_required_tool_registry() -> None:
    status = tool_registry_status()
    if status["missing_tools"]:
        raise RuntimeError(
            "Missing required MCP coding tools: "
            + ", ".join(status["missing_tools"])
        )


@app.get("/health")
def health() -> dict[str, object]:
    status = tool_registry_status()
    return {
        "status": "ok" if status["coding_workflow_ready"] else "degraded",
        "service": "odoo-mcp-agent-connector",
        "runtime": runtime_identity(),
        "workflow_progress": WorkflowProgressService.summary(),
        **status,
    }


def worker_readiness():
    worker = {"required": settings.execution_enabled, "ready": not settings.execution_enabled}
    if settings.execution_enabled:
        try:
            root = Path(settings.execution_root)
            heartbeat = json.loads((root / "worker-heartbeat").read_text())
            age = max(0, time.time() - float(heartbeat["observed_at"]))
            capabilities = json.loads((root / "capabilities.json").read_text())
            worker.update(heartbeat_age_seconds=round(age, 2), image_id=capabilities.get("image_id"),
                          instance_id=heartbeat.get("instance_id"), probed_at=capabilities.get("observed_at"),
                          ready=age < 15 and capabilities.get("image") == settings.execution_image
                          and bool(heartbeat.get("instance_id")) and heartbeat["instance_id"] == capabilities.get("instance_id")
                          and heartbeat.get("commit_sha") == capabilities.get("commit_sha") == runtime_identity()["commit_sha"]
                          and bool(capabilities.get("python") and capabilities.get("image_id")))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            worker["reason"] = "Worker heartbeat or runtime proof unavailable"
    return worker


@app.get("/ready")
def readiness():
    """Readiness includes worker evidence; /health remains a liveness probe."""
    live = health()
    worker = worker_readiness()
    ready = live["status"] == "ok" and worker["ready"]
    return JSONResponse({"status": "ok" if ready else "not_ready", "worker": worker,
                         "runtime": live["runtime"]}, status_code=200 if ready else 503)


@app.get("/agent-instructions")
def agent_instructions() -> dict:
    """Full agent system prompt stored in connector.
    MCP client system instructions can contain only:
    'Before any task, call workflow.agent_instructions first and follow exactly.'
    """
    from .config import settings, get_client_names
    from .services.client_resolver_service import ClientResolverService
    from .services.client_gate_service import ClientGateService
    client_names = get_client_names()
    if len(client_names) > 1 and not ClientGateService().any_validated_client():
        return {
            "version": "client-check-gate",
            "runtime": runtime_identity(),
            "prompt_source": "CLIENT_CHECK_SYSTEM_PROMPT.md",
            "system_prompt": load_client_check_system_prompt(),
            "requires_client_selection": True,
            "requires_validation": True,
            "available_client_names": client_names,
            "next_action": "For guarded work, select client_name and check its cached readiness first. Validate only when required. Read these instructions again only if the selected workflow needs them.",
        }
    try:
        active_client = ClientResolverService().resolve_client(require_complete=False)
    except Exception:
        active_client = None
    repo = (active_client.repo if active_client else None) or settings.target_git_repo or "<repo_url>"
    branch = (active_client.branch if active_client else None) or settings.target_git_branch or "<branch>"
    path = (active_client.path if active_client else None) or settings.target_project_path or "/workspace/repos/<repo>"

    return {
        "version": "v18-compact",
        "runtime": runtime_identity(),
        "prompt_source": "MCP_SYSTEM_PROMPT.md",
        "system_prompt": load_mcp_system_prompt(),
        "instructions": {
            "role": "Odoo 16-19 development agent. Follow available coding lanes; installed source and runtime evidence are authoritative.",
            "rules": [
                "Follow system_prompt exactly. Use workflow_odoo_code_change or its stated lane, execute returned next_call values, and trust server claim fields over prose.",
                "Never call hidden repo, Git, verification, or deploy tools, expose credentials, or put Pydantic code inside Odoo addons; terminal success requires the proof defined in system_prompt.",
            ],
            "provider_flow": {
                "task_coordinator": ["task_open", "task_run", "task_resume", "task_test_plan", "task_knowledge"],
                "code_change": "execution_workspace_open" if settings.execution_enabled else "workflow_odoo_code_change",
                "composite_fallback": "workflow_odoo_code_change",
                "routing": "Use direct tools for reads and a focused workspace when its checks suffice. For deeper verification use code_change with an available worker and repository, or the composite fallback. Use the task coordinator when required by profile or when work needs tracked multi-step execution.",
                "debug_and_fix": "workflow_odoo_debug_and_fix",
                "module_analysis": "workflow_module_analyze",
                "visual_change": "workflow_frontend_visual_implement",
                "direct_install_check": "workflow_module_install_and_check",
                "continuation": ["jobs_get", "workflow_resume_job", "workflow_resume_continuation"],
                "diagnostics": ["artifacts_read", "odoosh_error_pack"],
                "terminal_success": ["deploy_confirmed=true", "already_deployed_confirmed=true"],
                "completion_contract": {
                    "commit": "Verified local commit; pushed=false is a terminal success when commit-only was requested.",
                    "push": "Verified commit and confirmed remote SHA; deployment remains not_deployed.",
                    "deploy": "Expected source SHA, successful module operation, and functional evidence required.",
                },
                "debug_terminal_success": "truth_gate.verified_fixed=true",
                "terminal_action": "stop_and_summarize",
                "inspect_then_write": "If the composite workflow requests writes, use its focused inspection result and call the same composite tool again with complete writes.",
            },
            "skills": {
                "mode": "on_demand",
                "list_tool": "skills_list",
                "read_tool": "skills_read",
                "selection": (
                    "For an unclear domain, call skills_list with task_description and load its "
                    "single primary recommendation. Read one additional skill only when the request "
                    "clearly includes a distinct layer the primary skill does not cover; do not load overlaps."
                ),
            },
            "multi_client": {
                "available_clients": client_names if client_names else ["(using TARGET_GIT_* configuration)"],
                "selection_rule": "Pass the explicitly selected client to client-specific tools. Reuse valid readiness for guarded work and validate only when required.",
            },
            "config": {
                "repo_url": repo,
                "branch": branch,
                "project_path": path,
            },
        },
    }

@app.get("/")
def root() -> dict[str, object]:
    return {
        "service": "Odoo MCP Agent Connector",
        "runtime": runtime_identity(),
        "ui": "not_required",
        "docs": "/docs",
        "openapi": "/openapi.json",
        "tools": "/tools/list",
        "mcp": "/mcp",
        "mcp_profile": "unified-provider-safe",
        # Derived from routers.mcp._PROVIDER_TOOL_NAMES, not hardcoded, so root
        # metadata stays consistent with the actual MCP tools/list response.
        "provider_tools": provider_tool_names_safe(),
        "compatibility_mcp": {
            "chatgpt": "/chatgpt/mcp",
            "claude": "/claude/mcp",
            "qwen": "/qwen/mcp",
            "grok": "/grok/mcp",
        },
        "workflow": ["/workflow/capability-check", "/workflow/full-verify", "/workflow/safe-deploy-module"],
    }


app.include_router(client_admin_router)
app.include_router(oauth_router)
app.include_router(qa_router)
app.include_router(repo_router)
app.include_router(git_router)
app.include_router(odoosh_router)
app.include_router(odoo_router)
app.include_router(browser_router)
app.include_router(browser_extension_router)
app.include_router(approvals_router)
app.include_router(jobs_router)
app.include_router(tools_router)


app.add_middleware(MCPTransportMiddleware)


class RequestIDMiddleware:
    """Add response metadata without buffering or wrapping streaming responses."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = next((value.decode("latin-1") for name, value in scope["headers"]
                           if name.lower() == b"x-request-id"), uuid.uuid4().hex[:12])
        path = scope.get("path", "")
        secure_client_page = path == "/clients" or path.startswith(("/admin/", "/clients/assets/"))

        async def send_with_metadata(message):
            if message["type"] == "http.response.start":
                replaced = {b"x-request-id"}
                if secure_client_page:
                    replaced.update({b"cache-control", b"referrer-policy", b"x-content-type-options",
                                     b"content-security-policy"})
                headers = [(name, value) for name, value in message.get("headers", [])
                           if name.lower() not in replaced]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                if secure_client_page:
                    headers.extend([
                        (b"cache-control", b"no-store"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"x-content-type-options", b"nosniff"),
                        (b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
                    ])
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_metadata)


app.add_middleware(RequestIDMiddleware)

app.include_router(mcp_router)
app.include_router(qwen_mcp_router)
app.include_router(claude_mcp_router)
app.include_router(chatgpt_mcp_router)
app.include_router(grok_mcp_router)
app.include_router(workflow_router)
