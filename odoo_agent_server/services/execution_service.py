"""Task-local clones, bounded file tools and durable command/agent submission.

The API never executes user commands. The separate worker runs them in Docker,
with only the task clone mounted, no host credentials and no network.
"""
from __future__ import annotations

import hashlib
import ast
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from uuid import uuid4
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from ..config import settings, mask_repo_url
from ..execution_schemas import WorkspaceFiles, TaskCheck
from .client_resolver_service import ClientResolverService
from .execution_store import ExecutionStore
from .path_service import resolve_allowed_path
from .repo_service import RepoService
from .approval_service import ApprovalService
from .skill_service import SkillService
from .source_artifact_policy import validate_git_artifacts, validate_source_paths

_INSTANCE = uuid4().hex
_IO_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="execution_git")
_IO_SLOTS = BoundedSemaphore(6)


def _submit_io(callback):
    if not _IO_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Git operation queue is full; finish/poll active work before retrying")
    def run():
        try:
            callback()
        finally:
            _IO_SLOTS.release()
    try:
        return _IO_POOL.submit(run)
    except Exception:
        _IO_SLOTS.release()
        raise


def enabled():
    if not settings.execution_enabled:
        raise HTTPException(503, "Task execution is disabled; configure ODOO_AGENT_EXECUTION_ENABLED and start the execution worker")


