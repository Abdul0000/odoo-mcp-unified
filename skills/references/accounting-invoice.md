# Odoo Invoice Report Example

Use with the [owning skill](../12-SKILL-accounting-reports.md). Confirm examples against installed source.

## 1. INVOICE REPORT (multi-tax safe)
```xml
<record id="action_report_invoice_custom" model="ir.actions.report">
  <field name="name">Invoice</field>
  <field name="model">account.move</field>
  <field name="report_type">qweb-pdf</field>
  <field name="report_name">account_custom.report_invoice</field>
  <field name="binding_model_id" ref="account.model_account_move"/>
  <field name="binding_type">report</field>
</record>

<template id="report_invoice">
  <t t-call="web.html_container">
    <t t-call="web.external_layout">
      <t t-foreach="docs" t-as="doc">
        <div class="page">
          <h2>INVOICE <t t-esc="doc.name"/></h2>
          <p><strong>Bill To:</strong> <t t-esc="doc.partner_id.name"/></p>
          <p t-if="doc.partner_id.vat"><strong>Tax ID:</strong> <t t-esc="doc.partner_id.vat"/></p>

          <table class="table table-sm">
            <thead>
              <tr><th>Description</th><th class="text-right">Qty</th>
                  <th class="text-right">Unit Price</th><th class="text-right">Amount</th></tr>
            </thead>
            <tbody>
              <t t-foreach="doc.invoice_line_ids" t-as="line">
                <tr>
                  <td t-esc="line.product_id.name or line.name"/>
                  <td class="text-right" t-esc="line.quantity"/>
                  <td class="text-right" t-esc="'{:.2f}'.format(line.price_unit)"/>
                  <td class="text-right" t-esc="'{:.2f}'.format(line.price_subtotal)"/>
                </tr>
              </t>
            </tbody>
          </table>

          <!-- Tax breakdown: group by tax record across ALL lines, not just line[0] -->
          <table class="table table-sm">
            <tr><td><strong>Subtotal:</strong></td>
                <td class="text-right" t-esc="'{:.2f}'.format(doc.amount_untaxed)"/></tr>
            <t t-foreach="doc.line_ids.filtered(lambda l: l.tax_line_id).mapped('tax_line_id')" t-as="tax">
              <tr>
                <td><strong t-esc="tax.name"/>:</td>
                <td class="text-right">
                  <t t-set="tax_amount" t-value="sum(
                      doc.line_ids.filtered(lambda l: l.tax_line_id == tax).mapped('balance')
                  )"/>
                  <t t-esc="'{:.2f}'.format(abs(tax_amount))"/>
                </td>
              </tr>
            </t>
            <tr class="border-top border-dark">
              <td><strong>Total:</strong></td>
              <td class="text-right"><strong t-esc="'{:.2f}'.format(doc.amount_total)"/></td>
            </tr>
          </table>
        </div>
        <div t-if="not doc_last" class="page-break"/>
      </t>
    </t>
  </t>
</template>
```
**Fix note**: tax totals must be read from `account.move.line` records
where `tax_line_id` is set (the actual posted tax lines) — grouping by
`invoice_line_ids[0].tax_ids` breaks the moment different lines carry
different taxes. Always sum from the real tax lines, not line-zero's config.
