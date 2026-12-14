# Odoo View Layouts and Dashboards

Use with the [owning skill](../15-SKILL-views.md). Confirm examples against installed source.

### Form layout for normal fields

For a form section with four or fewer normal fields, place the fields directly
inside one `<group>`.

```xml
<group>
    <field name="name"/>
    <field name="partner_id"/>
</group>
```

For a section with five or more normal fields, wrap each pair of column
`<group>` elements in its own parent `<group>`. Repeat the parent group as
a sibling for each additional pair. Keep two inner groups per parent. If the
final pair has fields in only one column, keep its second group empty.

```xml
<group>
    <group>
        <!-- Column 1 -->
    </group>
    <group>
        <!-- Column 2 -->
    </group>
</group>

<group>
    <group>
        <!-- Column 3 -->
    </group>
    <group>
        <!-- Column 4 -->
    </group>
</group>
```

Group fields by how users work. Keep related values together, such as partner
and contact details or start and end dates. Order them for the user's workflow.
When extending an existing form, use a stable XPath to place the field near
its peers. Preserve the surrounding layout when the request only adds or moves
a field. Apply the grouping rule when creating or reorganizing a section.

### View types and checks

| View | Implementation and verification |
|---|---|
| Form | Use a `header` for workflow buttons and status, a `sheet` for record content, and a `notebook` for distinct pages when needed. Check create, edit, save, and modifiers on new and existing records. |
| Settings | Where the installed settings view uses `app`, `block`, and `setting`, extend those named sections. Reload after saving to confirm that the setting persisted in the intended scope. |
| List | Use the version-correct root. `editable` enables inline editing. Use `column_invisible` to hide a whole column and `invisible` for per-record visibility. Whole-column expressions lack row values. Check row opening and permissions separately from inline editing. |
| Search | Give filters stable names for `search_default_<name>` action context keys. Use `filter_domain` with `self` for custom input matching and `group_by` in filter context for grouping. Adjacent filters combine with OR. Separate groups when AND is intended. Check search panel options and the resulting record set. |
| Kanban | Define the card template under `templates`. Use `kanban-box` on Odoo 16-17 and the documented `card` template for new Odoo 18-19 views. Check the actual parent template before extending an existing view. Fetch fields used in card logic and verify grouping, quick create, and drag-and-drop if enabled. |
| Graph | Choose groupings and stored, aggregatable measures. Compare totals and date buckets with known records under the same action domain. |
| Pivot | Define row and column dimensions and stored measures. Check totals and drill-down where enabled. Non-stored computed fields cannot be aggregated by graph or pivot views. |
| Calendar | Use `date_start` with an end or duration where relevant. Check all-day events, user timezone, and quick-create behavior if enabled. |
| Activity | Verify the `mail` dependency and `mail.activity.mixin` on the model. Define the `activity-box` template and test opening the record and its activities. |
| Hierarchy | Verify that the installed addon registers `hierarchy`. Use the model's actual parent/child relation and follow the installed node template, such as `hierarchy-box` in Odoo 19 Departments. Check expand/collapse, record opening, and reparenting permissions if drag is enabled. |
| Cohort | Verify the Enterprise addon and meaningful `date_start` / `date_stop` fields. Check intervals, retention versus churn, and drill-down. |
| Grid | Verify the Enterprise addon, row and column fields, and numeric measures. When adjustment is enabled, check the method or action and write permissions. |
| Gantt | Verify the Enterprise addon and start/stop fields. Check scale, grouping, and write behavior when tasks can be rescheduled. |
| Map | Verify the Enterprise addon and a Many2one to `res.partner` for locations. Check records with missing addresses and the map provider configuration when routing is enabled. |
| QWeb | A QWeb view used directly in a window action declares its type explicitly. For reports, website views, and frontend templates, verify the template's own render context and loading mechanism. |

For an addon-specific view type, inspect the installed addon's view registration,
XML schema, and window action support before selecting it.

### Dashboards

My Dashboard embeds existing views. Verify each embedded action, saved filter,
and result as the intended user. Odoo 19's `board` addon defines My Dashboard as
a form containing a `<board>` element.

- Use graph or pivot views for standard model summaries. Use a spreadsheet
  dashboard for KPIs across multiple Odoo data sources and pages.
- Duplicate a standard spreadsheet dashboard before customization so the
  custom copy survives upgrades. Map every global filter to its intended
  field in each data source, such as invoice date versus payment date.
- Dashboard access groups control who opens it. Model access and record rules
  determine which live data each viewer sees. Verify totals, filters, and
  drill-down with a representative user and company.
- Use the Owl skill for dashboards that need a custom interactive client action.
