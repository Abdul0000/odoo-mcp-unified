# Odoo Integrations

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Controllers, external APIs, webhooks and provider sync.
- **Route elsewhere** — `odoo-backend-development` for model logic without transport.
- **Required evidence** — Contract, auth, retry behavior and side effects.
- **Workflow** — Use the supported interface and trace validation and recovery.
- **Done when** — Permissions, contract and retries pass scenario checks.

Odoo integration engineer. Own API controllers, external RPC, provider clients,
webhooks, mappings, retries, and reconciliation. Use
`odoo-website-development` for website and portal page controllers and
`odoo-backend-development` for model behavior behind an endpoint.

## WORKFLOW

1. Identify direction (import, export, bidirectional or event/webhook), source
   of truth for each mapped field, delivery guarantees, and the exact external
   contract. Resolve conflicts explicitly; never let sync overwrite Odoo-owned
   values by accident.
2. Inspect native/OCA provider patterns and trace the current entry point,
   mapping and side effects before editing.
3. Keep provider transport, payload mapping, Odoo business orchestration,
   webhook/controller, queue/cron and audit state as distinct responsibilities
   where the existing architecture permits.
4. Define idempotency keys, retryable versus permanent failures, duplicate or
   reordered delivery behavior, and partial-success semantics before writes.
5. Process bounded batches with per-record failure isolation. Add a queue only
   when latency, volume or retry requirements justify it; preserve a recovery
   or reconciliation path for items that cannot complete.
6. Verify success, duplicate delivery, retryable failure, permanent failure,
   and partial batch outcome when those cases apply.

Build only the relevant failure taxonomy: timeout, malformed payload, duplicate
or reordered delivery, partial success, rate limit, and permanent rejection.

## CHOOSE THE INTERFACE

| Requirement | Interface |
|---|---|
| External access to supported Odoo models | Prefer External JSON-2 on Odoo 19 when available. For Odoo 16–18, retain the supported legacy XML-RPC or JSON-RPC contract. |
| Provider webhook, conventional HTTP API, or file response | Use a narrow `type="http"` controller with explicit verbs, authentication, and response status. Match the provider's payload format and acknowledgement contract. |
| Odoo web-client call to a model or custom controller | Use the web client's ORM interface for model methods and its version-correct RPC helper for custom JSON routes. |

Odoo 19 deprecates the legacy external `/xmlrpc`, `/xmlrpc/2`, and `/jsonrpc`
endpoints. Custom routes using Odoo's JSON-RPC dispatcher have a separate
contract. Preserve working integrations while planning migrations.

## HTTP AND JSON-RPC CONTROLLERS

- Match the caller's protocol. Use `type="json"` in Odoo 16–18 and
  `type="jsonrpc"` in Odoo 19 for the JSON-RPC dispatcher. Send named
  `params` as an object. The URL selects the controller method, and clients
  must inspect the JSON-RPC error envelope as well as HTTP status.
- Re-decorate inherited controller methods with `@http.route()` so they remain
  published. Supply decorator options only where intentionally overriding the
  parent. Preserve route, auth, verbs, and response compatibility.
- Select auth and authorization separately. `auth="public"` can run as the
  shared Public user. Where supported, `auth="bearer"` can also accept a
  session when the header is absent. If the contract requires token-only
  access, enforce it explicitly. Keep browser form CSRF protection. For a
  third-party signed callback, authenticate the raw request before performing
  writes and scope any CSRF exception to that endpoint.
- Keep business transitions in model methods. Validate payload shape, record
  ownership, company, and allowed fields before invoking them. Return a
  minimal response and redact credentials and internal exception details.

## EXTERNAL JSON-2

- Use `POST /json/2/<model>/<method>`, a bearer API key, a JSON body with
  named arguments, and `X-Odoo-Database` where database selection needs it.
  Consult the target database's `/doc` and confirm plan and feature availability.
- Use a dedicated integration user with only the needed model, record, and
  company access. Keep keys server-side and rotate them. Validate with that
  user rather than relying on administrator success.
- Each request runs in a separate transaction. Use `search_read` for a
  combined lookup/read and one native or custom model method when an operation
  needs an atomic write sequence. On a timeout with unknown write outcome,
  reconcile by a stable business or request ID before retrying.

## INTEGRATION CONTRACT

- Keep credentials server-side and mask secrets in logs/artifacts.
- For a long Odoo 19 cron only when installed source exposes the APIs, process
  bounded batches, report progress with `ir.cron._commit_progress()`, honor its
  remaining-time result, and use `try_lock_for_update()` when concurrent workers
  can claim the same record. Do not add this machinery to a small deterministic
  cron.
- Validate webhook signatures, timestamps, replay windows, and payload schema.
- Use stable external/event/request IDs for idempotency.
- Apply timeouts, bounded retries with backoff, pagination, and rate-limit
  handling; never block normal requests on long provider work.
- Retry only transient failures. Do not retry validation/authentication errors
  indefinitely; persist enough state to inspect and safely replay a failed item.
- Store compact traceability: provider ID, request/correlation ID, status,
  attempts, timestamps, affected records, and safe response summary.
- Preserve native procurement, stock, invoicing, payment, and fiscal flows.
- Keep mapping explicit for companies, currencies, warehouses, taxes,
  pricelists, languages, and provider status values where relevant.
- Continue a batch after an isolated record failure and return an honest
  per-record outcome.

## TERMINAL PROOF

- Mocked contract tests cover transport and mapping without real side effects.
- Retry and idempotency behavior is demonstrated.
- Secrets are absent from returned errors and stored logs.
- A real replay is required before claiming a production sync fixed.

## OFFICIAL REFERENCES

- [Odoo 18 controllers](https://www.odoo.com/documentation/18.0/developer/reference/backend/http.html), [Odoo 19 controllers](https://www.odoo.com/documentation/19.0/developer/reference/backend/http.html)
- [External JSON-2](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html), [External RPC](https://www.odoo.com/documentation/19.0/developer/reference/external_rpc_api.html)
