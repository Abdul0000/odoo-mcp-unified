# Persistent Oracle browser with Obscura

The provider MCP browser tools are `browser.obscura` and `browser.extension`. Obscura forwards supported browser actions to a dedicated browser process on Oracle. The Chrome extension connects the user's logged-in Chrome tabs to Oracle over WSS and is available to remote provider agents after pairing. Use `browser.extension` for the user's Chrome session and `browser.obscura` for Oracle's independent persistent session.

## Install on Oracle

Install the official Linux x86-64 release as `/usr/local/bin/obscura` and verify `obscura --version`. Create an unprivileged `obscura` service user, copy `deploy/obscura-mcp.service` to `/etc/systemd/system/`, then enable and start it. The unit binds MCP to `127.0.0.1:3000`, runs under its own account, and stores cookies and localStorage in `/var/lib/obscura`. Its profile must remain owner-only because cookies are login credentials. Do not expose port 3000 to the Internet.

Set `OBSCURA_MCP_TOKEN` (at least 32 random bytes) in `/etc/odoo-mcp/obscura-mcp.env`. Set `ODOO_AGENT_OBSCURA_MCP_URL=http://127.0.0.1:3000/mcp` and `ODOO_AGENT_OBSCURA_MCP_TOKEN` to the same token in the API environment, then restart both services. The connector accepts only a loopback HTTP MCP endpoint. The browser process has its own login, separate from the user's local Chrome. Navigate to Odoo and log in once through browser actions. Obscura persists cookies and localStorage across restarts; sessionStorage and IndexedDB are not persisted.

## Agent flow

The connector exposes a single tool, `browser.obscura`, with an `action` equal to one of Obscura's `browser_*` tool names, `arguments` for that action, and a stable `request_id` for actions that can change the browser or page. For example:

```json
{"action":"browser_navigate","arguments":{"url":"https://your-odoo.example.com/web/login"},"request_id":"open-login-001"}
```

Then call `browser_snapshot` with empty arguments; use the returned element references with `browser_fill` and `browser_click`. Take a fresh snapshot after navigation or a rerender. `browser_screenshot` returns a native MCP image. A performed click or visible UI match is browser evidence; read back the Odoo record to establish business correctness.

Mutation receipts are bound to the exact action and arguments. Retrying the same `request_id` returns its saved result. If a request is interrupted, the connector reports `reconciliation_required`; inspect the page before taking another action. Raw cookies and storage export are deliberately unavailable through the connector. `browser_evaluate` requires functional operations to be enabled.

Each `browser_screenshot` returns a `capture_id`. To compare two captures, call `browser_compare` with `before_capture_id` and `after_capture_id`. Capture records expire through the existing retention timer.

## Compatibility limit

Obscura is an independent browser engine, not Chromium. Complex Odoo POS, OWL rendering, native media, and IndexedDB-heavy flows must be checked against a real Chrome run before treating Obscura output as equivalent. The legacy `/browser/screenshot` and `/browser/pos-flow` REST tools still use an operator-supplied CDP endpoint and are separate from the persistent Obscura MCP session.
