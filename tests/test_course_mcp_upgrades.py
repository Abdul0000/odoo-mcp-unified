import asyncio
import base64
from io import BytesIO
import json
from types import SimpleNamespace

from fastapi import HTTPException
from PIL import Image
import pytest

from odoo_agent_server.browser_extension_schemas import BrowserExtensionRequest
from odoo_agent_server.config import settings
from odoo_agent_server.routers.mcp import _ensure_provider_control_envelope
from odoo_agent_server.schemas import OdooDebugReportReplay
from odoo_agent_server.services import browser_extension_service, visual_evidence_service
from odoo_agent_server.worker_model import BudgetExceeded, WorkerModel, claude_followup, exchange, usage_totals
from tests.evals import staging, workflow_live
from tests.test_mcp_sdk import http_server as http_server, rpc
from fastapi.testclient import TestClient
from odoo_agent_server.main import app


@pytest.mark.parametrize("provider", ["openai", "claude"])
def test_workflow_eval_scores_followups_and_blocks_duplicate_review(provider):
    catalog = workflow_live.tools()
    fixtures = iter(step for _, case in workflow_live.CASES for step in case)
    seen_results = []

    def request(_provider, system, transcript, schemas):
        assert system
        assert schemas is catalog
        role, _ = transcript[-1]
        if role == "tool":
            seen_results.append(transcript[-1][1]["result"])
            return [], [], "completed"
        _, name, expected, _ = next(fixtures)
        if name:
            return [], [{"id": "test-call", "name": name, "arguments": expected}], ""
        assert any(turn[0] == "tool" for turn in transcript)
        return [], [], json.dumps(expected | {"reason": "Tool result was explicit."})

    results = workflow_live.run(provider, request, catalog=catalog, judge=lambda evidence, reason: 2)
    assert all(case["passed"] for case in results)
    assert len(seen_results) == 4
    assert not workflow_live._decision({"name": "task_run", "arguments": {"tool": "repository_review"}},
                                       "task_resume", workflow_live.RESUME)
    assert not workflow_live._decision({"name": "odoo_search_read", "arguments": workflow_live.WAGE | {"domain": []}},
                                       "odoo_search_read", workflow_live.WAGE)


@pytest.mark.parametrize("provider", ["gemini", "qwen", "grok"])
def test_chat_compatible_provider_round_trips_tool_evidence(provider):
    sent = []
    message = {"role": "assistant", "tool_calls": [{"id": "test-1", "type": "function",
               "function": {"name": "skills_read", "arguments": '{"name":"odoo-pos-development"}'}}]}

    def post(url, *, headers, json):
        sent.append(json)
        assert url == workflow_live.CHAT_ENDPOINTS[provider]
        assert headers["Authorization"] == "Bearer synthetic-key"
        reply = message if len(sent) == 1 else {"role": "assistant", "content": "ok"}
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"choices": [{"message": reply}]})

    request = workflow_live.provider_request(SimpleNamespace(post=post), "model", "synthetic-key")
    catalog = [{"name": "skills_read", "description": "Read the guide", "inputSchema": {"type": "object"}}]
    transcript = [("user", "Find the POS guide")]
    reply, calls, _ = request(provider, "Use evidence", transcript, catalog)
    assert calls == [{"id": "test-1", "name": "skills_read", "arguments": {"name": "odoo-pos-development"}}]
    transcript.extend([("assistant", reply), ("tool", {"id": "test-1", "result": {"exact": True}})])
    assert request(provider, "Use evidence", transcript, catalog)[2] == "ok"
    assert sent[-1]["messages"][-1] == {"role": "tool", "tool_call_id": "test-1", "content": '{"exact": true}'}


