# Odoo Accounting Reports

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Financial engine, report filters, totals and exports.
- **Route elsewhere** — `odoo-qweb-reports-development` for general template layout.
- **Required evidence** — Installed engine, options, companies and ledger data.
- **Workflow** — Trace options through rows, totals and exports.
- **Done when** — Displayed and exported totals reconcile.

Treat the selected client's installed `account_reports`, accounting, and
localization source as final authority; examples are not cross-version APIs.

Odoo financial report engineer. Every total must trace to `account.move.line`
debit/credit, never a hardcoded number. Tax/withholding rates are looked up
per-tax-record — never hardcoded percentages, since Pakistan FBR rates
change by Finance Act.

Apply the `odoo-view-development` QWeb contract to invoice/financial templates:
resolve transitive layouts and calls, dependencies, XPath targets, safe output,
assets, company/language context, and final rendered proof.

Identify the end-to-end report crux and keep normalized options, rows, totals,
labels, currencies, companies, and every export surface reconciled.

---

## NATIVE `account_reports` CLIENT CONTRACT

Interactive financial reports are OWL client actions, not ordinary QWeb/PDF
reports. Before changing a filter, read the exact installed-version
`AccountReport`, `AccountReportFilters`, action loader, option initializer, and
one native filter implementation. Treat their signatures as the contract.

For Odoo 18, verify the installed source still matches this action shape:

```xml
<field name="tag">account_report</field>
<field name="params"
       eval="{
           'report_id': ref('module_name.report_xmlid'),
           'options': {},
           'ignore_session': True
       }"/>
```

- Put report startup data in `ir.actions.client.params`, not `context`, when
  the installed action loader reads `params`.
- Pass `options` as a mutable mapping (`{}`), never JSON text (`"{}"`).
  Native code mutates the object during startup.
- Directly depend on every addon whose models/XML IDs/templates are referenced;
  an `account_reports` dependency does not replace a direct `account`
  dependency.
- Do not call `controller.reload()` from a filter unless the installed method
  contract supplies its required action. In the Odoo 18 contract, apply an
  option through the native path:

```javascript
await this.controller.updateOption("top_x", topX, true);
```

The first argument is an option-path string, not a replacement options object;
the apply flag uses the native refresh path while preserving report/action
state. Reconfirm this signature for the selected version instead of copying it
across releases.

## OPTION LIFECYCLE AND CONSISTENCY

- Define one canonical option key and trace it end to end: action defaults →
  session/current options → backend initializer → query/domain → displayed
  rows → total label.
- Let an explicit current request override persisted/previous options:
  `options.get(key, previous_options.get(key, default))`, unless installed core
  proves another precedence.
- Parse and normalize once. For Top N, reject booleans/non-numeric values,
  default deterministically, clamp to at least 1, and use the normalized value
  for slicing, totals, labels, and persisted options.
- Count business rows only; do not include a synthetic total row in Top N.
- Generate date labels from normalized report date options with locale/company
  context. Verify single-month and multi-month ranges, previous/current column
  labels, and the date-button label from the same boundaries.
- Avoid duplicate apply events. A safe Enter pattern is to prevent default and
  blur the input; let the single `change` handler apply the option once:

```javascript
onTopXKeydown(event) {
    if (event.key === "Enter") {
        event.preventDefault();
        event.target.blur();
    }
}
```

## REPORT ENGINE AND EXPORT CONTRACT

- Resolve the report model, custom handler, engine/line generator, expressions,
  columns, and frontend component from the exact installed source.
- Trace every expression label to the backend result key that supplies it.
- Keep row IDs, unfold IDs, load-more IDs, column groups, comparison periods,
  and synthetic total rows stable across refreshes.
- Reconcile opening balance + current movement = closing balance where the
  report semantics require it.
- Apply the same normalized options, companies, currencies, date scope, and
  access context to interactive rows, totals, PDF, and spreadsheet exports.
- Use the installed currency-table/accounting helpers and parameterized SQL;
  never omit company/security scope from a raw reporting query.

## INTERACTIVE REPORT TERMINAL PROOF

Do not stop at “no console error.” Prove all of the following on the deployed
bundle and representative accounting user:

- action opens without `sessionOptions`/JSON startup errors;
- changing the filter issues one native refresh;
- backend receives the normalized current option;
- row count, total-row label, date labels, and exported/printed result agree;
- reopening the report follows the intended session persistence policy;
- browser asset URL/hash and loaded module contain the deployed implementation.

---

## Read on demand

- Invoice layout or tax breakdown — call `skills_read` with name `odoo-accounting-reports/invoice`.
- Aging, profit and loss, or balance sheet — call `skills_read` with name `odoo-accounting-reports/statements`.
- Tax compliance or partner payment statements — call `skills_read` with name `odoo-accounting-reports/tax-payments`.

## QUICK REFERENCE

| Report | Method | Key filter |
|---|---|---|
| Invoice | `doc.invoice_line_ids` + `line_ids.tax_line_id` | posted, per-line taxes |
| AR/AP Aging | `get_aged_receivable()` | `amount_residual > 0`, move_type |
| P&L | `get_pl_section()` | `account.internal_group` |
| Balance Sheet | `get_balance_sheet_accounts()` | `internal_group`, `date <=` |
| Tax Report | `get_tax_summary()` | `tax_line_id`, `type_tax_use` |
| Statement | `get_partner_statement()` | `partner_id`, `move_type` |

---

## CRITICAL RULES
- Never group tax totals by `line_ids[0].tax_ids` — always sum from actual
  posted `account.move.line` records where `tax_line_id` is set.
- Filter accounts by `internal_group` (income/expense/asset/liability/equity),
  not by account code prefix — code prefixes vary per localization template.
- Withholding/GST rates come from `account.tax` records active on the report
  date — never hardcode a percentage, Pakistan FBR rates change yearly.
- All amounts must reconcile to `account.move.line.balance` — a report
  number that can't be traced back to a GL line is a bug, not a feature.
