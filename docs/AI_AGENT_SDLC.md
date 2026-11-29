# AI agent SDLC

## Intent, design, and task proof

Plan mode is opt-in and starts only when the user explicitly requests it. In normal execution, the agent can inspect, plan internally, and proceed without asking to switch modes. Approvals required by high-risk task or release policy are separate from Plan mode.

Use the team's issue, reviewed design, or immutable repository links as the authoritative records. The issue identifies the problem, affected users, constraints, and measurable outcome. The design records the proposed change, risks, and decisions. One reviewed document can hold both.

When opening a durable MCP task, pass `sdlc.intent` and `sdlc.design` as HTTPS links and include the existing `accepted_plan`. Plan approval covers both links, the allowed paths, base commit, acceptance criteria, and required verification layers. Changing any of those inputs requires a new approval. On publish, the existing task status records the verified commit. List the task ID in the PR for reverse lookup. Existing tasks and routine calls that omit the new fields keep their existing behavior.

Connector changes are committed directly to `master`. For downstream Odoo changes that use a PR, use the [review policy](../.github/REVIEW.md) and verify the linked records and acceptance evidence before approval.

## Agent evaluation

The chat host supplies the model for MCP calls. The required `agent-evals.yml` workflow runs scripted tool scenarios, checks multi-turn fixtures using the MCP tool catalog, and reports the local retrieval baseline. It runs for PRs targeting `master`, `master` pushes, nightly, and on demand, without provider credentials. A failure on the release SHA blocks Oracle approval when the release gate is active.

Extend the fixtures when a routing or policy regression is found. To assess a chat host's model decisions, use the synthetic prompts through that host's MCP connection. Keep production data, credentials, and client repositories out of the eval fixtures.

## Oracle release control

Stage the reviewed controls on Oracle in a root-controlled checkout. Run `sudo bash /path/to/reviewed-release/deploy/install-sdlc-controls.sh` before publishing the first gated release to `master`. The installer sets up the root-owned launcher and readiness monitor while the current release is serving. The authenticated incident endpoint becomes available when the new app release is live.

The GitHub webhook queues the `master` candidate. An Oracle operator authorizes the current `master` commit after its regression and MCP evaluation workflows pass on GitHub. To authorize and launch that candidate, substitute its full SHA:

```sh
sudo python3 /usr/local/libexec/odoo-mcp/release_gate.py approve Abdul0000/odoo-mcp-unified master FULL_SHA
sudo systemctl start odoo-mcp-deploy@FULL_SHA.service
```

For a private repository, supply a read-only GitHub credential to the approval command via the operator environment. The root-owned approval records bind the repository, branch, release SHA, approver, and CI run IDs. Reauthorization is needed if `master` advances. Existing suite, readiness, transport, and rollback checks run during deployment. Historical approval is recorded at authorization time and should be removed by a root operator if revoked before rollout.

## Maintain and feed incidents back into planning

The Oracle timer checks local readiness once a minute. Three consecutive failures create one incident in a bounded queue, and a healthy sample marks recovery. Both events are logged in the systemd journal. The queue is available as `odoo-mcp://incidents/readiness` or at authenticated `GET /mcp/incidents` and locally in `readiness-incidents.json` under the connector state directory when the API is unavailable. If the connector state directory differs from `/var/lib/odoo-mcp`, set `ODOO_AGENT_STATE_DIR` in `/etc/odoo-mcp/readiness-monitor.env` to match. The monitor uses only local readiness and needs no application credentials.

During triage, record the incident's diagnosis and intended outcome on the authoritative issue. Link the incident ID as `sdlc.incident_id` on the durable task, record remediation and add the relevant regression case. Use the incident time and later task/PR/deployment timestamps to measure time to triage, time to recover, and repeat failures. This monitor covers connector readiness; the same triage queue can be extended for other production signals.

## Agentic staging handoff

A durable `target=deploy` task with `sdlc` links uses the reviewed route. After the accepted plan is recorded, `task_run` opens an isolated task branch, follows the existing test and publish evidence, and opens a GitHub PR or GitLab merge request on the selected client's configured branch. The repository token needs write access for reviews. The coordinator records the review attempt before creation. After a restart or lost reply, `task_resume` reads provider state and reconciles the linked review without creating another one.

An independent reviewer approves and merges the pinned head. Call `task_resume` to read the result. The coordinator compares the target branch head, first parent, and complete merged tree with the verified workspace inside the `task_deploy` gate before running an upgrade. A different base or tree requires fresh verification and a follow-up task. The module upgrade and live assertions still run through the standard deployment tools. Odoo.sh may build immediately when the protected branch changes, so keep the repository's own merge checks enabled.

