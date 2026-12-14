# Odoo Architecture Standardization

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Architecture reviews and shared design rules.
- **Route elsewhere** — `odoo-task-planning` for one complex change.
- **Required evidence** — Pinned source and environment, baseline, scope and scale.
- **Workflow** — Review read-only, draft for approval, then apply and verify.
- **Done when** — The draft and decisions are ready, or approved rules have evidence.

Preserve business behavior, data and integrations. Use the Odoo MCP client gate and pin client, ref, version and environment. Establish users, volume, peak load and uptime needs. Ask about material gaps. Prefer the named reference, then proven in-repo or same-series Odoo/OCA examples. Check fit against installed behavior.

## 1. Understand (read-only)

Read `STANDARD.md`, manifests, owning code, configuration and models. Map workflows, components, data flows, dependencies and integrations. Batch source reads and use targeted live lookups for effective views, permissions, companies or Studio overrides. Capture baseline behavior for legacy records and contracts.

## 2. Discover

Inventory recurring and likely business, technical and UX patterns. Give each pattern a stable ID. Cite variants, owners, covered modules and evidence gaps. Distinguish intended variations. Rank weaknesses by impact, likelihood and scope.

## 3. Standardize and stop for approval

Draft `STANDARD.md` with one rule per pattern, its scope, reference example and verification criterion. Record major decisions, options, evidence and trade-offs. Cover applicable areas.

- **Structure.** Give each addon a clear responsibility and owner. Keep dependencies one-way and acyclic. Extend through supported Odoo hooks and configuration. Keep core code intact. Add a shared layer, service or tool only for a demonstrated need.
- **Data and concurrency.** Name the source of truth. Use database constraints for invariants and server logic for contextual rules. Preserve Odoo-managed transactions. Define locking and conflict handling. Plan migration, reconciliation and retention for existing data.
- **Contracts and reliability.** Version APIs and events as needed. Validate inputs. Define timeouts, bounded retries with backoff, idempotency and recovery from partial or duplicate effects.
- **Performance.** Set workload targets. Use measured indexing, pagination, batching and background work. Define cache invalidation.
- **Security and operations.** Apply least privilege, ACLs and record rules, company/tenant isolation, external secret storage and sensitive-action audits. Define structured logs, request IDs, metrics and actionable alerts. Separate environments and verify deployment, rollback and backup restoration.
- **Business and UX.** Standardize naming, states, validation, approvals, permissions, settings, screens and messages. Document intended business differences.

Present the draft and decision record. Wait for explicit approval of the draft and implementation scope before applying them.

## 4. Apply

Save the approved standard and decisions in the client repo. Link them from `AGENTS.md` where in scope. Use the configured MCP lane and apply one pattern at a time in small, reviewable batches. Record impact, migration and rollback steps. Get approval for behavior changes and documented exceptions. Obtain separate authorization before deploying or changing live data.

## 5. Verify

Reuse existing CI and Odoo tests. Check affected addons and dependent workflows against the baseline end to end in an authorized Odoo runtime. Cover applicable failure, retry, duplicate, concurrency, permission, company isolation and load cases. Reuse shared evidence across pattern × module rows when it covers each case. Cite ref and environment. Report `PASS` (meets rule), `FAIL` (contradicts rule), `EXCEPTION` (approved deviation) or `NOT TESTED` (missing execution evidence). Report migration and rollback checks completed.
