# Odoo Studio and Protected View Data

Use with the [owning skill](../15-SKILL-views.md). Confirm examples against installed source.

## 6. `noupdate` AND STUDIO

- A new inheriting view may validly target a protected parent.
- Updating the same external-ID record inside `noupdate="1"` does not normally
  reapply on module upgrade; use a justified migration/hook when required.
- Prove fresh-install and upgrade behavior separately for protected data.
- Treat Studio customizations as database overlays, not necessarily repository
  files. Include active `ir.ui.view`/`ir.model.data` records and priorities when
  live access exists.
- Prefer stable source-controlled anchors over generated Studio-only nodes.
- If live Studio/compiled-view proof is unavailable, report it as unverified
  instead of claiming the view is correct.