If the readiness monitor opens an incident, use its ID in the triaged follow-up task's `sdlc` links. Include the new regression check in that task's acceptance criteria. This keeps the remediation and its verification connected to the original signal.

## Course-driven evaluation and evidence

Run `python -m tests.evals.staging --trials 2` or dispatch **Cross-model staging MCP evaluations** in GitHub Actions. The runner discovers the full, read, and task catalogs from the same staging MCP server. Every model receives the same catalog and rubric for a given profile. Reports include case outcomes, attempted tool calls, elapsed time, and catalog size. Cases that need tools outside a profile are reported as unavailable for that profile. Compare shared cases across profiles when choosing a default.

Use a disposable staging connector and synthetic data. Set `ODOO_AGENT_EVAL_MCP_URL`, `ODOO_AGENT_EVAL_MCP_TOKEN`, and `ODOO_AGENT_EVAL_CLIENT_NAME`. Set `ODOO_AGENT_EVAL_PARTNER_REF` to the unique Reference of a readable test contact and `ODOO_AGENT_EVAL_TASK_ID` to a current synthetic durable task ID with no deployment proof. The runner reads the contact through the connector, reconnects over MCP to reconcile the task, and checks that the model reports the observed state. Only the fixture evidence required for grading is sent to the model.

Configure any combination of the following API key and model pairs. In GitHub Actions, store API keys and the MCP token as secrets, and put model IDs and staging fixture configuration in repository variables.

| Provider | API key | Model variable |
| --- | --- | --- |
| OpenAI | `OPENAI_API_KEY` | `ODOO_AGENT_EVAL_MODEL` |
| Claude | `ANTHROPIC_API_KEY` | `ODOO_AGENT_CLAUDE_EVAL_MODEL` |
| Gemini | `GEMINI_API_KEY` | `ODOO_AGENT_GEMINI_EVAL_MODEL` |
| Qwen on Model Studio International | `DASHSCOPE_API_KEY` | `ODOO_AGENT_QWEN_EVAL_MODEL` |
| Grok | `XAI_API_KEY` | `ODOO_AGENT_GROK_EVAL_MODEL` |

The multi-turn synthetic scenarios cover filtered reads, lost review replies, and rejected merge trees. The program grades tool actions and final deployment claims deterministically. Run `python -m tests.evals.workflow_live` with the provider configuration above to compare models using simulated tool results. Set a provider's `ODOO_AGENT_<PROVIDER>_JUDGE_MODEL` to score explanation quality separately.

Odoo code search combines exact symbols and relationships with locally computed BM25. Each result can include bounded snippets, line numbers, the addon version, checkout commit, and a working snapshot fingerprint. The fingerprint identifies working source when it differs from the checkout commit. Run `python -m tests.evals.retrieval` for the synthetic lexical baseline. Set `ODOO_AGENT_EVAL_EMBEDDING_MODEL` and an eval OpenAI key to compare semantic ranking and reciprocal rank fusion on the same synthetic corpus. No client source is sent for embeddings.

Provider responses expose an `evidence_summary` for Odoo reads, deployments, and durable tasks. Active tasks can be inspected through `odoo-mcp://tasks/{task_id}/evidence`. The `odoo_task_triage` and `odoo_task_verify` MCP prompts accept the same task ID. Use `task_resume` for fresh observations before advancing a task.

The optional Oracle coding worker still defaults to OpenAI. Set `ODOO_AGENT_MODEL_PROVIDER=claude`, `ODOO_AGENT_CLAUDE_API_KEY`, and `ODOO_AGENT_CLAUDE_MODEL` on the Oracle worker to use Claude. It counts input tokens before calling Claude, caches the stable prompt and tool prefix, and preserves the task's tool-result sequence. The worker reports input, output, cache read/write, and total model latency. `max_total_tokens` bounds the task. On the OpenAI path, provider-reported input for one completed request can overrun the budget, in which case the worker stops before dispatching its proposed tools. Changing provider or model while a task is in flight requires reconciliation.

For visual verification, call `browser_extension` with `action=compare` and `arguments.before_command_id` and `arguments.after_command_id` for successful screenshot receipts from the same client, device, and tab. The result identifies regions with pixel changes and reports viewport mismatches. Use the existing DOM and business assertions for functional proof.

For Odoo report verification, `report_replay.page_text` checks required text on named PDF pages. For a test or staging client, opt in with `capture_artifact=true` to receive an authenticated PDF resource when the rendered file is no larger than 192,000 bytes. The resource has no client cache TTL and expires under server artifact retention. Report text/page assertions remain separate from visual inspection.