def git(argv, cwd, *, timeout=60, env=None):
    """Trusted Git control operations, with bounded in-memory output."""
    clean_env = {"PATH": os.defpath, "HOME": str(Path.home()), "GIT_TERMINAL_PROMPT": "0",
                 "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    if env:
        clean_env.update(env)
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(["git", "-c", f"safe.directory={Path(cwd).resolve()}",
                                    "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
                                    "-c", "maintenance.auto=false", "-c", "gc.auto=0", *argv], cwd=cwd,
                                   env=clean_env, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise HTTPException(409, "Git operation timed out; subprocess tree stopped and source preserved") from exc
        output.seek(0)
        text = mask_repo_url(output.read(32001).decode("utf-8", errors="replace"))
    if process.returncode:
        raise HTTPException(409, f"Git operation failed: {text[:2000]}")
    return text[:32000]


def _plain_remote(url):
    if "://" not in url:
        return url
    parsed = urlsplit(url)
    return urlunsplit((parsed.scheme, parsed.netloc.rsplit("@", 1)[-1], parsed.path, "", ""))


class ExecutionService:
    def __init__(self):
        enabled()
        self.store = ExecutionStore()

    def workspace(self, workspace_id):
        record = self.store.get(workspace_id, "workspace")
        if record["status"] != "ready":
            raise HTTPException(409, "Workspace is not ready")
        return record

    def root(self, workspace_id):
        return self.store.root / "workspaces" / workspace_id / "repo"

    def _publish_remote(self, workspace_id, workspace, client):
        remote = git(["remote", "get-url", "origin"], self.root(workspace_id)).strip()
        source = client.repo if client else git(["remote", "get-url", "origin"], workspace["source_path"]).strip()
        if not RepoService()._remote_matches(remote, source):
            raise HTTPException(409, "Task remote differs from configured source")
        return client.authenticated_repo if client else remote

    def open_qa_snapshot(self, source, key, timeout):
        """Materialize a disposable, read-only test candidate using a private Git index."""
        source = resolve_allowed_path(str(source))
        from ..main import worker_readiness
        if not (source / ".git").exists() or not worker_readiness()["ready"]:
            raise HTTPException(503, "Isolated QA needs a Git checkout and ready worker image")
        record, _ = self.store.create("workspace", key, {"task_description": "Isolated QA snapshot"}, status="initializing")
        workspace_id = record["id"]
        root = self.root(workspace_id)
        try:
            with tempfile.TemporaryDirectory(dir=self.store.root) as temporary:
                env = {"GIT_INDEX_FILE": str(Path(temporary) / "index")}
                git(["read-tree", "HEAD"], source, env=env, timeout=timeout)
                git(["add", "-A", "--", "."], source, env=env, timeout=timeout)
                tree = git(["write-tree"], source, env=env, timeout=timeout).strip()
            root.parent.mkdir(parents=True)
            git(["clone", "--local", "--no-checkout", "--", str(source), str(root)], source, timeout=timeout)
            git(["read-tree", tree], root, timeout=timeout)
            git(["checkout-index", "-a"], root, timeout=timeout)
            candidate = git(["-c", "user.name=Odoo MCP QA", "-c", "user.email=qa@localhost",
                             "commit-tree", tree, "-p", "HEAD", "-m", "Isolated QA candidate"], root, timeout=timeout).strip()
            git(["update-ref", "HEAD", candidate], root, timeout=timeout)
            self.store.update(workspace_id, "workspace", status="ready", phase="verify", qa_only=True,
                              source_path=str(source), base_sha=tree)
            return workspace_id
        except Exception:
            self.store.update(workspace_id, "workspace", status="failed")
            raise

    def start_qa_process(self, request):
        record = self.workspace(request.workspace_id)
        if not record.get("qa_only"):
            raise HTTPException(409, "Expected an isolated QA snapshot")
        from ..main import worker_readiness
        worker = worker_readiness()
        runtime = worker.get("image_id")
        if not worker["ready"] or not str(runtime).startswith("sha256:"):
            raise HTTPException(503, "Isolated worker image is unavailable")
        process, _ = self.store.create("process", request.request_id, request.model_dump(),
                                       data={"runtime_id": runtime, "qa_snapshot": True})
        return self.poll(process["id"], max_bytes=1)

    def tail_process_output(self, process_id):
        log = self.store.root / "logs" / f"{process_id}.log"
        if not log.is_file():
            return ""
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 12000))
            return stream.read(12000).decode("utf-8", errors="replace")

    def target(self, workspace_id, relative, *, directory=False):
        self.workspace(workspace_id)
        root = self.root(workspace_id).resolve()
        rel = Path(relative)
        if rel.is_absolute() or "\x00" in relative or any(p in {"..", ".git"} for p in rel.parts):
            raise HTTPException(400, "Use a task-relative path outside Git internals")
        target = (root / rel).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(403, "Path escapes task workspace")
        # Never expose symlinked Git metadata through an innocent alias.
        if ".git" in target.relative_to(root).parts:
            raise HTTPException(403, "Git internals are not exposed by file tools")
        if directory and not target.is_dir():
            raise HTTPException(404, "Working directory not found")
        return target

    def open(self, request, *, background=False):
        client = ClientResolverService().resolve_client(request.client_name, project_path=request.project_path, require_complete=False)
        source_raw = request.project_path or (client.path if client else None) or settings.target_project_path
        if not source_raw:
            raise HTTPException(400, "Select a client or supply an existing project_path")
        source = resolve_allowed_path(source_raw)
        if not (source / ".git").exists():
            raise HTTPException(409, "Prepare this client's repository with client_check(validate=true) before opening a task")
        record, created = self.store.create("workspace", request.request_id, request.model_dump(), status="initializing", data={"owner_instance": _INSTANCE})
        if not created:
            return self.status(record["id"])
        if background:
            try:
                _submit_io(lambda: self._initialize(request, client, source, record))
            except Exception:
                self.store.update(record["id"], "workspace", status="failed", error="Initialization queue full; source preserved. Retry with a fresh request_id after active work finishes.")
                raise
            return self.status(record["id"])
        return self._initialize(request, client, source, record)

    def _initialize(self, request, client, source, record):
        path = self.root(record["id"])
        try:
            if git(["status", "--porcelain"], source).strip():
                raise HTTPException(409, "Source has uncommitted changes; they were preserved. Commit or stash them before opening a fresh task.")
            path.parent.mkdir(parents=True, mode=0o770)
            base = git(["rev-parse", "HEAD"], source).strip()
            remote = _plain_remote(git(["remote", "get-url", "origin"], source).strip())
            if client and client.repo and not RepoService()._remote_matches(remote, client.repo):
                raise HTTPException(409, "Source checkout remote differs from the selected client")
            source_branch = git(["branch", "--show-current"], source).strip()
            if client and source_branch != client.branch:
                raise HTTPException(409, "Source checkout branch differs from the configured client branch; source preserved")
            # Local clones hard-link immutable Git objects; worktree files and the
            # index stay independent. Containers mount all Git metadata read-only.
            git(["clone", "--local", "--no-checkout", "--", str(source), str(path)], source)
            if request.scope_paths:
                if any(Path(p).is_absolute() or any(part in {"..", ".git"} for part in Path(p).parts) or "\0" in p for p in request.scope_paths):
                    raise HTTPException(400, "Use repository-relative module directories for scope_paths")
                git(["sparse-checkout", "set", "--cone", "--", *request.scope_paths], path)
            configured_branch = client.branch if client else source_branch
            branch = request.branch or configured_branch
            if not RepoService()._safe_branch_name(branch):
                raise HTTPException(409, "Select a valid branch; detached source checkouts need an explicit branch")
            git(["checkout", "-B", branch, base], path)
            git(["remote", "set-url", "origin", remote], path)
            remote_base = None
            if request.fresh:
                target = client.authenticated_repo if client else remote
                # Fetch only in the isolated task. The user's source branch and files never move.
                # Do not persist authenticated URLs in FETCH_HEAD or reflogs: commands
                # can read task Git metadata even though it is mounted read-only.
                prepared_ref = "refs/odoo-mcp/prepared"
                git(["-c", "core.logAllRefUpdates=false", "fetch", "--no-tags", "--no-write-fetch-head", "--",
                     target, f"refs/heads/{configured_branch}:{prepared_ref}"], path, timeout=120)
                remote_base = git(["rev-parse", prepared_ref], path).strip()
                git(["merge", "--ff-only", prepared_ref], path)
                base = git(["rev-parse", "HEAD"], path).strip()
                if base != remote_base:
                    raise HTTPException(409, "Source has unpublished commits; preserved. Publish/reconcile them before starting a fresh task")
            plan = request.accepted_plan
            if plan and base != plan.base_sha:
                raise HTTPException(409, "Checkout base differs from the approved plan; accept a revised plan")
            record = self.store.update(record["id"], "workspace", status="ready", client_name=client.name if client else None,
                                       source_path=str(source), branch=branch, base_sha=base,
                                       remote_base_sha=remote_base, source_branch=configured_branch, phase="inspect",
                                       deploy_branch=client.branch if client else configured_branch,
                                       accepted_plan=plan.model_dump() if plan else None)
            if plan:
                self.store.update(record["id"], "workspace", protected_inputs=self._pin_inputs(record["id"], plan.protected_inputs))
            return self.status(record["id"])
        except Exception as exc:
            detail = getattr(exc, "detail", "Workspace initialization failed; source preserved")
            self.store.update(record["id"], "workspace", status="failed", error=detail,
                              error_type=type(exc).__name__, recovery_action="correct_source_then_retry_new_request_id")
            raise

    @staticmethod
    def public(record):
        return {k: v for k, v in record.items() if k not in {"request", "source_path", "conversation", "model_messages", "pending_response", "next_input"}}

    def status(self, workspace_id, *, detail="full"):
        if detail not in {"full", "progress"}:
            raise HTTPException(422, "Unknown workspace status detail")
        record = self.store.get(workspace_id, "workspace")
        if record["status"] != "ready":
            pending = record["status"] in {"queued", "initializing"}
            if pending and record.get("owner_instance") != _INSTANCE:
                record = self.store.update(workspace_id, "workspace", status="interrupted", error="API restarted during initialization; source preserved. Inspect this task and open a fresh request_id.")
                pending = False
            return {**self.public(record), "workspace_id": workspace_id, "phase": record["status"],
                    "success_allowed": False, "completion_required": pending,
                    "state_class": "running" if pending else "blocked",
                    "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": workspace_id}} if pending else None}
        # Publishing owns the mutation lock; progress reads must not wait behind
        # a slow network push or attempt to inspect files mid-commit.
        if record.get("publishing") and record.get("publishing_owner") != _INSTANCE:
            record = self.store.update(workspace_id, "workspace", publishing=False, phase="needs_review",
                                       error="API restarted during publishing; inspect local and remote SHA before any new publish")
        if record.get("publishing"):
            return {**self.public(record), "workspace_id": workspace_id, "success_allowed": False,
                    "completion_required": True, "state_class": "running",
                    "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": workspace_id}}}
        if detail == "progress":
            pending = [p for p in self.store.pending("process") if p["request"]["workspace_id"] == workspace_id]
            return {**self.public(record), "workspace_id": workspace_id,
                    "last_known_phase": record.get("phase", "inspect"), "phase": "running" if pending else "verify",
                    "verification": {"ready": False, "reason": "progress_only"}, "fresh_verification": False,
                    "success_allowed": False, "completion_required": True, "deployment": "not_deployed",
                    "next_call": {"tool": "execution_process_poll", "arguments": {"process_id": pending[0]["id"]}}
                    if pending else {"tool": "execution_workspace_status", "arguments": {"workspace_id": workspace_id, "detail": "full"}}}
        try:
            with self.store.workspace_lock(workspace_id, blocking=False):
                return self._status(workspace_id)
        except BlockingIOError:
            record = self.workspace(workspace_id)
            return {**self.public(record), "workspace_id": workspace_id, "success_allowed": False,
                    "completion_required": True, "state_class": "running", "status": "running", "fresh_verification": False,
                    "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": workspace_id}}}

    def _status(self, workspace_id):
        record = self.workspace(workspace_id)
        dirty = git(["status", "--short"], self.root(workspace_id))
        pending = [p for p in self.store.pending("process") if p["request"]["workspace_id"] == workspace_id]
        busy = bool(pending)
        verification = self.verification(workspace_id) if not busy else {"ready": False, "reason": "command_pending"}
        phase = record.get("phase", "inspect")
        if phase in {"commit", "done"} and not busy:
            if record.get("published_tree") != verification.get("tree"):
                phase = "edit"
            elif not verification.get("ready"):
                phase = "verify"
        if (phase == "commit" and record.get("published_commit") and record.get("pushed") is False
                and record.get("published_tree") == verification.get("tree") and verification.get("ready")):
            phase = "done"
        if verification.get("ready") and phase in {"inspect", "edit", "verify", "repair"}:
            phase = "verify"
        next_call = {"tool": "execution_files", "arguments": {"workspace_id": workspace_id}}
        argument_request = None
        if not record.get("checks") or "required_layers" not in record:
            next_call = None
            argument_request = {"tool": "execution_task_plan", "arguments": {"workspace_id": workspace_id},
                                "required_generated_arguments": ["checks"],
                                "instruction": "Generate task-specific verification commands from source and acceptance criteria; call execution_task_plan. No user input is needed for technical test selection."}
            if record.get("checks"):
                argument_request["arguments"]["checks"] = record["checks"]
                argument_request["required_generated_arguments"] = ["checks", "required_layers"]
                argument_request["instruction"] = "Classify existing checks into verification layers and declare required_layers. Preserve their names/commands; rerun after upgrade."
        elif verification.get("next_check") and phase not in {"inspect", "repair"}:
            check = {k: v for k, v in verification["next_check"].items() if k in {"name", "argv", "cwd", "timeout_seconds"}}
            next_call = {"tool": "execution_process_start", "arguments": {"workspace_id": workspace_id, **check,
                         "check_name": check["name"], "request_id": f"check-{workspace_id[:8]}-{os.urandom(6).hex()}"}}
            next_call["arguments"].pop("name")
        elif verification.get("ready") and phase != "done":
            next_call = {"tool": "execution_publish", "arguments": {"workspace_id": workspace_id,
                         "message": record["request"]["task_description"][:2000],
                         "push": record.get("completion_target") != "commit",
                         "request_id": f"publish-{workspace_id[:8]}-{verification['tree'][:16]}-{(record.get('remote_base_sha') or '')[:8]}"}}
        if phase == "sync_required":
            next_call = {"tool": "execution_workspace_sync", "arguments": {"workspace_id": workspace_id, "request_id": f"sync-{workspace_id[:8]}-{os.urandom(6).hex()}"}}
        if phase == "repair":
            next_call = {"tool": "execution_files", "arguments": {"workspace_id": workspace_id, "operation": "diff"}}
        if verification.get("needs_input") or phase in {"needs_review", "needs_input", "configuration_required"}:
            next_call = None
        if busy:
            process = pending[0]
            next_call = {"tool": "execution_process_poll", "arguments": {"process_id": process["id"]}}
        elif phase == "done":
            next_call = None
        return {**self.public(record), "workspace_id": record["id"], "changes": dirty,
                "phase": phase, "verification": verification, "fresh_verification": not busy, "changes_truncated": len(dirty) >= 32000,
                "argument_request": argument_request,
                "success_allowed": phase == "done",
                "input_required": phase in {"needs_review", "needs_input", "configuration_required"},
                "completion_required": phase != "done", "deployment": "not_deployed", "next_call": next_call}

    def tree(self, workspace_id):
        """Exact prospective commit tree, including untracked files, modes and deletions.

        A private index avoids staging user changes. Git's normal ignore rules apply,
        exactly as they do to publish's git add -A. No truncated diff is hashed.
        """
        root = self.root(workspace_id)
        with tempfile.TemporaryDirectory(dir=self.store.root) as temp:
            index = Path(temp) / "index"
            # Preserve the original index timestamp: advancing it while copying
            # can hide a same-size edit from Git's racy-index content check.
            shutil.copy2(root / ".git" / "index", index)
            env = {"GIT_INDEX_FILE": str(index)}
            git(["add", "-A", "--", "."], root, env=env)
            return git(["write-tree"], root, env=env).strip()

    def _input_digest(self, workspace_id, relative):
        try:
            target = self.target(workspace_id, relative)
            if target.is_file():
                with target.open("rb") as stream:
                    return hashlib.file_digest(stream, "sha256").hexdigest()
            if target.is_dir():
                digest = hashlib.sha256()
                for count, path in enumerate(self._walk(target), 1):
                    if count > 2000:
                        raise HTTPException(409, "Acceptance input directory is too broad")
                    digest.update(str(path.relative_to(target)).encode() + b"\0")
                    if path.is_symlink():
                        digest.update(os.readlink(path).encode() + b"\0")
                    elif path.is_file():
                        with path.open("rb") as stream:
                            digest.update(hashlib.file_digest(stream, "sha256").digest())
                return digest.hexdigest()
        except (OSError, HTTPException):
            return None
        return None

    def _pin_inputs(self, workspace_id, paths, *, required=True):
        pinned = {}
        root = self.root(workspace_id).resolve()
        for relative in paths:
            target = self.target(workspace_id, relative)
            name = target.relative_to(root).as_posix()
            digest = self._input_digest(workspace_id, name)
            if digest is None:
                if required:
                    raise HTTPException(409, f"Cannot snapshot acceptance input: {name}")
                continue
            pinned[name] = digest
        return pinned

    @staticmethod
    def _enforce_plan_paths(workspace, paths):
        from .git_service import path_in_commit_scope

        accepted = workspace.get("accepted_plan")
        protected = list(workspace.get("protected_inputs", {}))
        for path in paths:
            if path_in_commit_scope(path, protected) or any(item.startswith(path + "/") for item in protected):
                raise HTTPException(409, f"Acceptance input is frozen: {path}. Use an approved plan revision.")
            if accepted and not path_in_commit_scope(path, accepted["scope_paths"]):
                raise HTTPException(409, f"Path is outside the accepted plan: {path}")

    def _changed_plan_paths(self, workspace_id, tree):
        root = self.root(workspace_id)
        base = self.workspace(workspace_id)["accepted_plan"]["base_sha"]
        output = git(["diff", "--name-only", "--no-renames", "-z", base, tree, "--"], root)
        if len(output) >= 32000:
            raise HTTPException(409, "Approved plan change list exceeds the review limit")
        return [path for path in output.split("\0") if path]

    def plan(self, request):
        with self.store.workspace_lock(request.workspace_id):
            self.assert_idle(request.workspace_id)
            workspace = self.workspace(request.workspace_id)
            if workspace.get("qa_only"):
                raise HTTPException(409, "QA snapshots are internal")
            accepted = workspace.get("accepted_plan")
            if accepted and not set(accepted["required_layers"]).issubset(request.required_layers):
                raise HTTPException(409, "Check plan must cover every layer in the accepted plan")
            checks = [c.model_dump() for c in request.checks]
            if not set(request.required_layers).issubset({c["layer"] for c in checks}):
                raise HTTPException(400, "Every required verification layer needs a planned check")
            if len({c["name"] for c in checks}) != len(checks):
                raise HTTPException(400, "Check names must be unique")
            for check in checks:
                self.target(request.workspace_id, check["cwd"], directory=True)
                self.validate_argv(check["argv"])
                self.validate_check(request.workspace_id, check)
            skills = [SkillService().read(name) for name in dict.fromkeys(request.skills)]
            skill_refs = [{"name": s["name"], "sha256": hashlib.sha256(s["content"].encode()).hexdigest()} for s in skills]
            previous_skills = {s["name"]: s for s in workspace.get("selected_skills", [])}
            changed_skills = {s["name"] for s in skill_refs if previous_skills.get(s["name"]) != s}
            skill_refs = list({**previous_skills, **{s["name"]: s for s in skill_refs}}.values())
            contract = {"checks": checks, "selected_skills": skill_refs, "max_repair_attempts": request.max_repair_attempts,
                        "required_layers": sorted(set(request.required_layers))}
            old = {c["name"]: TaskCheck.model_validate(c).model_dump() for c in workspace.get("checks", [])}
            new = {c["name"]: c for c in checks}
            replacements = request.replace_unavailable_checks
            if replacements and not request.replacement_reason:
                raise HTTPException(400, "Runtime check replacement needs an acceptance-equivalence explanation")
            for name, replacement in replacements.items():
                result = workspace.get("check_results", {}).get(name, {})
                if (name not in old or name in new or replacement not in new or replacement in old
                        or result.get("status") != "runtime_unavailable"
                        or old[name]["layer"] != new[replacement]["layer"]):
                    raise HTTPException(409, "Only recorded runtime-unavailable checks may be replaced by a new check in the same layer")
                from .check_scope import same_acceptance_command
                if (not same_acceptance_command(old[name]["argv"], new[replacement]["argv"], self.root(request.workspace_id))
                        or old[name]["cwd"] != new[replacement]["cwd"]
                        or new[replacement]["timeout_seconds"] < old[name]["timeout_seconds"]
                        or not set(old[name]["output_dirs"]).issubset(new[replacement]["output_dirs"])):
                    raise HTTPException(409, "Runtime recovery must preserve acceptance arguments, source scope and outputs; only the Python interpreter may change. Configure the runtime and rerun the original assertions.")
            legacy_plan = "required_layers" not in workspace
            def strengthens(name, check):
                candidate = new.get(name, {})
                semantic_fields = ("name", "argv", "cwd") if legacy_plan else ("name", "argv", "cwd", "layer")
                return (all(candidate.get(k) == check[k] for k in semantic_fields)
                        and set(check["output_dirs"]).issubset(candidate.get("output_dirs", []))
                        and candidate.get("timeout_seconds", 0) >= check["timeout_seconds"])
            if old and (any(not strengthens(name, check) for name, check in old.items() if name not in replacements)
                        or (not legacy_plan and not set(workspace["required_layers"]).issubset(contract["required_layers"]))
                        or workspace.get("max_repair_attempts", 3) != request.max_repair_attempts):
                raise HTTPException(409, "Plans may add checks/layers, but cannot remove or replace acceptance checks or reset the repair budget")
            results = dict(workspace.get("check_results", {}))
            for name, check in old.items():
                if new.get(name) != check:
                    results.pop(name, None)
            if replacements:
                history = list(workspace.get("plan_revisions", []))
                history.append({"replacements": replacements, "reason": request.replacement_reason,
                    "previous_checks": {name: old[name] for name in replacements},
                    "previous_results": {name: workspace.get("check_results", {}).get(name) for name in replacements},
                    "tree": self.tree(request.workspace_id), "runtime_id": self.runtime_id()})
                contract["plan_revisions"] = history
                contract["phase"] = "verify"
                contract["runtime_error"] = None
            contract["check_results"] = results
            protected = dict(workspace.get("protected_inputs", {}))
            from .check_scope import test_targets
            for check in checks:
                runner, targets = test_targets(check["argv"])
                if runner:
                    cwd = Path(check["cwd"])
                    inputs = [str(cwd / target.split("::", 1)[0]) for target in targets if target != "."]
                    if not inputs:
                        inputs = [str(cwd / "tests")]
                    inputs += [str(cwd / filename) for filename in ("conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini")]
                    protected = {**self._pin_inputs(request.workspace_id, inputs, required=False), **protected}
            contract["protected_inputs"] = protected
            self.store.update(request.workspace_id, "workspace", **contract)
            return {**self._status(request.workspace_id), "skills": [s for s in skills if s["name"] in changed_skills]}

    def verification(self, workspace_id):
        workspace = self.workspace(workspace_id)
        tree = self.tree(workspace_id)
        results = workspace.get("check_results", {})
        runtime_id = self.runtime_id()
        missing = [c for c in workspace.get("checks", []) if not (
            results.get(c["name"], {}).get("status") == "succeeded" and results[c["name"]].get("tree") == tree
            and results[c["name"]].get("runtime_id") == runtime_id)]
        failures = workspace.get("failure_streaks", {})
        exhausted = any(value.get("count", 0) >= workspace.get("max_repair_attempts", 3) and value.get("tree") == tree for value in failures.values())
        passed_layers = sorted({c.get("layer", "unspecified") for c in workspace.get("checks", []) if c not in missing})
        required = workspace.get("required_layers", ["unit"])
        missing_layers = sorted(set(required) - set(passed_layers))
        changed_inputs = [path for path, digest in workspace.get("protected_inputs", {}).items()
                          if self._input_digest(workspace_id, path) != digest]
        return {"ready": bool(workspace.get("checks")) and "required_layers" in workspace and not missing and not missing_layers and not exhausted and not changed_inputs,
                "tree": tree, "missing_checks": [c["name"] for c in missing],
                "scope": "declared_checks_only", "passed_layers": passed_layers, "missing_layers": missing_layers,
                "orm_verified": "orm" in passed_layers, "deployment_verified": False,
                "next_check": missing[0] if missing and not exhausted else None,
                "repair_attempts": workspace.get("repair_attempts", 0), "needs_input": exhausted or bool(changed_inputs),
                "changed_acceptance_inputs": changed_inputs,
                "results": results}

    def runtime_id(self):
        capabilities = self.store._read(self.store.root / "capabilities.json") or {}
        return capabilities.get("image_id", settings.execution_image) if capabilities.get("image", settings.execution_image) == settings.execution_image else settings.execution_image

    def validate_check(self, workspace_id, check):
        argv = check["argv"]
        if Path(argv[0]).name in {"true", "echo"}:
            raise HTTPException(400, "A no-op command is not an acceptance check")
        if "-c" in argv and Path(argv[0]).name.startswith("python"):
            code = argv[argv.index("-c") + 1] if argv.index("-c") + 1 < len(argv) else ""
            try:
                nodes = ast.parse(code).body
                def inert(node):
                    return (isinstance(node, ast.Pass) or isinstance(node, ast.Expr) and (
                        isinstance(node.value, ast.Constant) or isinstance(node.value, ast.Call)
                        and isinstance(node.value.func, ast.Name) and node.value.func.id == "print"))
                if not nodes or all(inert(node) for node in nodes):
                    raise HTTPException(400, "Empty commands and printing output alone are not verification")
            except SyntaxError:
                pass  # A failing command is still useful evidence; the worker records it.
        capabilities = self.store._read(self.store.root / "capabilities.json") or {}
        if capabilities.get("image") != settings.execution_image:
            capabilities = {}
        from .check_scope import test_targets, needs_odoo
        runner, targets = test_targets(argv)
        root = self.root(workspace_id).resolve()
        cwd = self.target(workspace_id, check.get("cwd", "."), directory=True)
        collection = []
        if runner:
            for name in targets or ["."]:
                target = self.target(workspace_id, str(cwd.relative_to(root) / name))
                if runner == "pytest" and "--pyargs" in argv and not target.exists():
                    target = self.target(workspace_id, str(cwd.relative_to(root) / (name + ".py")))
                if runner == "unittest" and not target.exists():
                    # Dotted selectors may end in class/method names, not file names.
                    parts = Path(name).with_suffix("").parts
                    for end in range(len(parts) - 1, 0, -1):
                        candidate = str(Path(*parts[:end])) + ".py"
                        resolved = self.target(workspace_id, str(cwd.relative_to(root) / candidate))
                        if resolved.is_file():
                            target = resolved
                            break
                collection.append(target)
                if target.is_dir():
                    for candidate in target.rglob("*.py"):
                        if len(collection) >= 2000:
                            raise HTTPException(409, "Test collection exceeds preflight budget; select explicit relevant test files")
                        collection.append(self.target(workspace_id, str(candidate.relative_to(root))))
        if runner and not capabilities.get("odoo") and any(needs_odoo(root, str(path.relative_to(root))) for path in collection):
            raise HTTPException(409, {"error_code": "runtime_unavailable", "required_runtime": "odoo",
                "message": "Test collection imports Odoo through the test or parent package. Use a standalone pure-logic check outside the addon package, or configure an isolated Odoo runtime/database before planning this command.",
                "recovery_action": "select_runtime_compatible_check_before_saving_plan"})
        if check["layer"] == "orm" and not capabilities.get("odoo"):
            raise HTTPException(409, {"error_code": "runtime_unavailable", "required_runtime": "odoo", "message": "Configure an Odoo test runtime/image before selecting ORM checks; no functional verification was performed."})
        if Path(argv[0]).name == "npm" and not capabilities.get("npm"):
            raise HTTPException(409, {"error_code": "runtime_unavailable", "required_runtime": "npm"})
        for directory in check["output_dirs"]:
            validate_source_paths(self.root(workspace_id), [directory + "/probe.py"])
            target = self.target(workspace_id, directory)
            if (not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", directory) or directory == "."
                    or (target.exists() and not target.is_dir())
                    or git(["ls-files", "--cached", "--others", "--exclude-standard", "--", directory], self.root(workspace_id)).strip()):
                raise HTTPException(400, "Writable outputs must be untracked directories outside source files")

    @staticmethod
    def validate_argv(argv):
        if any("\0" in arg or len(arg) > 16000 for arg in argv):
            raise HTTPException(400, "Invalid command argument")

    def finish_process(self, record, status, **details):
        """Persist worker evidence before making a completed command publishable."""
        ws = record["request"]["workspace_id"]
        with self.store.workspace_lock(ws):
            workspace = self.workspace(ws)
            check = record["request"].get("check_name")
            phase = "edit"
            if check:
                tree = self.tree(ws)
                if status == "succeeded" and tree != record.get("input_tree"):
                    status = "verification_invalidated"
                    details["error"] = "Source changed during verification; rerun against unchanged source"
                results = workspace.get("check_results", {})
                results[check] = {"process_id": record["id"], "status": status, "tree": tree,
                                  "runtime_id": record.get("runtime_id")}
                attempts = workspace.get("repair_attempts", 0) + (status != "succeeded")
                streaks = workspace.get("failure_streaks", {})
                previous = streaks.get(check, {})
                count = 0 if status in {"succeeded", "runtime_unavailable"} else (previous.get("count", 0) + 1 if previous.get("tree") == tree else 1)
                streaks[check] = {"tree": tree, "count": count}
                phase = "verify" if status == "succeeded" else "repair"
                if count >= workspace.get("max_repair_attempts", 3):
                    phase = "needs_input"
                if status == "runtime_unavailable":
                    phase = "configuration_required"
                self.store.update(ws, "workspace", check_results=results, repair_attempts=attempts, failure_streaks=streaks, phase=phase,
                                  runtime_error=details.get("error") if status == "runtime_unavailable" else None)
            else:
                self.store.update(ws, "workspace", phase="done" if record.get("qa_snapshot") else phase)
            return self.store.update(record["id"], "process", status=status, **details)

    def files(self, request: WorkspaceFiles):
        # File reads also wait for commands: a running container could otherwise
        # swap a path into a symlink between containment checking and opening.
        if self.workspace(request.workspace_id).get("publishing"):
            raise HTTPException(409, "Publishing is active; poll its operation before file access")
        with self.store.workspace_lock(request.workspace_id):
            self.assert_idle(request.workspace_id)
            return self._files(request)

    def assert_idle(self, workspace_id):
        if self.workspace(workspace_id).get("publishing"):
            raise HTTPException(409, "Publishing is active; poll its operation before editing or executing commands")
        if any(record["request"]["workspace_id"] == workspace_id for record in self.store.pending("process")):
            raise HTTPException(409, "Workspace has a queued/running command; poll or cancel it before editing or publishing")

    def _files(self, request: WorkspaceFiles):
        workspace = self.workspace(request.workspace_id)
        if workspace.get("qa_only"):
            raise HTTPException(409, "QA snapshots are internal and immutable")
        if request.operation in {"batch", "write"}:
            paths = [request.path] if request.operation == "write" else [
                path for edit in request.edits or [] for path in (edit.path, edit.destination) if path
            ]
            normalized = [self.target(request.workspace_id, path).relative_to(self.root(request.workspace_id).resolve()).as_posix() for path in paths]
            self._enforce_plan_paths(workspace, normalized)
        if request.operation == "batch":
            from .task_edit_service import apply_edits
            return apply_edits(self, request.workspace_id, request.edits)
        target = self.target(request.workspace_id, request.path)
        if request.operation == "diff":
            diff = git(["diff", "--no-ext-diff", "--no-textconv", "HEAD", "--", request.path], self.root(request.workspace_id))
            return {"diff": diff, "truncated": len(diff) >= 32000,
                    "note": "Untracked files appear in execution_workspace_status.changes; read them separately."}
        if request.operation == "read":
            if not target.is_file():
                raise HTTPException(404, "File not found")
            if target.stat().st_size > 2_000_000:
                raise HTTPException(413, "File exceeds the 2 MB file-tool limit")
            raw = target.read_bytes()
            return {"path": request.path, "content": raw[request.offset:request.offset + request.limit].decode("utf-8", errors="replace"),
                    "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw),
                    "next_offset": min(len(raw), request.offset + request.limit)}
        if request.operation == "write":
            validate_source_paths(self.root(request.workspace_id), [request.path])
            if request.content is None:
                raise HTTPException(400, "content is required for write")
            if target.exists() and not target.is_file():
                raise HTTPException(400, "Target is not a file")
            if target.exists() and target.stat().st_size > 2_000_000:
                raise HTTPException(413, "Existing file exceeds the 2 MB limit")
            old_hash = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else None
            if old_hash != request.expected_sha256:
                raise HTTPException(409, "Read the current file and supply its expected_sha256; omit it only for a new file")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
                temp = Path(f.name)
                f.write(request.content.encode())
            if target.exists():
                temp.chmod(target.stat().st_mode & 0o777)
            else:
                temp.chmod(0o660)
            temp.replace(target)
            self.store.update(request.workspace_id, "workspace", phase="edit")
            return {"status": "written", "path": request.path, "sha256": hashlib.sha256(request.content.encode()).hexdigest(), "deployment": "not_deployed"}
        root = self.root(request.workspace_id).resolve()
        if request.operation == "search" and not request.query:
            raise HTTPException(400, "query is required for search")
        results, scanned, budget, truncated = [], 0, 0, False
        candidates = [target] if target.is_file() else self._walk(target)
        for p in candidates:
            if p.is_symlink() or not p.is_file():
                continue
            scanned += 1
            if scanned > 2000 or budget > 5_000_000 or len(results) >= 200:
                truncated = True
                break
            rel = str(p.relative_to(root))
            if request.operation == "list":
                results.append(rel)
            elif p.stat().st_size <= 500000:
                raw = p.read_bytes()
                budget += len(raw)
                if b"\0" in raw:
                    continue
                for line, text in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
                    if request.query in text:
                        results.append({"path": rel, "line": line, "text": text[:500]})
                        if len(results) >= 200:
                            truncated = True
                            break
        return {"results": results, "truncated": truncated, "files_scanned": scanned}

    @staticmethod
    def _walk(path):
        for parent, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if d not in {".git", "node_modules", ".venv", "__pycache__"} and not Path(parent, d).is_symlink())
            for name in sorted(files):
                yield Path(parent, name)

    def start_process(self, request):
        if self.workspace(request.workspace_id).get("qa_only"):
            raise HTTPException(409, "QA snapshots accept only server-owned checks")
        if self.workspace(request.workspace_id).get("publishing"):
            raise HTTPException(409, "Publishing is active; poll its operation before submitting commands")
        self.target(request.workspace_id, request.cwd, directory=True)
        self.validate_argv(request.argv)
        with self.store.workspace_lock(request.workspace_id):
            existing = self.store.existing("process", request.request_id, request.model_dump())
            if existing:
                return self.poll(existing["id"])
            self.assert_idle(request.workspace_id)
            workspace = self.workspace(request.workspace_id)
            data = {"runtime_id": self.runtime_id()}
            if request.check_name:
                check = next((c for c in workspace.get("checks", []) if c["name"] == request.check_name), None)
                if not check or any(check[k] != getattr(request, k) for k in ("argv", "cwd", "timeout_seconds")):
                    raise HTTPException(409, "Verification command must exactly match a named task-plan check")
                self.validate_check(request.workspace_id, TaskCheck.model_validate(check).model_dump())
                verification = self.verification(request.workspace_id)
                if verification["needs_input"]:
                    raise HTTPException(409, "Repair budget exhausted; inspect failures and start a new scoped task")
                data["input_tree"] = verification["tree"]
            record, _ = self.store.create("process", request.request_id, request.model_dump(), data=data)
            changes = {"phase": "verify" if request.check_name else "edit"}
            if request.check_name:
                results = workspace.get("check_results", {})
                results[request.check_name] = {"status": "queued", "process_id": record["id"], "tree": data["input_tree"]}
                changes["check_results"] = results
            self.store.update(request.workspace_id, "workspace", **changes)
        return self.poll(record["id"])

    def publish(self, request):
        with self.store.workspace_lock(request.workspace_id):
            existing = self.store.existing("publish", request.request_id, request.model_dump())
            if existing:
                return self.public(existing)
            self.assert_idle(request.workspace_id)
            return self._publish(request)

    def sync_background(self, request):
        self.workspace(request.workspace_id)
        record, created = self.store.create("operation", f"sync:{request.request_id}", request.model_dump(), data={"owner_instance": _INSTANCE, "operation_type": "sync"})
        if created:
            def run():
                self.store.update(record["id"], "operation", status="running")
                try:
                    result = self.sync(request)
                    self.store.update(record["id"], "operation", status="succeeded", result=result)
                except HTTPException as exc:
                    retryable = isinstance(exc.detail, dict) and exc.detail.get("error_code") == "resolution_stale"
                    self.store.update(record["id"], "operation", status="retry_required" if retryable else "needs_review", error=exc.detail)
                except Exception:
                    self.store.update(record["id"], "operation", status="needs_review", error="Sync interrupted; source and snapshot preserved")
            try:
                _submit_io(run)
            except Exception:
                self.store.update(record["id"], "operation", status="needs_review", error="Git queue full; retry with a fresh request_id")
                raise
        return self.operation_status(record["id"])

    def sync(self, request):
        """Merge in a disposable clone. Promote only a complete, conflict-free tree."""
        wid = request.workspace_id
        with self.store.workspace_lock(wid):
            self.assert_idle(wid)
            ws = self.workspace(wid)
            root = self.root(wid)
            client = ClientResolverService().resolve_client(ws.get("client_name"), project_path=ws["source_path"], require_complete=False)
            target = client.authenticated_repo if client else git(["remote", "get-url", "origin"], root).strip()
            branch = ws["source_branch"]
            error = ws.get("error") or {}
            known_advanced = (ws.get("phase") == "sync_required" and isinstance(error, dict)
                              and error.get("actual_head") and error["actual_head"] != ws.get("remote_base_sha")
                              and not request.resolutions)
            if not known_advanced:
                advertised = git(["ls-remote", "--heads", "--", target, f"refs/heads/{branch}"], root, timeout=20).split()
                if not advertised:
                    raise HTTPException(409, {"error_code": "branch_missing", "message": "Remote branch was not advertised; check the configured branch before syncing"})
                if request.resolutions and request.expected_remote_sha != advertised[0]:
                    raise HTTPException(409, {"error_code": "resolution_stale", "actual_head": advertised[0], "message": "Remote moved; inspect conflicts again before resolving"})
                if advertised[0] == ws.get("remote_base_sha"):
                    return {"status": "up_to_date", "workspace_id": wid, "remote_sha": advertised[0], "verification_preserved": True}
            ref = "refs/odoo-mcp/sync-remote"
            git(["-c", "core.logAllRefUpdates=false", "fetch", "--no-tags", "--no-write-fetch-head", "--", target, f"+refs/heads/{branch}:{ref}"], root, timeout=120)
            latest = git(["rev-parse", ref], root).strip()
            if request.resolutions and request.expected_remote_sha != latest:
                raise HTTPException(409, {"error_code": "resolution_stale", "actual_head": latest, "message": "Remote moved; inspect conflicts again before resolving"})
            if latest == ws.get("remote_base_sha"):
                return {"status": "up_to_date", "workspace_id": wid, "remote_sha": latest}
            if ws.get("accepted_plan") and latest != ws["accepted_plan"]["base_sha"]:
                raise HTTPException(409, "Upstream changed since plan approval. Preserve the workspace and approve a revised plan against the new base.")
            # Each call performs one bounded merge, not an internal retry loop.
            # Independent upstream updates must not exhaust a lifetime quota.
            old_head = git(["rev-parse", "HEAD"], root).strip()
            tree = self.tree(wid)
            identity = {"GIT_AUTHOR_NAME": settings.git_author_name, "GIT_AUTHOR_EMAIL": settings.git_author_email,
                        "GIT_COMMITTER_NAME": settings.git_author_name, "GIT_COMMITTER_EMAIL": settings.git_author_email}
            snapshot = git(["commit-tree", tree, "-p", old_head, "-m", "MCP preserved pre-sync work"], root, env=identity).strip()
            git(["update-ref", f"refs/odoo-mcp/snapshots/{snapshot}", snapshot], root)
            with tempfile.TemporaryDirectory(dir=self.store.root) as directory:
                candidate = Path(directory) / "repo"
                git(["clone", "--local", "--no-checkout", "--", str(root), str(candidate)], root)
                git(["checkout", "--detach", snapshot], candidate)
                try:
                    git(["merge", "--no-commit", "--no-ff", latest], candidate, env=identity)
                except HTTPException:
                    raw = git(["diff", "--name-only", "--diff-filter=U", "-z"], candidate)
                    conflicts = [path for path in raw.split("\0") if path]
                    if not conflicts or len(raw) >= 32000 or len(conflicts) > 25:
                        raise
                    if set(request.resolutions) - set(conflicts):
                        raise HTTPException(400, "Supply resolutions only for current conflicting files")
                    if set(request.resolutions) != set(conflicts):
                        details = [{"path": path, "diff": git(["diff", "--", path], candidate)[:4000]} for path in conflicts]
                        return {"status": "merge_conflict", "workspace_id": wid, "remote_sha": latest, "snapshot_sha": snapshot,
                                "conflicts": details, "source_preserved": True,
                                "instruction": "Resolve both intents; call execution_workspace_sync with a new request_id, expected_remote_sha and resolutions for every conflicting path. Ask the user only for ambiguous business intent."}
                    for path, content in request.resolutions.items():
                        dest = candidate / path
                        if Path(path).is_absolute() or ".git" in Path(path).parts or not dest.parent.resolve().is_relative_to(candidate.resolve()):
                            raise HTTPException(400, "Unsafe resolution path")
                        if content is not None and (len(content.encode()) > 2_000_000 or re.search(r"(?m)^(<{7}|={7}|>{7})( |$)", content)):
                            raise HTTPException(400, "Resolution is too large or still contains conflict markers")
                        mode = dest.lstat().st_mode & 0o777 if dest.exists() and not dest.is_symlink() else 0o660
                        dest.unlink(missing_ok=True)
                        if content is not None:
                            dest.write_text(content)
                            dest.chmod(mode)
                        git(["add", "-A", "--", path], candidate)
                merged = git(["write-tree"], candidate).strip()
                # Local clone objects are hard-linked, but newly created trees are
                # not: import the merged tree through a temporary commit.
                merged_commit = git(["commit-tree", merged, "-p", snapshot, "-m", "MCP merged work"], candidate, env=identity).strip()
                git(["fetch", "--no-tags", "--no-write-fetch-head", "--", str(candidate), merged_commit], root)
                try:
                    git(["reset", "--soft", latest], root)
                    git(["read-tree", "--reset", "-u", merged], root)
                except Exception:
                    git(["reset", "--soft", old_head], root)
                    git(["read-tree", "--reset", "-u", tree], root)
                    raise
            self.store.update(wid, "workspace", base_sha=latest, remote_base_sha=latest, check_results={}, failure_streaks={},
                              phase="verify", error=None, published_tree=None, published_commit=None, pushed=False,
                              sync_attempts=ws.get("sync_attempts", 0) + 1, sync_snapshot=snapshot)
            return {"status": "synced", "workspace_id": wid, "remote_sha": latest, "snapshot_sha": snapshot,
                    "verification_required": True, "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": wid}}}

    def publish_background(self, request):
        self.workspace(request.workspace_id)
        key = f"publish:{request.request_id}:{request.approval_id or 'pending'}"
        record, created = self.store.create("operation", key, request.model_dump(), data={"owner_instance": _INSTANCE})
        if created:
            def run():
                self.store.update(record["id"], "operation", status="running")
                try:
                    result = self.publish(request)
                    self.store.update(record["id"], "operation", status="succeeded" if result.get("status") == "succeeded" else "needs_review", result=result)
                except HTTPException as exc:
                    if isinstance(exc.detail, dict) and exc.detail.get("approval_required"):
                        self.store.update(record["id"], "operation", status="approval_required", approval=exc.detail)
                    elif isinstance(exc.detail, dict) and exc.detail.get("error_code") == "remote_advanced":
                        self.store.update(record["id"], "operation", status="sync_required", error=exc.detail)
                    elif isinstance(exc.detail, dict) and exc.detail.get("verification"):
                        self.store.update(record["id"], "operation", status="verification_required", verification=exc.detail["verification"])
                    else:
                        self.store.update(record["id"], "operation", status="needs_review", error=mask_repo_url(str(exc.detail))[:1500])
                except Exception as exc:
                    self.store.update(record["id"], "operation", status="needs_review", error=f"Publish interrupted ({type(exc).__name__}); inspect SHA before retry")
            try:
                _submit_io(run)
            except Exception:
                self.store.update(record["id"], "operation", status="needs_review", error="Git operation queue full; retry later with a fresh request_id")
                raise
        return self.operation_status(record["id"])

    def operation_status(self, operation_id):
        record = self.store.get(operation_id, "operation")
        if record["status"] == "expired":
            raise HTTPException(410, {"error_code": "execution_expired", "message": "Operation history expired under retention; inspect the current workspace before starting new work. Do not replay an old mutation."})
        request = record["request"]
        if record["status"] in {"queued", "running"} and record.get("owner_instance") != _INSTANCE:
            record = self.store.update(operation_id, "operation", status="needs_review", error="API restarted; inspect task/local/remote SHA before creating a new request")
        active = record["status"] in {"queued", "running"}
        if record.get("operation_type") == "sync" and not active:
            result = record.get("result") or {}
            out = {"status": record["status"], "operation_id": operation_id, "result": result, "error": record.get("error"),
                   "success_allowed": False, "completion_required": True,
                   "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": request["workspace_id"]}}}
            if result.get("status") == "merge_conflict":
                out.update(status="merge_conflict", next_call=None, input_required=False,
                           argument_request={"tool": "execution_workspace_sync", "arguments": {"workspace_id": request["workspace_id"],
                               "request_id": "resolve-" + os.urandom(8).hex(), "expected_remote_sha": result["remote_sha"]},
                               "required_generated_arguments": ["resolutions"], "instruction": result["instruction"]})
            elif record["status"] == "retry_required":
                out.update(input_required=False, next_call={"tool": "execution_workspace_sync", "arguments": {
                    "workspace_id": request["workspace_id"], "request_id": "refresh-" + os.urandom(8).hex()}},
                    next_action="Reinspect latest remote once; discard stale resolutions and follow fresh conflict details. No user decision is required for this refresh.")
            elif record["status"] != "succeeded":
                out.update(next_call=None, input_required=True)
            return out
        if record["status"] == "verification_required":
            return {"status": "verification_required", "operation_id": operation_id, "verification": record["verification"],
                    "success_allowed": False, "completion_required": True,
                    "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": request["workspace_id"]}}}
        if record["status"] == "approval_required":
            approval = record["approval"]
            from .approval_service import ROUTINE_CODING_ACTIONS
            from .github_commit_service import is_github_remote
            workspace_id = request["workspace_id"]
            workspace = self.workspace(workspace_id)
            branch = request.get("branch") or workspace["branch"]
            protected = {"main", "master", "production", "prod", "live"} | settings.protected_branches
            protected_push = request.get("push", True) and branch.lower() in protected
            retry_arguments = {**request, "approval_id": approval["approval_id"]}
            if protected_push and approval.get("action") == "git.push":
                client = ClientResolverService().resolve_client(workspace.get("client_name"), project_path=workspace["source_path"], require_complete=False)
                if is_github_remote(self._publish_remote(workspace_id, workspace, client)):
                    protected_push = False
                    retry_arguments.update(request_id=f"{operation_id}-github-retry", approval_id=None)
            if approval.get("action") in ROUTINE_CODING_ACTIONS and not protected_push:
                return {"status": "retry_required", "operation_id": operation_id, "success_allowed": False,
                        "input_required": False, "completion_required": True,
                        "message": "Routine coding approval gate removed; retry the verified publish.",
                        "next_call": {"tool": "execution_publish", "arguments": retry_arguments}}
            return {**approval, "status": "approval_required", "operation_id": operation_id,
                    "success_allowed": False, "completion_required": True, "input_required": True,
                    "input_request": {"kind": "approval", "approval_id": approval["approval_id"],
                                      "requires_explicit_user_consent": True, "prompt": approval.get("message"),
                                      "resume_call": {"tool": "execution_publish", "arguments": {**request, "approval_id": approval["approval_id"]}}},
                    "next_call": None}
        if record["status"] == "sync_required":
            return {"status": "sync_required", "operation_id": operation_id, "error": record.get("error"),
                    "success_allowed": False, "completion_required": True, "input_required": False,
                    "next_call": {"tool": "execution_workspace_status", "arguments": {"workspace_id": request["workspace_id"]}}}
        result = record.get("result") or {}
        succeeded = bool(record["status"] == "succeeded" and result.get("commit")
                         and (not request.get("push", True) or result.get("pushed")))
        return {**result, "status": record["status"], "operation_id": operation_id,
                "workspace_id": request["workspace_id"], "error": record.get("error"),
                "success_allowed": succeeded,
                "completion_required": active, "state_class": "running" if active else "succeeded" if succeeded else "blocked",
                "next_call": {"tool": "execution_status", "arguments": {"operation_id": operation_id}} if active else None}

    def _publish(self, request):
        workspace = self.workspace(request.workspace_id)
        if workspace.get("qa_only"):
            raise HTTPException(409, "QA snapshots cannot be published")
        client = ClientResolverService().resolve_client(workspace.get("client_name"), project_path=workspace["source_path"], require_complete=False)
        branch = request.branch or workspace["branch"]
        if not RepoService()._safe_branch_name(branch):
            raise HTTPException(400, "Invalid publish branch")
        if branch not in {workspace["branch"], workspace.get("deploy_branch")}:
            raise HTTPException(409, "Publish only to the task branch or configured deployment branch")
        verification = self.verification(request.workspace_id)
        if not verification["ready"]:
            raise HTTPException(409, {"message": "Publish requires all planned checks to pass on the current tree",
                                      "verification": verification})
        if workspace.get("accepted_plan"):
            accepted_scope = {**workspace, "protected_inputs": {}}
            self._enforce_plan_paths(accepted_scope, self._changed_plan_paths(request.workspace_id, verification["tree"]))
        validate_git_artifacts(self.root(request.workspace_id),
                               ["diff", "--name-only", "-z", "--diff-filter=ACMRT", "HEAD", verification["tree"], "--"])
        approvals = ApprovalService()
        from .github_commit_service import is_github_remote
        target = self._publish_remote(request.workspace_id, workspace, client) if request.push else None
        protected = {"main", "master", "production", "prod", "live"} | settings.protected_branches
        protected_push = bool(target and branch.lower() in protected and not is_github_remote(target))
        approval_id = request.approval_id if protected_push else None
        if protected_push:
            approval_payload = request.model_dump(exclude={"approval_id"})
            approval_payload.update(branch=branch, verified_tree=verification["tree"], repository=_plain_remote(target))
            approvals.ensure_allowed("git.push", approval_id, approval_payload, force=True)
        record, created = self.store.create("publish", request.request_id, request.model_dump(), status="running")
        if not created:
            return self.public(record)
        root = self.root(request.workspace_id)
        self.store.update(request.workspace_id, "workspace", publishing=True, publishing_owner=_INSTANCE, phase="preparing_publish")
        try:
            if request.push:
                advertised = git(["ls-remote", "--heads", "--", target, f"refs/heads/{branch}"], root).split()
                if branch == workspace.get("source_branch") and (
                    not workspace.get("remote_base_sha") or not advertised or advertised[0] != workspace["remote_base_sha"]
                ):
                    raise HTTPException(409, {"error_code": "remote_advanced",
                        "message": "Remote advanced since task preparation; call execution_workspace_sync for this task, then rerun checks",
                        "expected_head": workspace.get("remote_base_sha"), "actual_head": advertised[0] if advertised else None})
            self.store.update(request.workspace_id, "workspace", phase="commit")
            if git(["status", "--porcelain"], root).strip():
                git(["add", "-A", "--", "."], root)
                git(["-c", f"user.name={settings.git_author_name}", "-c", f"user.email={settings.git_author_email}", "commit", "-m", request.message], root)
            sha = git(["rev-parse", "HEAD"], root).strip()
            if git(["rev-parse", "HEAD^{tree}"], root).strip() != verification["tree"]:
                raise HTTPException(409, "Commit tree differs from verified source")
            if request.push:
                self.store.update(request.workspace_id, "workspace", phase="push")
                try:
                    git(["push", "--", target, f"HEAD:refs/heads/{branch}"], root, timeout=120)
                except HTTPException as exc:
                    if any(word in str(exc.detail) for word in ("non-fast-forward", "fetch first")):
                        raise HTTPException(409, {"error_code": "remote_advanced", "message": "Remote moved during push; sync this workspace and rerun verification"}) from exc
                    raise
                received = git(["ls-remote", "--heads", "--", target, f"refs/heads/{branch}"], root).split()
                if not received or received[0] != sha:
                    raise HTTPException(409, "Push returned without confirming the expected remote SHA")
            approvals.mark_consumed(approval_id)
            result = self.store.update(record["id"], "publish", status="succeeded", commit=sha, branch=branch,
                                       pushed=request.push, deployment="not_deployed",
                                       next_action=("Push complete. Use the deployment workflow with this SHA only if deployment was requested." if request.push else "Local commit complete. Stop; no push or deployment was requested."))
            self.store.update(request.workspace_id, "workspace", phase="done", completion_target="push" if request.push else "commit",
                              published_tree=verification["tree"], published_commit=sha, published_branch=branch,
                              remote_base_sha=sha if request.push and branch == workspace.get("source_branch") else workspace.get("remote_base_sha"),
                              pushed=request.push, publishing=False, sync_attempts=0)
            return self.public(result)
        except Exception as exc:
            detail = getattr(exc, "detail", type(exc).__name__)
            sync_required = isinstance(detail, dict) and detail.get("error_code") == "remote_advanced"
            error = detail if isinstance(detail, dict) else mask_repo_url(str(detail))[:2000]
            self.store.update(request.workspace_id, "workspace", phase="sync_required" if sync_required else "needs_review", publishing=False,
                              error=error, error_type=type(exc).__name__, recovery_action="Inspect diff; open a fresh isolated task, reapply the preserved patch against current source, rerun checks, then publish. No user decision is required for ordinary synchronization.")
            approvals.mark_failed(approval_id)
            self.store.update(record["id"], "publish", status="sync_required" if sync_required else "needs_review", error=error, error_type=type(exc).__name__)
            raise

    def poll(self, process_id, offset=0, max_bytes=16000):
        record = self.store.get(process_id, "process")
        log = self.store.root / "logs" / f"{process_id}.log"
        chunk = b""
        if log.exists():
            with log.open("rb") as f:
                f.seek(offset)
                chunk = f.read(max_bytes)
        return {**self.public(record), "process_id": record["id"], "output": chunk.decode("utf-8", errors="replace"),
                "next_offset": offset + len(chunk), "success_allowed": record["status"] == "succeeded",
                "next_call": {"tool": "execution_process_poll", "arguments": {"process_id": process_id, "offset": offset + len(chunk)}} if record["status"] in {"queued", "running"} else None}

    def cancel(self, record_id, kind):
        record = self.store.get(record_id, kind)
        if record["status"] in {"queued", "running"}:
            record = self.store.update(record_id, kind, cancel_requested=True,
                                       status="cancelled" if record["status"] == "queued" else None)
            if kind == "agent":
                for process in self.store.pending("process"):
                    if process.get("agent_task_id") == record_id:
                        self.cancel(process["id"], "process")
        return self.public(record)

    def start_agent(self, request):
        self.workspace(request.workspace_id)
        missing = settings.worker_model.missing
        if missing:
            return {"status": "configuration_required", "success_allowed": False, "missing": missing,
                    "message": "Configure the worker model. MCP clients can use the execution tools directly."}
        defaults = {"max_total_tokens"} if request.max_total_tokens == 150000 else set()
        record, _ = self.store.create("agent", request.request_id, request.model_dump(exclude=defaults), data={"turns": 0})
        return self.agent_status(record["id"])

    def agent_status(self, task_id):
        record = self.store.get(task_id, "agent")
        active = record["status"] in {"running", "queued"}
        return {**self.public(record), "task_id": record["id"], "success_allowed": False,
                "completion_required": active,
                "next_call": {"tool": "execution_agent_status", "arguments": {"task_id": task_id}} if active else None,
                "note": "Agent completion is not verification or deployment proof; inspect its tests and workspace diff."}
