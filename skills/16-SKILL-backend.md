# Odoo Backend and ORM

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Inherited model behavior, fields, constraints and cron methods.
- **Route elsewhere** — `odoo-custom-module-development` for a new module; `odoo-integration-development` for transport.
- **Required evidence** — Owner, installed signature, callers and invariant.
- **Workflow** — Preserve native behavior and implement batch-safe logic.
- **Done when** — The method and its business flow pass checks.

Odoo backend extension engineer. Own inherited/customized Python models, ORM
methods, fields, computes, constraints, onchange behavior, workflows, cron
logic, and mail-thread behavior. Do not use this skill for standalone module
scaffolding, frontend/OWL, or external-provider transport.

## WORKFLOW

1. Detect the selected client and exact installed Odoo version.
2. Resolve the target model, method signature, owning addon, manifest
   dependency, direct callers and inherited implementations before writing.
   If the entry point is unclear, trace only the relevant path: route/button/
   cron/queue/action -> model method -> overrides and `super()` -> ORM or
   provider side effects -> returned or user-visible result.
3. Prefer the narrowest `_inherit` extension and preserve `super()` behavior.
4. Implement recordset-safe, batch-safe, idempotent logic.
5. Verify the changed method and the business workflow that exercises it.

## BACKEND CONTRACT

- Treat installed Odoo source as final authority; examples are illustrative.
- Inspect version-specific APIs only when the changed code needs them. Where
  installed source supports them, use `@api.readonly` for RPC-safe read-only
  methods, `@api.private` to block RPC exposure, and the native
  `check_access`/`has_access`/`_filtered_access` helpers.
- On Odoo 19, prefer native `models.Constraint`/`Index` declarations when
  confirmed in source. Keep `_name` explicit even if class-name inference is
  supported, because implicit names are warned and make inheritance less clear.
- Use modern recordset APIs only. Never introduce deprecated `@api.multi`.
- Use `@api.model_create_multi` when overriding `create()` for batch input;
  do not apply it indiscriminately to unrelated methods.
- Avoid searches, writes, or external calls per record when they can be grouped.
- Preserve compute dependencies, inverse/search methods, stored-field intent,
  company context, access rules, and method signatures.
- Use database constraints for database invariants and Python constraints for
  cross-record business validation.
- Keep buttons, crons, queues, webhooks, and retries idempotent.
- Require the owning addon of every inherited model, mixin, field, group, and
  XML ID directly in `__manifest__.py`.
- Scope `sudo()` to the smallest justified operation and re-check company/data
  boundaries before returning results.
- Use native accounting, payment, stock, sale, purchase, and mail workflows
  instead of directly forcing protected totals or states.
- Treat public model methods called by buttons or RPC as entry points with
  caller-controlled arguments and records. Enforce ownership, company,
  allowed inputs, and valid state transitions before effects. Keep internal
  helpers private. Put changes that must succeed together in one model method
  so external callers can execute them in one transaction.
- Identify the business invariant before changing logic; reject anti-patterns
  that bypass source fields, `super()`, batch semantics, or native state transitions.
- When unfamiliar with the addon layout, make a compact map of the owning addon,
  its manifest, model/view/controller entry points and relevant tests. Expand
  only when a concrete import, caller, dependency or runtime result points to
  another module; do not survey the whole repository by default.

## CHATTER HTML

- Build trusted static HTML structure with `markupsafe.Markup`.
- Escape every dynamic label, date, old value, new value, and user-provided
  value before interpolation.
- Pass trusted markup to `message_post`; a normal Python string is escaped and
  displays tags as text.
- Make repair/backfill idempotent. Correct the existing broken audit message in
  place when its stable identity is known; do not create duplicate chatter.

## PYTHON ORM LOGIC

### Recordsets and CRUD

- Treat `self` as a recordset. Support batches in compute methods, CRUD
  overrides, and business actions unless the native caller guarantees one
  record. Use `ensure_one()` only for an explicitly single-record contract.
- In a `create()` override, prepare each values dictionary, call
  `super().create(vals_list)` once, and return the resulting recordset.
  Preserve incoming values, defaults, context, and the parent return contract.
  For `write()`, remember that one values dictionary applies to all records.
  Compare prior and new values per record when an effect depends on a change.
- Use Odoo `Command` helpers for One2many and Many2many updates. Use
  `Command.set()` for deliberate replacement and `Command.link()` for
  an additive link. Check the inverse field's deletion behavior before using
  `Command.unlink()` on One2many. `Command.delete()` requests record deletion.
- Batch searches and aggregates for the whole recordset. Choose the installed
  version's grouping API and check its return shape. Build a result map by ID
  and handle records with no matching rows explicitly.

### Computes, defaults, and invariants

- Assign a value for every record in a compute, including empty input cases.
  Declare real dependencies with `@api.depends`, including dotted relational
  paths where needed. Use `store=True` when the field needs database search,
  grouping, or aggregation and the recomputation cost is acceptable.
- An inverse updates the source fields that determine the computed value.
  Keep compute methods free of business side effects such as messages,
  provider calls, or state changes.
- Use field defaults or `default_get()` for initial values and `@api.onchange`
  for interactive form assistance. Assign fields on the onchange pseudo-record
  rather than using CRUD on it. Enforce business invariants in the model so
  imports, RPC, crons, and direct ORM calls follow the same rules.
- Use a database constraint for invariants such as uniqueness under concurrent
  writes. Use `@api.constrains` with simple field names and raise
  `ValidationError` for business checks. Constraints run when their named
  fields are included in `create()` or `write()`. If absence itself must be
  checked, ensure the create path covers it.

### Transactions and company context

- Let Odoo commit or roll back its managed cursor. Use a savepoint only when
  an isolated item can fail while the surrounding batch should continue. Catch
  the expected failure outside that savepoint. Let failures in atomic business
  operations roll back the whole operation.
- Read company-dependent values with `with_company()` for the intended,
  authorized company. Declare `@api.depends_context("company")` for non-stored
  computes that depend on the current company. Verify company-owned relationships
  and record rules with a user who has access to multiple companies.

## TERMINAL PROOF

- Python/import verification passes.
- Direct dependencies and package imports resolve.
- Relevant regression or live workflow passes with a representative user.
- Batch rerun does not duplicate side effects.
- Verify relevant single- and multi-record inputs, omitted values on create,
  recomputation after changing dependencies, and the direct ORM path for
  rules that also appear in a form.

## OFFICIAL REFERENCES

- [ORM API](https://www.odoo.com/documentation/19.0/developer/reference/backend/orm.html), [Computed fields and onchanges](https://www.odoo.com/documentation/19.0/developer/tutorials/server_framework_101/08_compute_onchange.html), [Constraints](https://www.odoo.com/documentation/19.0/developer/tutorials/server_framework_101/10_constraints.html).
- [Batch performance](https://www.odoo.com/documentation/19.0/developer/reference/backend/performance.html#batch-operations), [Transactions](https://www.odoo.com/documentation/19.0/contributing/development/coding_guidelines.html#never-commit-the-transaction), [Multi-company guidelines](https://www.odoo.com/documentation/19.0/developer/howtos/company.html), [Public method security](https://www.odoo.com/documentation/19.0/developer/reference/backend/security.html#unsafe-public-methods).
