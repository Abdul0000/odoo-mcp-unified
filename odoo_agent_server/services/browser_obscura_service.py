"""Bounded MCP gateway to a separate, persistent Obscura browser process."""
from __future__ import annotations

import asyncio
import hashlib
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from fastapi import HTTPException

from ..browser_obscura_schemas import BrowserObscuraRequest
from ..config import settings
from .client_settings_store import atomic_json, settings_lock

# Browser interaction only. Session cookies and storage remain inside Obscura's
# owner-only profile, rather than being returned to a connected model.
READ_ACTIONS = {
    "browser_snapshot", "browser_interactive_elements", "browser_markdown",
    "browser_links", "browser_extract", "browser_detect_forms", "browser_search",
    "browser_get_attribute", "browser_count", "browser_network_requests",
    "browser_console_messages", "browser_tab_list", "browser_screenshot", "browser_pdf",
}
WRITE_ACTIONS = {
    "browser_navigate", "browser_back", "browser_forward", "browser_reload",
    "browser_click", "browser_fill", "browser_fill_form", "browser_type",
    "browser_press_key", "browser_select_option", "browser_scroll",
    "browser_wait_for", "browser_wait_for_text", "browser_wait_for_function",
    "browser_tab_new", "browser_tab_switch", "browser_tab_close", "browser_close",
    "browser_evaluate",
}
ALLOWED_ACTIONS = READ_ACTIONS | WRITE_ACTIONS


class BrowserObscuraService:
    def __init__(self) -> None:
        self.root = settings.state_path / "browser-obscura" / "commands"

    @staticmethod
    def _endpoint() -> str:
        url = (settings.obscura_mcp_url or "").rstrip("/")
        parsed = urlsplit(url)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"} or parsed.username or parsed.password or parsed.path != "/mcp" or parsed.query or parsed.fragment:
            raise HTTPException(503, "Obscura is not configured on loopback; set ODOO_AGENT_OBSCURA_MCP_URL to http://127.0.0.1:3000/mcp")
        return url

    @staticmethod
    def _call(endpoint: str, action: str, arguments: dict) -> dict:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": action, "arguments": arguments}}, ensure_ascii=False).encode()
        if len(body) > 1_000_000:
            raise HTTPException(422, "Browser request is too large")
        request = Request(endpoint, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
        try:
            with build_opener(ProxyHandler({})).open(request, timeout=60) as response:
                raw = response.read(12_000_001)
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise HTTPException(503, f"Obscura browser unavailable: {exc}") from exc
        if len(raw) > 12_000_000:
            raise HTTPException(502, "Obscura response exceeds 12 MB")
        try:
            message = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(502, "Obscura returned invalid JSON") from exc
        if not isinstance(message, dict) or message.get("id") != 1:
            raise HTTPException(502, "Obscura returned an unexpected MCP response")
        if message.get("error"):
            return {"status": "failed", "error": str(message["error"].get("message", "Obscura MCP error")), "success_allowed": False}
        result = message.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("content"), list):
            raise HTTPException(502, "Obscura returned an invalid tool result")
        content = result["content"]
        text_items = [str(item.get("text", "")) for item in content if isinstance(item, dict) and item.get("type") == "text"]
        media = next((item for item in content if isinstance(item, dict) and item.get("type") == "image"), None)
        resource = next((item for item in content if isinstance(item, dict) and item.get("type") == "resource"), None)
        failed = bool(result.get("isError"))
        output = {"status": "failed" if failed else "ok", "text": "\n".join(text_items)[:24000], "success_allowed": not failed, "evidence_scope": "browser_ui_only", "source": "obscura"}
        if failed:
            output["error"] = output["text"] or "Obscura tool failed"
        if media:
            output["image"] = {"mimeType": media.get("mimeType"), "data": media.get("data")}
        if resource:
            output["resource"] = resource
        return output

    async def dispatch(self, payload: BrowserObscuraRequest) -> dict:
        endpoint = self._endpoint()
        action = payload.action
        if action not in ALLOWED_ACTIONS:
            raise HTTPException(422, "Unsupported Obscura browser action")
        args = payload.arguments
        if action in WRITE_ACTIONS and not payload.request_id:
            raise HTTPException(422, "Browser actions require a stable request_id")
        if action in {"browser_navigate", "browser_tab_new"}:
            url = args.get("url")
            if not isinstance(url, str) or urlsplit(url).scheme not in {"http", "https"}:
                raise HTTPException(422, "Browser navigation requires an http(s) URL")
        if action == "browser_evaluate" and not settings.functional_operations_enabled:
            raise HTTPException(403, "Browser JavaScript evaluation requires functional operations to be enabled")
        if action in READ_ACTIONS:
            return await asyncio.to_thread(self._call, endpoint, action, args)

        fingerprint = hashlib.sha256(json.dumps({"action": action, "arguments": args}, sort_keys=True, default=str).encode()).hexdigest()
        key = hashlib.sha256(payload.request_id.encode()).hexdigest()
        path = self.root / f"{key}.json"
        self.root.mkdir(parents=True, exist_ok=True)
        with settings_lock(self.root):
            if path.exists():
                existing = json.loads(path.read_text())
                if existing["fingerprint"] != fingerprint:
                    raise HTTPException(409, "request_id belongs to different browser arguments")
                if existing["status"] == "finished":
                    return existing["result"]
                return {"status": "reconciliation_required", "error": "Browser action may have run; inspect the current page before a new action", "success_allowed": False}
            atomic_json(path, {"fingerprint": fingerprint, "status": "dispatched"})
        try:
            result = await asyncio.to_thread(self._call, endpoint, action, args)
        except HTTPException as exc:
            return {"status": "reconciliation_required", "error": str(exc.detail), "success_allowed": False}
        with settings_lock(self.root):
            atomic_json(path, {"fingerprint": fingerprint, "status": "finished", "result": result})
        return result
