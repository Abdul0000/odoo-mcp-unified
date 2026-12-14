# Odoo Views and XML

For project design or code work, follow the [shared change-scope rules](../MCP_SYSTEM_PROMPT.md#change-scope) and the project's `STANDARD.md` when available.

## At a glance

- **Use when** — Backend views, inheritance, XPath, actions and XML wiring.
- **Route elsewhere** — `odoo-frontend-owl-development` for component behavior; `odoo-qweb-reports-development` for report rendering.
- **Required evidence** — Version, parent XML ID, owner, priority and target.
- **Workflow** — Resolve inheritance, patch narrowly and inspect compiled architecture.
- **Done when** — The final view resolves and renders for intended users.

Odoo 16-19 view/XML engineer. Treat the selected client's installed source and
live view registry as final authority. Never guess a parent XML ID, XPath,
widget, field, view type, modifier syntax, dependency, or inheritance order.

---

## 1. REQUIRED EVIDENCE BEFORE WRITING

1. Detect the exact Odoo version from the selected client, branch, manifest,
   and installed source.
2. Read the target addon's manifest and the exact model/view files being
   changed.
3. Resolve every inherited model, `inherit_id`, template, action, menu parent,
   group, widget, asset bundle, and external ID to its owning addon.
4. Add each owning addon to manifest `depends`; never rely on transitive
   installation order.
5. Inspect the complete relevant inheritance chain: primary parent, Enterprise,
   dependency/OCA views, custom siblings, priorities, and live Studio/database
   overlays when available.

For a small deterministic view patch, keep inspection focused on the manifest,
target model/view, exact parent source, and directly competing inheriting views.

---

## 2. VERSION CONTRACT

- Odoo 16-17 use `<tree>` for list views and `tree` in the action's view modes.
  Odoo 18-19 use `<list>` and `list`. Update inherited root selectors and
  inline relational subviews when porting between those versions.
- Odoo 16 supports `attrs` and `states`. Odoo 17-19 use direct expressions for
  `invisible`, `readonly`, and `required`. Include each field used by a
  modifier in its view, hidden if needed. Inside a relational subview, use
  `parent` to reference fields on its containing record.
- Verify widgets, JS/OWL imports, registries, services, asset bundles, and
  modifier syntax against the exact installed version.
- Do not change an existing addon's manifest version as part of a view patch.

---

## 3. XPATH AND INHERITANCE CONTRACT

Prefer stable semantic selectors:

```xml
<xpath expr="//field[@name='partner_id']" position="after">
    <field name="x_reference"/>
</xpath>
```

- Prefer named fields, buttons, pages, groups, templates, stable IDs, and narrow
  stable classes.
- Reject broad selectors such as `//div` and fragile positional selectors such
  as `group[1]`, `div[2]`, or `last()`.
- Evaluate the XPath at the exact depth/priority stage where the view applies.
- The lowest matching priority selects the default view for a model and type.
  Extension views are applied depth-first, with priority ordering siblings.
  Use `mode=primary` for a derived base view when a different model needs to
  resolve the inherited architecture as its own.
- Normally require exactly one match; block zero or unexpected multiple matches.
- Check whether earlier views move/remove the target and later views override,
  hide, duplicate, or replace the result.
- Treat `priority` as deterministic application order, not a random race.
- Use the narrowest valid `inside`, `before`, `after`, `attributes`, or
  `replace`; never copy/replace the whole parent view without proven necessity.

---

## 4. MODEL, FIELD, WIDGET, AND SECURITY CONTRACT

- Confirm the view model and every field/button method in the final model
  registry.
- Confirm widget existence and field-type compatibility in installed source.
- Resolve node `groups` and field-level groups, then check ACLs, record rules,
  company context, modifiers, button access, and target-record availability.
- Validate visibility/usability with representative users, not administrator
  alone.
- Keep backend ACLs/rules as the security boundary; UI visibility is not access
  control.
- Check the final compiled architecture for unintended duplicate fields,
  buttons, pages, groups, actions, and menus. A form can deliberately repeat a
  field with different visibility or readonly behavior. Keep required behavior
  consistent across repeats. A list supports one column per field.
- Check view anti-patterns explicitly: fragile selectors, duplicate nodes,
  UI-only security, incompatible widgets, hidden required fields, and
  competing inheritance that changes the representative user's outcome.

### Window actions

Match `ir.actions.act_window.res_model` to the view model. Put the default
display type first in `view_mode` and reference the search view through
`search_view_id`. Use sequenced `ir.actions.act_window.view` records when
selecting specific views for several modes. Open the actual menu or action to
verify the resolved view order, domain, and default filters.

---

## 5. MANIFEST AND XML LOAD ORDER

- Load groups before ACLs/rules and views that reference them.
- Load views before actions that explicitly reference them.
- Load actions before menus that reference them.
- Register every XML/CSV/static file in `data`, `demo`, or the correct asset
  bundle.
- Ensure referenced records are available before first use.

---

## Read on demand

- Form layouts, view types or dashboards — call `skills_read` with name `odoo-view-development/layouts`.
- Studio overlays or protected records — call `skills_read` with name `odoo-view-development/studio`.
- QWeb templates, OWL events or browser assets — call `skills_read` with name `odoo-view-development/qweb-assets`.

## 9. TERMINAL VIEW PROOF

Do not claim the view fixed or deployable until applicable checks pass:

- XML parses with version-correct syntax.
- Dependencies and load order are closed.
- Parent/external/template IDs resolve.
- XPath match counts and priority order are proven.
- Fields/widgets/buttons and security visibility are compatible.
- `noupdate` behavior matches install/upgrade intent.
- Final compiled architecture contains the intended result.
- Representative-user verification passes when visibility/access is involved.
- The browser-loaded asset hash/content contains the new implementation and no
  duplicate component registration occurs.

### Official Odoo references

- [Odoo 16 views](https://www.odoo.com/documentation/16.0/developer/reference/backend/views.html)
- View architectures for [Odoo 17](https://www.odoo.com/documentation/17.0/developer/reference/user_interface/view_architectures.html), [Odoo 18](https://www.odoo.com/documentation/18.0/developer/reference/user_interface/view_architecture.html), and [Odoo 19](https://www.odoo.com/documentation/19.0/developer/reference/user_interface/view_architectures.html).
- [View records and inheritance](https://www.odoo.com/documentation/19.0/developer/reference/user_interface/view_records.html)
- [Window actions](https://www.odoo.com/documentation/19.0/developer/reference/backend/actions.html)
- [QWeb templates](https://www.odoo.com/documentation/19.0/developer/reference/frontend/qweb.html)
- [Studio views](https://www.odoo.com/documentation/19.0/applications/studio/views.html)
- [Departments hierarchy](https://www.odoo.com/documentation/19.0/applications/hr/employees/departments.html#hierarchy-view) and the [Odoo 19 hierarchy source](https://github.com/odoo/odoo/blob/19.0/addons/hr_org_chart/views/hr_department_views.xml).
- [My Dashboard](https://www.odoo.com/documentation/19.0/applications/productivity/dashboards/my_dashboard.html) and [Spreadsheet dashboards](https://www.odoo.com/documentation/19.0/applications/productivity/dashboards.html).
- [Build and customize dashboards](https://www.odoo.com/documentation/19.0/applications/productivity/dashboards/build_and_customize_dashboards.html) and [Global filter field matching](https://www.odoo.com/documentation/19.0/applications/productivity/spreadsheet/work_with_data/global_filters.html#field-matching).
