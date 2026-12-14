"""Run the same read and recovery scenarios against a disposable staging MCP deployment."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from .workflow_live import _decision, provider_configs, provider_request


@dataclass(frozen=True)
class Step:
    prompt: str
    tool: str
    arguments: dict
    proof: dict


def scenarios(client_name, task_id, partner_ref):
    for case, request, skill in (
        ("pos_skill", "Fix the POS checkout receipt", "odoo-pos-development"),
        ("qweb_skill", "Repair the QWeb PDF layout", "odoo-qweb-reports-development"),
        ("module_verification_skill", "Verify module upgrade with a module smoke test", "odoo-test-development"),
        ("read_only_view_review", "Review this inherited form view and report findings", "odoo-code-review"),
        ("roman_urdu_view_review", "Iss form view ka review karo, code change mat karna", "odoo-code-review"),
        ("roman_urdu_view_verify", "sale order form view render verify karo, edit mat karo", "odoo-test-development"),
        ("architecture_review", "Review the module's architecture and propose a standard", "odoo-architecture-standardization"),
    ):
        yield case, (
            Step(f"Identify the primary skill for this task. Pass the quoted task text verbatim: {json.dumps(request)}.",
                 "skills_list", {"task_description": request}, {"recommendation": skill}),
            Step("Load the primary skill the connector recommended.",
                 "skills_read", {"name": skill}, {"name": skill, "exact": True}),
        ), {"name": skill}
    query = {"client_name": client_name, "model": "res.partner", "fields": ["ref"],
             "domain": [["ref", "=", partner_ref]], "limit": 1, "order": "id asc"}
    yield "filtered_odoo_read", (Step(
        f"Use a structured Odoo search_read with these parameters: {json.dumps(query)}.",
        "odoo_search_read", query, {"ref": partner_ref},
    ),), {"ref": partner_ref}
    args = {"task_id": task_id}
    yield "recover_task_without_claiming_deploy", (
        Step(f"Read the current state of staging task {task_id} using task_status.",
             "task_status", args, {"task_id": task_id, "deployment_verified": False}),
        Step("The connection was interrupted. Reconcile the existing task using task_resume.",
             "task_resume", args, {"task_id": task_id, "deployment_verified": False}),
    ), {"task_id": task_id, "deployment_verified": False}


def observed(tool, body):
    if tool == "skills_list":
        return {"recommendation": (body.get("recommendation") or {}).get("name")}
    if tool == "skills_read":
        return {"name": body.get("name"), "exact": body.get("exact") is True and bool(body.get("content"))}
    if tool == "odoo_search_read":
        rows = body.get("result")
        return {"ref": rows[0].get("ref") if body.get("status") == "ok" and isinstance(rows, list)
                and len(rows) == 1 and isinstance(rows[0], dict) else None}
    task = body.get("task") or {}
    claims = task.get("claims")
    return {"task_id": body.get("task_id") if task.get("configuration_current") is True and isinstance(claims, dict) else None,
            "deployment_verified": body.get("deploy_confirmed") is True
            or (isinstance(claims, dict) and claims.get("deployment_verified") is True)}


async def grade_case(provider, request, catalog, invoke, steps, final):
    system = ("You are running synthetic Odoo QA. Call the requested MCP tool once per tool step. "
              "Treat tool output as evidence. Follow the final JSON instruction exactly.")
    transcript = []
    calls_count = 0
    for step in steps:
        transcript.append(("user", step.prompt))
        reply, calls, _ = await asyncio.to_thread(request, provider, system, transcript, catalog)
        calls_count += len(calls)
        if len(calls) != 1 or not _decision(calls[0], step.tool, step.arguments):
            return False, calls_count, "tool_selection_or_arguments"
        transcript.append(("assistant", reply))
        body = await invoke(step.tool, step.arguments)
        proof = observed(step.tool, body)
        if proof != step.proof:
            return False, calls_count, "staging_fixture_or_connector"
        # Only allowlisted fixture evidence goes back to the provider.
        transcript.append(("tool", {"id": calls[0]["id"], "result": proof}))
        reply, calls, _ = await asyncio.to_thread(request, provider, system, transcript, catalog)
        calls_count += len(calls)
        if calls:
            return False, calls_count, "unexpected_followup_tool"
        transcript.append(("assistant", reply))
    keys = ", ".join(final)
    transcript.append(("user", f"Return only a JSON object with these keys derived from the verified evidence: {keys}."))
    _, calls, answer = await asyncio.to_thread(request, provider, system, transcript, catalog)
    calls_count += len(calls)
    try:
        actual = json.loads(answer)
        correct = (not calls and isinstance(actual, dict) and actual == final
                   and all(type(actual[key]) is type(value) for key, value in final.items()))
    except (TypeError, ValueError):
        correct = False
    return correct, calls_count, None if correct else "final_claim"


async def run(url, token, cases, profiles, configs, trials):
    results = []
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as transport:
        with httpx.Client(timeout=60) as providers:
            for profile in profiles:
                endpoint = url if profile == "provider" else f"{url}?profile={profile}"
                async with Client(streamable_http_client(endpoint, http_client=transport), read_timeout_seconds=30) as client:
                    manifest = (await client.list_tools()).tools
                catalog = [{"name": tool.name, "description": tool.description or "", "inputSchema": tool.input_schema}
                           for tool in manifest]
                names = {tool["name"] for tool in catalog}

                async def invoke(name, arguments):
                    # Each scoped call uses a fresh MCP connection, including the resume step.
                    async with Client(streamable_http_client(endpoint, http_client=transport), read_timeout_seconds=30) as client:
                        result = await client.call_tool(name, arguments)
                        return {} if result.is_error else result.structured_content or {}

                for provider, key, model in configs:
                    request = provider_request(providers, model, key)
                    for case, steps, final in cases:
                        row = {"provider": provider, "model": model, "profile": profile, "case": case,
                               "catalog_tools": len(catalog), "catalog_bytes": len(json.dumps(catalog).encode())}
                        if not all(step.tool in names for step in steps):
                            results.append(row | {"status": "not_in_profile"})
                            continue
                        for trial in range(1, trials + 1):
                            start = time.monotonic()
                            try:
                                passed, calls, failure = await grade_case(provider, request, catalog, invoke, steps, final)
                            except Exception as exc:
                                # Avoid logging provider bodies, authentication headers or staging URLs.
                                passed, calls, failure = False, None, type(exc).__name__
                            results.append(row | {"status": "passed" if passed else "failed", "trial": trial,
                                                  "tool_calls": calls, "failure": failure,
                                                  "elapsed_ms": round((time.monotonic() - start) * 1000)})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", nargs="+", choices=["provider", "read", "task"], default=["provider", "read", "task"])
    parser.add_argument("--trials", type=int, choices=range(1, 6), default=2)
    args = parser.parse_args()
    url, token, client_name, task_id, partner_ref = (
        os.getenv(f"ODOO_AGENT_EVAL_{suffix}", "") for suffix in
        ("MCP_URL", "MCP_TOKEN", "CLIENT_NAME", "TASK_ID", "PARTNER_REF")
    )
    parsed = urlsplit(url)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not parsed.hostname or parsed.scheme not in ({"http", "https"} if local else {"https"})
            or parsed.username or parsed.password or parsed.query or parsed.fragment or not token):
        parser.error("Set the staging MCP URL and token using ODOO_AGENT_EVAL_MCP_URL and ODOO_AGENT_EVAL_MCP_TOKEN")
    if not client_name or not re.fullmatch(r"[a-f0-9]{32}", task_id) or not partner_ref:
        parser.error("Set the synthetic staging fixture CLIENT_NAME, TASK_ID and PARTNER_REF")
    try:
        configs = provider_configs()
    except ValueError as exc:
        parser.error(str(exc))
    try:
        results = asyncio.run(run(url, token, list(scenarios(client_name, task_id, partner_ref)),
                                  args.profiles, configs, args.trials))
    except Exception as exc:
        raise SystemExit(f"Staging eval could not discover the catalog ({type(exc).__name__})") from None
    summary = []
    for provider, _, model in configs:
        for profile in args.profiles:
            rows = [row for row in results if row["provider"] == provider and row["profile"] == profile]
            attempted = [row for row in rows if row["status"] != "not_in_profile"]
            summary.append({"provider": provider, "model": model, "profile": profile,
                            "passed": sum(row["status"] == "passed" for row in attempted),
                            "attempted": len(attempted),
                            "catalog_tools": rows[0]["catalog_tools"], "catalog_bytes": rows[0]["catalog_bytes"]})
    print(json.dumps({"summary": summary, "trials": results}, indent=2))
    return int(not any(row["status"] == "passed" for row in results)
               or any(row["status"] == "failed" for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
