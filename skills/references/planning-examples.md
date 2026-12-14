# Odoo Planning Worked Examples

Use with the [owning skill](../14-SKILL-planning.md). Confirm examples against installed source.

## Worked Odoo examples

These illustrate decisions, not installed API definitions or mandatory files. Verify the selected version and owning source before using any symbol.

### Bug: a stored amount stays stale after a line edit

- Acceptance: changing a relevant line value updates the stored amount to the business formula established by source/request.
- Evidence: inspect the custom compute, dependency declarations and line-write path. Hypothesis: a dependency is missing; an incorrect formula or an overriding write may instead explain the symptom.
- Check: reproduce changing that dependency in an Odoo test and compare the stored result; reject the hypothesis if the compute runs correctly and another method overwrites it.
- Change: repair the evidenced cause in the owning addon; preserve currency rounding and batch behavior. Avoid an unrelated onchange or `sudo()` workaround.
- Verify: cover the original line edit and a relevant multi-record/rounding case. Without an Odoo runtime, report static verification only and leave behavior unverified.

### Feature: expose an existing field on an order form

- Acceptance: intended users can see/edit the field in the requested location under existing permissions.
- Evidence: confirm the field already exists, its owning addon, installed parent view/XML ID and a unique insertion anchor. Inspect group restrictions and inherited views.
- Change: add the narrow inherited view and required manifest/dependency wiring. Do not create another field or broaden access to make the view load.
- Verify: check XML/reference closure and, where available and authorized, upgrade/render the compiled view for a representative user. Source inspection alone does not prove the rendered view.

### New addon: track equipment loans

- Acceptance: an authorized user records equipment, borrower and return state; unauthorized users cannot access loans. Resolve any unspecified business rule that materially changes the design, such as whether concurrent loans are allowed.
- Evidence: inspect existing equipment/employee models, project conventions and access patterns before choosing relations; avoid duplicating an installed business model.
- Change: close the requested models/logic, security, views/actions/menus, imports, manifest and dependencies. Add multi-company handling only as required by the actual ownership model and scope.
- Verify: exercise the requested loan/return flow, applicable constraints and access rules in Odoo. Installation success alone does not prove business behavior. Keep deployment within the user's authorized target.
