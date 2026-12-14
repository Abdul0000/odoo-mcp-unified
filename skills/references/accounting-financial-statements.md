# Odoo Financial Statement Examples

Use with the [owning skill](../12-SKILL-accounting-reports.md). Confirm examples against installed source.

## 2. AGED RECEIVABLE
```python
def get_aged_receivable(self, as_of_date=None):
    as_of_date = as_of_date or fields.Date.today()
    self.env.cr.execute("""
        SELECT p.id AS partner_id, p.name AS partner_name, am.name AS invoice_number,
               am.date AS invoice_date, am.amount_total, am.amount_residual,
               CASE WHEN %(today)s - am.date <= 30 THEN am.amount_residual ELSE 0 END AS b_1_30,
               CASE WHEN %(today)s - am.date BETWEEN 31 AND 60 THEN am.amount_residual ELSE 0 END AS b_31_60,
               CASE WHEN %(today)s - am.date BETWEEN 61 AND 90 THEN am.amount_residual ELSE 0 END AS b_61_90,
               CASE WHEN %(today)s - am.date > 90 THEN am.amount_residual ELSE 0 END AS b_90_plus
        FROM account_move am
        JOIN res_partner p ON am.partner_id = p.id
        WHERE am.move_type = 'out_invoice' AND am.state = 'posted'
          AND am.amount_residual > 0.01
        ORDER BY p.name, am.date
    """, {'today': as_of_date})
    return self.env.cr.dictfetchall()
```
Same pattern for AP aging: swap `move_type = 'out_invoice'` for `'in_invoice'`.

## 3. PROFIT & LOSS (real implementation, not a stub)
```python
def get_pl_section(self, section, date_from, date_to):
    """section: 'revenue' | 'cogs' | 'expenses' — maps to account.account.internal_group"""
    group_map = {'revenue': 'income', 'cogs': 'expense', 'expenses': 'expense'}
    self.env.cr.execute("""
        SELECT aa.name AS account_name, SUM(aml.balance) * -1 AS amount
        FROM account_move_line aml
        JOIN account_account aa ON aa.id = aml.account_id
        JOIN account_move am ON am.id = aml.move_id
        WHERE aa.internal_group = %s AND am.state = 'posted'
          AND am.date BETWEEN %s AND %s
        GROUP BY aa.id, aa.name ORDER BY aa.name
    """, (group_map[section], date_from, date_to))
    return self.env.cr.dictfetchall()

def get_pl_total(self, section, date_from, date_to):
    return sum(r['amount'] for r in self.get_pl_section(section, date_from, date_to))
```
`internal_group` distinguishes income/expense reliably across chart of
accounts localizations — don't filter by account code prefix, it varies
per `l10n_<country>` template.

## 4. BALANCE SHEET (real implementation)
```python
def get_balance_sheet_accounts(self, acc_type, as_of_date):
    """acc_type: 'asset' | 'liability' | 'equity' — internal_group"""
    self.env.cr.execute("""
        SELECT aa.name AS account_name, SUM(aml.balance) AS balance
        FROM account_move_line aml
        JOIN account_account aa ON aa.id = aml.account_id
        JOIN account_move am ON am.id = aml.move_id
        WHERE aa.internal_group = %s AND am.state = 'posted' AND am.date <= %s
        GROUP BY aa.id, aa.name
        HAVING SUM(aml.balance) != 0
        ORDER BY aa.name
    """, (acc_type, as_of_date))
    return self.env.cr.dictfetchall()

def get_balance_sheet_total(self, acc_type, as_of_date):
    return sum(r['balance'] for r in self.get_balance_sheet_accounts(acc_type, as_of_date))
```
Assets should net positive (debit-heavy); liabilities/equity net negative
in raw `balance` — flip sign in the template if presenting as positive
figures, but keep the underlying query sign-consistent with the GL.