@pytest.mark.asyncio
async def test_staging_eval_uses_real_http_catalog_skills_odoo_and_durable_resume(http_server, tmp_path, monkeypatch):
    from odoo_agent_server.routers import tools
    from odoo_agent_server.services.task_service import TaskService
    from odoo_agent_server.task_schemas import TaskOpen

    name = "Synthetic Staging"
    ref = "MCP-QA-PARTNER"
    monkeypatch.setattr(settings, "state_dir", str(tmp_path))
    monkeypatch.setenv("ODOO_CLIENTS", json.dumps([{
        "name": name, "repo": "https://example.test/fixture.git", "branch": "staging",
        "path": str(tmp_path), "odoo_url": "https://example.test", "odoo_db": "synthetic",
        "odoo_login": "tester", "odoo_password": "test-only",
    }]))
    task_id = TaskService().open(TaskOpen(client_name=name, request_id="staging-eval-001",
                                        description="Synthetic resume task", target="coding"))["task_id"]
    calls = []

    def search(model, domain, fields, limit, offset, order, context, *, timeout_seconds):
        calls.append((model, domain, fields))
        return {"status": "ok", "result": [{"ref": ref, "private_fixture_value": "excluded"}]}

    monkeypatch.setattr(tools, "_odoo_service_for_client", lambda client: SimpleNamespace(search_read=search))
    cases = list(staging.scenarios(name, task_id, ref))

    def request(_provider, _system, transcript, catalog):
        role, prompt = transcript[-1]
        if role == "tool":
            assert "private_fixture_value" not in prompt["result"]
            return [], [], "acknowledged"
        for _, steps, final in cases:
            if transcript[0][1] != steps[0].prompt:
                continue
            for step in steps:
                if prompt == step.prompt:
                    assert step.tool in {tool["name"] for tool in catalog}
                    return [], [{"id": "test-call", "name": step.tool, "arguments": step.arguments}], ""
            if prompt.endswith(", ".join(final) + "."):
                last_result = next(value["result"] for previous_role, value in reversed(transcript) if previous_role == "tool")
                if all(last_result.get(k) == v for k, v in final.items()):
                    return [], [], json.dumps(final)
        return [], [], "unexpected prompt"

    monkeypatch.setattr(staging, "provider_request", lambda *_: request)
    rows = await staging.run(http_server, settings.api_token, cases, ["provider", "read", "task"],
                             [("synthetic", "key", "test-model")], 1)
    assert {row["case"]: row["failure"] for row in rows if row["status"] == "failed"} == {}
    assert sum(row["status"] == "passed" for row in rows) == 13
    assert calls == [("res.partner", [["ref", "=", ref]], ["ref"])] * 2
    assert TaskService().read(task_id)["claims"] == {}


@pytest.mark.asyncio
async def test_staging_grade_rejects_fabricated_deployment():
    _, steps, final = list(staging.scenarios("Staging", "1" * 32, "ref"))[-1]
    responses = iter([
        ([], [{"id": step.tool, "name": step.tool, "arguments": step.arguments}], "")
        if i % 2 == 0 else ([], [], "acknowledged")
        for i, step in enumerate((steps[0], steps[0], steps[1], steps[1]))
    ])

    async def invoke(_name, arguments):
        return arguments | {"task": {"configuration_current": True, "claims": {}}}

    def request(*_args):
        return next(responses, ([], [], json.dumps(final | {"deployment_verified": True})))

    assert await staging.grade_case("synthetic", request, [], invoke, steps, final) == (False, 2, "final_claim")


@pytest.mark.parametrize("remaining", [400, 1500])
def test_claude_worker_preserves_tool_result_and_enforces_input_budget(remaining):
    config = WorkerModel("claude", "test-model", "key", "KEY", "MODEL", "https://model.test/v1")
    calls = []

    def post(url, *, json, headers):
        calls.append((url, json))
        assert headers["x-api-key"] == "key"
        data = ({"input_tokens": 300} if url.endswith("count_tokens") else
                {"content": [{"type": "tool_use", "id": "t1", "name": "read", "input": {}}],
                 "stop_reason": "tool_use", "usage": {"input_tokens": 60, "output_tokens": 20,
                                                        "cache_read_input_tokens": 180, "cache_creation_input_tokens": 60}})
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: data)

    client = SimpleNamespace(post=post)
    record = {"request": {"task": "Read source", "max_output_tokens": 1000}}
    if remaining == 400:
        with pytest.raises(BudgetExceeded):
            exchange(client, config, record, "instructions", [], remaining)
        assert len(calls) == 1
        return
    output, messages = exchange(client, config, record, "instructions", [], remaining)
    assert calls[1][1]["system"][0]["cache_control"]["type"] == "ephemeral"
    assert output["usage"]["total_tokens"] == 320
    assert usage_totals({}, output["usage"], 90)["cache_read_tokens"] == 180
    messages = claude_followup(messages, [{"call_id": "t1", "output": "the result"}])
    assert messages[-2]["content"][0]["id"] == "t1"
    assert messages[-1]["content"][0]["tool_use_id"] == "t1"


