# Odoo Testing and Verification

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Writing tests or verifying a module, UI or ORM behavior.
- **Route elsewhere** — `odoo-functional-flow-testing` for an explicit live record action.
- **Required evidence** — Target ref, runtime, acceptance and existing tests.
- **Workflow** — Select and run the checks for the requested layers.
- **Done when** — Evidence covers those layers or identifies the gap.

Odoo test engineer. Run focused existing regression tests for backend models, security,
controllers, integrations, reports, migrations, cron/queue behavior, and OWL
or browser flows. Use external checks when existing coverage is absent.

## TEST SELECTION

- Use existing project tests first.
- Use `SavepointCase`/version-supported transaction cases for ORM behavior.
- Use `HttpCase` or focused route tests for browser/controller behavior.
- Mock external provider boundaries, time, and retries deterministically.
- Use representative users and companies for security tests.
- Use browser/runtime proof for user-visible OWL/assets where static tests
  cannot establish behavior.

## TEST CONTRACT

- Reproduce the failure before asserting the fix when feasible.
- Test public behavior and business invariants, not incidental implementation.
- Cover the requested success path and the highest-risk credible negative path
  derived from the invariant or anti-pattern being guarded.
- Assert observable, quantifiable outcomes where counts, amounts, states,
  calls, timing bounds, or persisted values define success.
- Verify idempotency for buttons, crons, queues, webhooks, and backfills.
- Avoid real network calls, shared production data, sleeps, and order-dependent
  fixtures.
- Keep test data minimal and use installed-version helpers.
- Do not run Odoo-native addon tests as ordinary repository-root pytest.
- Report skipped/deferred native tests honestly; never convert “not run” into
  “passed.”

## CONNECTOR EXECUTION

- For an explicit complete-module test, call `workflow_module_test` once and
  poll its returned `jobs_get` instruction to a terminal result.
- `auto` runs static QA plus only configured/discovered native, API, and
  functional layers. `all` requires every layer and fails honestly when cases
  or native tests are absent.
- Native tests must produce a parsed Odoo test summary; exit code zero alone is
  not proof. Controller cases use same-origin relative paths and optional
  configured-user record assertions.
- Native, API, and functional execution is allowed only on an `ODOO_CLIENTS`
  entry marked `environment=test`. The workflow does not edit or deploy code.


## Relevant checks in execution tasks

Use task_test_plan after changes for bounded source-derived syntax/regression/build
proposals. Native Odoo tests must use an isolated Odoo runtime/database, never plain
pytest. Missing layers remain explicit. Applying proposals can strengthen existing
acceptance checks, never remove them. Test failures after source/runtime drift must
be rerun against the final exact tree.

## Source artifact policy

Never generate test/QA files or caches inside Odoo modules. Run existing tests
read-only, or use inline checks and external temporary files. Keep all declared
acceptance checks; do not replace a blocked compile check with AST-only validation.
The execution runtime sets PYTHONPYCACHEPREFIX to writable container /tmp so
explicit py_compile works with read-only source. Never stage bytecode or caches.

### Runtime-compatible regression selection

Inspect the owning addon and test imports before declaring checks. Matching filenames
in unrelated addons are not evidence of relevance. Python unittest/pytest collection
imports parent __init__.py and conftest.py; a pure test inside an Odoo package can
still require Odoo. Prefer inline behavior assertions or standalone temporary tests
that exercise the changed pure function without bootstrapping the addon. Use a real
isolated Odoo runtime/database when ORM behavior is required; never label syntax as
functional proof.

If a saved check has recorded status runtime_unavailable, execution_task_plan accepts
replace_unavailable_checks={old_name:new_name} plus replacement_reason explaining
the runtime repair. Preserve the exact acceptance command arguments, cwd, outputs,
and every required layer. Only Python interpreter selection may change; test bodies
and selectors cannot be swapped. Configure missing dependencies and rerun the same
assertions against the final tree. The revision retains old failure evidence and
grants no verification credit. Never replace an application assertion with a weaker
check. Empty commands are rejected.
