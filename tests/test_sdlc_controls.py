import json
from types import SimpleNamespace

import pytest

from deploy.readiness_monitor import advance, record
from deploy.release_gate import WORKFLOWS, trace_links, verified_release
from odoo_agent_server.config import settings
from odoo_agent_server.services.sdlc_incidents import readiness_incidents
from tests.evals.live import CASES, run, score


@pytest.fixture
def release_evidence():
    commit = "a" * 40
    runs = {name: [{"id": 7, "head_sha": commit, "head_branch": "master", "status": "completed",
                    "event": "push", "conclusion": "success"}] for name in WORKFLOWS}

    def get(route):
        if route == "git/ref/heads/master":
            return {"object": {"sha": commit}}
        assert route.startswith("actions/workflows/")
        return {"workflow_runs": runs[route.split("/")[2]]}

    return commit, runs, get


def test_release_binds_ci_to_direct_master_push(release_evidence):
    commit, _, get = release_evidence
    assert verified_release(get, commit, "master") == {"checks": {"ci.yml": 7, "agent-evals.yml": 7}}
    with pytest.raises(ValueError, match="master head"):
        verified_release(get, "9" * 40, "master")
    with pytest.raises(ValueError, match="Only master"):
        verified_release(get, commit, "staging")


@pytest.mark.parametrize("changes", [
    {"status": "in_progress"}, {"conclusion": "failure"}, {"head_sha": "c" * 40},
    {"head_branch": "staging"}, {"event": "pull_request"},
])
def test_release_fails_closed(release_evidence, changes):
    commit, runs, get = release_evidence
    runs["ci.yml"][0].update(changes)
    with pytest.raises(ValueError, match="ci.yml needs a passing run"):
        verified_release(get, commit, "master")


def test_release_waits_for_a_newer_run(release_evidence):
    commit, runs, get = release_evidence
    runs["agent-evals.yml"].append(runs["agent-evals.yml"][0] | {"id": 8, "status": "in_progress"})
    with pytest.raises(ValueError, match="agent-evals.yml needs a passing run"):
        verified_release(get, commit, "master")


def test_optional_review_requires_intent_and_design_links():
    intent = "https://example.test/issues/1"
    design = "https://example.test/docs/1"
    assert trace_links(f"Intent: {intent}\nDesign: {design}") == {"intent": intent, "design": design}
    with pytest.raises(ValueError, match="design link"):
        trace_links(f"Intent: {intent}")


def test_monitor_deduplicates_repeated_failure_and_marks_recovery():
    state = {}
    advance(state, ready=True, commit="a" * 40, now="0")
    for hour in range(1, 8):
        advance(state, ready=False, commit="b" * 40, now=str(hour))
        assert len(state["incidents"]) == int(hour >= 3)
    advance(state, ready=True, commit="c" * 40, now="8")
    assert state["incidents"][0]["recovered_at"] == "8"
    assert state["incidents"][0]["last_ready_commit"] == "a" * 40
    for hour in range(9, 12):
        advance(state, ready=False, commit=None, now=str(hour))
    assert len({row["id"] for row in state["incidents"]}) == 2


def test_monitor_persists_queue_for_api(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "state_dir", str(tmp_path))
    assert readiness_incidents() == {"observed": False, "incidents": []}
    for _ in range(3):
        record(tmp_path, sample=lambda: (False, "b" * 40))
    queue = readiness_incidents()
    assert queue["observed"] is True
    assert queue["incidents"][0]["failed_probes"] == 3
    assert queue["incidents"][0]["observed_commit"] == "b" * 40


def test_live_eval_sends_real_schemas_and_checks_synthetic_decisions():
    requests = []
    expected = iter(CASES)

    def post(url, *, json: dict):
        requests.append((url, json))
        _, _, choices, _ = next(expected)
        name, args = next(iter(choices.items()))
        output = [{"type": "function_call", "name": name, "arguments": dumps(args)}]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"output": output})

    dumps = json.dumps
    results = run(SimpleNamespace(post=post), "configured-model")
    assert all(row["passed"] for row in results)
    assert all(payload["store"] is False for _, payload in requests)
    assert "odoo_search_read" in {tool["name"] for tool in requests[0][1]["tools"]}
    assert not score([{"type": "function_call", "name": "approvals_approve", "arguments": "{}"}], CASES[-1][2])
