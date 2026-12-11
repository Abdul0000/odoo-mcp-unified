"""Bounded MCP gateway to a separate, persistent Obscura browser process."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import time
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
    "browser_console_messages", "browser_tab_list", "browser_screenshot", "browser_pdf", "browser_compare",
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
ACTION_ALIASES = {action.removeprefix("browser_"): action for action in ALLOWED_ACTIONS}


class BrowserObscuraService:
    def __init__(self) -> None:
        self.root = settings.state_path / "browser-obscura" / "commands"
        self.captures = self.root.parent / "captures"

    def _save_capture(self, result: dict) -> dict:
        media = result.get("image") or {}
        if media.get("mimeType") != "image/png" or not isinstance(media.get("data"), str):
            return result
        try:
            raw = base64.b64decode(media["data"], validate=True)
        except ValueError:
            raise HTTPException(502, "Obscura returned an invalid screenshot") from None
        if len(raw) > 8_000_000 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(502, "Obscura screenshot exceeds the comparison limit")
        capture_id = hashlib.sha256(raw).hexdigest()
        self.captures.mkdir(parents=True, exist_ok=True)
        with settings_lock(self.captures):
            atomic_json(self.captures / f"{capture_id}.json", {"data": media["data"], "created_at": time.time()})
        return {**result, "capture_id": capture_id}

    def _compare(self, args: dict) -> dict:
        from .visual_evidence_service import compare_screenshots

        if set(args) - {"before_capture_id", "after_capture_id", "noise_threshold"}:
            raise HTTPException(422, "Unsupported comparison argument")
        images = []
        for key in ("before_capture_id", "after_capture_id"):
            capture_id = args.get(key)
            if not isinstance(capture_id, str) or not re.fullmatch(r"[a-f0-9]{64}", capture_id):
                raise HTTPException(422, f"{key} must be a screenshot capture_id")
            try:
                record = json.loads((self.captures / f"{capture_id}.json").read_text())
            except FileNotFoundError:
                raise HTTPException(404, "Obscura screenshot capture has expired") from None
            images.append(record["data"])
        threshold = args.get("noise_threshold", 16)
        if not isinstance(threshold, int) or not 0 <= threshold <= 128:
            raise HTTPException(422, "noise_threshold must be 0..128")
        return {"status": "ok", "success_allowed": True, "source": "obscura", "evidence_scope": "browser_ui_only", **compare_screenshots(*images, noise_threshold=threshold)}

    def cleanup(self, cutoff: float) -> int:
        removed = 0
        for path in self.captures.glob("*.json"):
            if path.is_file() and not path.is_symlink() and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        return removed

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
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if settings.obscura_mcp_token:
            headers["Authorization"] = f"Bearer {settings.obscura_mcp_token}"
        request = Request(endpoint, data=body, headers=headers, method="POST")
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
        if payload.action == "help":
            return {
                "status": "ok",
                "success_allowed": True,
                "source": "obscura",
                "evidence_scope": "browser_ui_only",
                "read_actions": sorted(READ_ACTIONS),
                "write_actions": sorted(WRITE_ACTIONS),
                "aliases": ACTION_ALIASES,
                "usage": "Use action='navigate' with arguments={'url': 'https://...'} and a stable request_id, then action='snapshot' or 'screenshot'. Full browser_* names also work.",
            }
        action = ACTION_ALIASES.get(payload.action, payload.action)
        if action not in ALLOWED_ACTIONS:
            raise HTTPException(422, "Unsupported Obscura browser action")
        args = payload.arguments
        if action == "browser_compare":
            return await asyncio.to_thread(self._compare, args)
        endpoint = self._endpoint()
        if action in WRITE_ACTIONS and not payload.request_id:
            raise HTTPException(422, "Browser actions require a stable request_id")
        if action in {"browser_navigate", "browser_tab_new"}:
            url = args.get("url")
            if not isinstance(url, str) or urlsplit(url).scheme not in {"http", "https"}:
                raise HTTPException(422, "Browser navigation requires an http(s) URL")
        if action == "browser_evaluate" and not settings.functional_operations_enabled:
            raise HTTPException(403, "Browser JavaScript evaluation requires functional operations to be enabled")
        if action in READ_ACTIONS:
            result = await asyncio.to_thread(self._call, endpoint, action, args)
            return await asyncio.to_thread(self._save_capture, result) if action == "browser_screenshot" and result["status"] == "ok" else result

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