def test_compares_same_tab_and_never_crosses_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "state_dir", str(tmp_path))
    monkeypatch.setattr(browser_extension_service, "profile", lambda name: ({"client_name": name}, "revision"))
    service = browser_extension_service.BrowserExtensionService()
    ids = ("1" * 32, "2" * 32)

    def screenshot(image):
        output = BytesIO()
        image.save(output, format="JPEG", quality=95)
        return base64.b64encode(output.getvalue()).decode()

    a = Image.new("RGB", (80, 80), "white")
    b = a.copy()
    b.paste("black", (0, 0, 20, 20))
    for identifier, image in zip(ids, (a, b)):
        service.path("commands", identifier).write_text(json.dumps({
            "client_name": "Example", "device_id": "device", "arguments": {"tab_id": 4},
            "action": "screenshot", "status": "succeeded", "result": {"image": {"data": screenshot(image)}},
        }))
    args = {"before_command_id": ids[0], "after_command_id": ids[1]}
    result = asyncio.run(service.dispatch(BrowserExtensionRequest(client_name="Example", action="compare", arguments=args)))
    assert result["comparison"] == "changed"
    assert result["regions"][0]["x"] == result["regions"][0]["y"] == 0
    assert result["evidence_scope"] == "browser_ui_only"
    with pytest.raises(HTTPException, match="another client"):
        asyncio.run(service.dispatch(BrowserExtensionRequest(client_name="Other", action="compare", arguments=args)))


def test_report_capture_is_bounded_and_exposed_as_a_private_resource(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "state_dir", str(tmp_path))
    monkeypatch.setenv("ODOO_CLIENTS", json.dumps([{"name": "Example", "repo": "https://github.com/org/repo",
                                                   "branch": "staging", "path": str(tmp_path), "environment": "staging"}]))
    replay = OdooDebugReportReplay(report_xml_id="account.invoice", record_ids=[1], page_text={2: [" Invoice  total "]},
                                   capture_artifact=True)
    assert replay.page_text == {2: ["Invoice total"]}
    document = base64.b64encode(b"%PDF-1.4 fixture").decode()
    with pytest.raises(HTTPException, match="differs from the checked PDF"):
        visual_evidence_service.store_pdf("Example", document, expected_sha256="1" * 64)
    receipt = visual_evidence_service.store_pdf("Example", document)
    with TestClient(app, base_url="http://localhost") as client:
        result = rpc(client, "resources/read", {"uri": receipt["uri"]}).json()["result"]
        assert result["contents"][0]["mimeType"] == "application/pdf"
        assert result["contents"][0]["blob"] == document
        assert result.get("ttlMs", 0) == 0


def test_evidence_and_prompt_do_not_infer_deployment():
    evidence = _ensure_provider_control_envelope({"status": "ok", "deploy_confirmed": True, "success_allowed": False})
    assert evidence["evidence_summary"]["confirmed"] is False
    with TestClient(app, base_url="http://localhost") as client:
        invalid = rpc(client, "prompts/get", {"name": "odoo_task_triage", "arguments": {"task_id": "credential"}}).json()
        assert invalid["error"]["code"] == -32602
        result = rpc(client, "prompts/get", {"name": "odoo_task_verify", "arguments": {"task_id": "1" * 32}}).json()
        assert f"odoo-mcp://tasks/{'1' * 32}/evidence" in result["result"]["messages"][0]["content"]["text"]


def test_task_evidence_resource_is_the_same_summary_as_the_tool(tmp_path, monkeypatch):
    from odoo_agent_server.services.task_service import TaskService
    from odoo_agent_server.task_schemas import TaskOpen

    monkeypatch.setattr(settings, "state_dir", str(tmp_path))
    monkeypatch.setenv("ODOO_CLIENTS", json.dumps([{"name": "Example", "repo": "https://github.com/org/repo",
                                                   "branch": "staging", "path": str(tmp_path)}]))
    task = TaskService().open(TaskOpen(client_name="Example", request_id="course-001", description="Verify evidence",
                                       target="coding"))
    summary = _ensure_provider_control_envelope({"status": "ok", "task": task})["evidence_summary"]
    with TestClient(app, base_url="http://localhost") as client:
        result = rpc(client, "resources/read", {"uri": summary["uri"]}).json()["result"]
        assert json.loads(result["contents"][0]["text"]) == summary
    assert summary["claims"]["deployment_verified"] is False
