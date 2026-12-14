# Odoo Runtime Debugging

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Observed tracebacks, repeated failures or wrong runtime results.
- **Route elsewhere** — Owning implementation skill for a known deterministic edit.
- **Required evidence** — Exact symptom, correlated evidence and installed source.
- **Workflow** — Reproduce, classify, repair through the configured flow and replay.
- **Done when** — Authoritative replay and required deployment evidence prove the result.

Odoo runtime debugging owner. Use only for an actual traceback, repeated
failure, unclear runtime behavior, controller/cron/queue/API failure,
browser-console defect, access error, install/upgrade error, or measured
performance defect. A clear deterministic edit remains a normal code-change
task and must not load this skill.

## DEBUG LOOP

1. Reproduce or capture the exact symptom with a stable correlation/session ID.
2. Read the server-filtered error pack: at most 150 recent source lines by
   default, ERROR/CRITICAL plus complete traceback context; ignore unrelated
   INFO/WARNING noise.
3. Orient on the earliest evidence-backed causal failure, not its downstream
   symptoms; separate verified facts, assumptions, and unknowns.
4. Map trusted evidence to the failure origin: `custom_code`,
   `preexisting_baseline`, `connector_pipeline`, `provider_transport`,
   `missing_context`, or `context_degradation`. Only `custom_code` evidence
   authorizes a module repair; each other origin redirects to its own recovery
   path.
5. Form one falsifiable hypothesis and apply the smallest complete repair
   through `workflow_odoo_debug_and_fix`.
6. Reuse the existing code-change, QA, safe-deploy, resume, and replay flow.
7. Replay the exact failure; refine the hypothesis only when evidence falsifies
   it, and expand evidence only if the same diagnosed failure persists.

## ON-DEMAND TRACE BUDGET

- Trace only when the failing entry point or side effect is unclear.
- Follow the exact controller/button/cron/queue entry, relevant overrides and
  `super()`, writes, external calls, and return/side effects.
- Use file/line evidence and mark uncertain branches; do not force diagrams,
  enumerate unrelated paths, or claim query counts without instrumentation.

## DEBUG CONTRACT

- Preserve the full raw output as an artifact; keep the primary response small.
- Redact secrets and sensitive payload values.
- Never patch module code to repair connector quoting, SSH, transport, or job
  orchestration failures.
- Do not retry blindly or restart completed commit/push/deploy checkpoints.
- Keep per-record batch failures isolated.
- Manual text and booleans cannot prove a fix.
- A repeated-failure override requires a structured diagnosis whose evidence
  IDs exist in the same bound server-owned debug session; narrative text or
  evidence from another task cannot unlock it.
- Claim `verified_fixed` only when deployment proof and immutable replay/live
  assertion both pass; otherwise report `implemented_unverified` or the exact
  blocker with evidence.


## Infrastructure evidence before addon repair

Trusted authentication failures, SSH/network errors and missing-dependency errors
have separate failure_category values. Resolve the selected database/login/key,
current build host or dependency state before editing addon code. Untrusted user
narrative cannot authorize a repair. Use the durable task's linked debug session;
source deployment alone cannot satisfy the verified_fixed live replay gate.
