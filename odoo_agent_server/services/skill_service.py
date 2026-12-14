from __future__ import annotations

from pathlib import Path
import re

from fastapi import HTTPException, status


_SKILLS = {
    "odoo-accounting-development": ("01-SKILL-accounting.md", "Accounting: invoices, journals, payments, taxes, reconciliation."),
    "odoo-manufacturing-development": ("02-SKILL-manufacturing.md", "MRP: BoMs, work orders, quality, planning, costing."),
    "odoo-inventory-development": ("03-SKILL-inventory.md", "Inventory: warehouses, stock moves, routes, valuation."),
    "odoo-sales-development": ("04-SKILL-sales.md", "Sales: quotations, pricing, orders, invoicing, portal."),
    "odoo-purchase-development": ("05-SKILL-purchase.md", "Purchase: vendors, orders, receipts, billing, procurement."),
    "odoo-hr-payroll-development": ("06-SKILL-hr-payroll.md", "HR: payroll, contracts, attendance, leave, timesheets."),
    "odoo-crm-pipeline-development": ("07-SKILL-crm-pipeline.md", "CRM: leads, opportunities, stages, automation, forecasting."),
    "odoo-helpdesk-development": ("08-SKILL-helpdesk.md", "Helpdesk: tickets, teams, SLAs, portal, automation."),
    "odoo-sql-query-development": ("09-SKILL-sql-queries.md", "ORM/SQL: domains, joins, read_group, analytics, performance."),
    "odoo-all-modules-reference": ("10-ALL-MODULES-REFERENCE.md", "Module choice, dependencies, models, integration roadmap."),
    "odoo-qweb-reports-development": ("11-SKILL-qweb-reports-development.md", "QWeb PDF/HTML: templates, controllers, layout, performance."),
    "odoo-accounting-reports": ("12-SKILL-accounting-reports.md", "Financial reports: accounting engine, statements, taxes, exports."),
    "odoo-pos-development": ("odoo-pos-development-skill.md", "POS: sessions, orders, payments, OWL, receipts, hardware."),
    "odoo-website-development": ("odoo-website-development.md", "Website: themes, QWeb, snippets, eCommerce, controllers, SEO."),
    "odoo-custom-module-development": ("13-SKILL-custom-module.md", "Standalone addon: models, manifest, security, views, menus."),
    "odoo-task-planning": ("14-SKILL-planning.md", "Evidence-based reasoning guide: acceptance, cause, scope, impact and verification."),
    "odoo-view-development": ("15-SKILL-views.md", "Views/XML: version, XPath, inheritance, security, actions."),
    "odoo-backend-development": ("16-SKILL-backend.md", "Backend ORM: models, fields, computes, constraints, batching."),
    "odoo-frontend-owl-development": ("17-SKILL-frontend-owl.md", "Frontend: Owl, registries, widgets, patches, client actions, dashboards."),
    "odoo-integration-development": ("18-SKILL-integration.md", "Integrations: API controllers, JSON-RPC, JSON-2, webhooks, retries."),
    "odoo-security-development": ("19-SKILL-security.md", "Security: ACLs, record rules, companies, controllers, sudo."),
    "odoo-runtime-debugging": ("20-SKILL-runtime-debugging.md", "Runtime diagnosis: tracebacks, silent errors, browser, performance."),
    "odoo-test-development": ("21-SKILL-tests.md", "Regression tests: ORM, security, HTTP, reports, OWL, browser."),
    "odoo-code-review": ("22-SKILL-code-review.md", "Review: correctness, security, regression, performance, upgrades."),
    "odoo-upgrade-migration": ("23-SKILL-upgrade-migration.md", "Migration: APIs, views, assets, manifests, data upgrades."),
    "odoo-ai-mcp-development": ("24-SKILL-ai-mcp.md", "MCP/LLM: tools, RAG, authorization, evidence, continuation."),
    "odoo-functional-flow-testing": ("25-SKILL-functional-flow-testing.md", "Live record-flow tests with permission and read-back proof."),
    "odoo-architecture-standardization": ("26-SKILL-architecture-standardization.md", "Architecture review and shared design standards for Odoo addons and workflows."),
}


_SKILL_REFERENCES = {
    "odoo-view-development/layouts": ("views-layouts.md", "Form layout, view types and dashboards."),
    "odoo-view-development/studio": ("views-studio.md", "Studio overlays and protected view data."),
    "odoo-view-development/qweb-assets": ("views-qweb-assets.md", "QWeb, OWL events and browser asset proof."),
    "odoo-accounting-reports/invoice": ("accounting-invoice.md", "Invoice template and tax lines."),
    "odoo-accounting-reports/statements": ("accounting-financial-statements.md", "Aging, profit and loss, and balance sheet."),
    "odoo-accounting-reports/tax-payments": ("accounting-tax-payments.md", "Tax and partner payment statements."),
    "odoo-task-planning/examples": ("planning-examples.md", "Worked examples for planning Odoo changes."),
}

_ALIASES = {
    "task-coordination": "odoo-ai-mcp-development",
    "durable-tasks": "odoo-ai-mcp-development",
    "accounting": "odoo-accounting-development",
    "manufacturing": "odoo-manufacturing-development",
    "mrp": "odoo-manufacturing-development",
    "inventory": "odoo-inventory-development",
    "stock": "odoo-inventory-development",
    "sales": "odoo-sales-development",
    "purchase": "odoo-purchase-development",
    "procurement": "odoo-purchase-development",
    "hr-payroll": "odoo-hr-payroll-development",
    "payroll": "odoo-hr-payroll-development",
    "crm": "odoo-crm-pipeline-development",
    "helpdesk": "odoo-helpdesk-development",
    "sql": "odoo-sql-query-development",
    "sql-queries": "odoo-sql-query-development",
    "query": "odoo-sql-query-development",
    "queries": "odoo-sql-query-development",
    "orm": "odoo-sql-query-development",
    "database": "odoo-sql-query-development",
    "analytics": "odoo-sql-query-development",
    "report": "odoo-qweb-reports-development",
    "reports": "odoo-qweb-reports-development",
    "reporting": "odoo-sql-query-development",
    "pos": "odoo-pos-development",
    "website": "odoo-website-development",
    "modules": "odoo-all-modules-reference",
    "all-modules": "odoo-all-modules-reference",
    "module-reference": "odoo-all-modules-reference",
    "qweb": "odoo-qweb-reports-development",
    "qweb-report": "odoo-qweb-reports-development",
    "qweb-reports": "odoo-qweb-reports-development",
    "qweb-reporting": "odoo-qweb-reports-development",
    "pdf-report": "odoo-qweb-reports-development",
    "pdf-reports": "odoo-qweb-reports-development",
    "report-template": "odoo-qweb-reports-development",
    "accounting-report": "odoo-accounting-reports",
    "accounting-reports": "odoo-accounting-reports",
    "financial-report": "odoo-accounting-reports",
    "financial-reports": "odoo-accounting-reports",
    "invoice-report": "odoo-accounting-reports",
    "ar-aging": "odoo-accounting-reports",
    "profit-loss": "odoo-accounting-reports",
    "balance-sheet": "odoo-accounting-reports",
    "tax-report": "odoo-accounting-reports",
    "custom-module": "odoo-custom-module-development",
    "custom module": "odoo-custom-module-development",
    "new-module": "odoo-custom-module-development",
    "standalone-module": "odoo-custom-module-development",
    "own-model": "odoo-custom-module-development",
    "scratch-module": "odoo-custom-module-development",
    "reasoning": "odoo-task-planning",
    "reasoning-guide": "odoo-task-planning",
    "planning": "odoo-task-planning",
    "plan": "odoo-task-planning",
    "task-plan": "odoo-task-planning",
    "scope": "odoo-task-planning",
    "checklist": "odoo-task-planning",
    "view": "odoo-view-development",
    "views": "odoo-view-development",
    "xpath": "odoo-view-development",
    "xml-view": "odoo-view-development",
    "backend-view": "odoo-view-development",
    "view-xml": "odoo-view-development",
    "dashboard": "odoo-view-development",
    "spreadsheet-dashboard": "odoo-view-development",
    "backend": "odoo-backend-development",
    "python-model": "odoo-backend-development",
    "orm-model": "odoo-backend-development",
    "model-inheritance": "odoo-backend-development",
    "owl": "odoo-frontend-owl-development",
    "frontend": "odoo-frontend-owl-development",
    "javascript": "odoo-frontend-owl-development",
    "owl-dashboard": "odoo-frontend-owl-development",
    "integration": "odoo-integration-development",
    "api-integration": "odoo-integration-development",
    "webhook": "odoo-integration-development",
    "controller": "odoo-integration-development",
    "json-rpc": "odoo-integration-development",
    "jsonrpc": "odoo-integration-development",
    "json-2": "odoo-integration-development",
    "security": "odoo-security-development",
    "access-rights": "odoo-security-development",
    "record-rules": "odoo-security-development",
    "debug": "odoo-runtime-debugging",
    "debugging": "odoo-runtime-debugging",
    "runtime-error": "odoo-runtime-debugging",
    "tests": "odoo-test-development",
    "testing": "odoo-test-development",
    "regression-test": "odoo-test-development",
    "review": "odoo-code-review",
    "code-review": "odoo-code-review",
    "migration": "odoo-upgrade-migration",
    "version-upgrade": "odoo-upgrade-migration",
    "ai": "odoo-ai-mcp-development",
    "mcp": "odoo-ai-mcp-development",
    "rag": "odoo-ai-mcp-development",
    "functional-flow": "odoo-functional-flow-testing",
    "flow-test": "odoo-functional-flow-testing",
    "live-records": "odoo-functional-flow-testing",
}


# Explicit operations take precedence over nouns describing the implementation surface.
_INTENT_ROUTES = (
    (
        "odoo-architecture-standardization",
        r"(?:review|audit|standardize|standardise) (?:the |our |this )?(?:odoo |module['’]s |addon['’]s )?architecture\b"
        r"|architecture (?:review|audit|standardization)\b",
    ),
    (
        "odoo-code-review",
        r"(?:review|audit) (?:this |the |our |my |an? )?"
        r"(?:code|diff|patch|pr|pull request|module|xml|xpath|(?:inherited )?(?:form |list )?view|qweb template)\b"
        r"|(?:check|inspect)\b[^.!?\n]*?\b(?:only (?:give|report|list) findings|for (?:obvious|potential) bugs)\b"
        r"|review only\b|(?:code|security|pull request) review\b",
    ),
    (
        "odoo-upgrade-migration",
        r"(?:migrate|port|upgrade)\b[^.!?\n]*\b(?:odoo \d+|from (?:odoo )?\d+ to (?:odoo )?\d+)\b",
    ),
    (
        "odoo-runtime-debugging",
        r"(?:debug|diagnose|investigate|reproduce|fix)\b[^!?\n]*?"
        r"\b(?:traceback|runtime error|console error|repeated failure|silent wrong result)\b",
    ),
    (
        "odoo-functional-flow-testing",
        r"(?:run|execute|preview|test) (?:an? |the )?(?:live )?(?:functional|business record) flow\b",
    ),
    (
        "odoo-test-development",
        r"(?:verify|validate|check|test)\b[^!?\n]*?"
        r"\b(?:renders?|compiles?|installs?|upgrades?|in (?:an? |the )?odoo (?:test )?runtime)\b"
        r"|(?:write|add|run) (?:an? |the )?(?:regression |module |orm |ui )?tests?\b",
    ),
    (
        "odoo-task-planning",
        r"(?:plan|scope) (?:this |the |our |an? )?(?:change|implementation|new addon|new module|feature|migration)\b",
    ),
)
_REQUEST_PREFIX = re.compile(r"^\s*(?:please[, ]+)?(?:(?:can|could|would) you\s+)?(?:please\s+)?")
_LEADING_SCOPE_NOTE = re.compile(
    r"^(?:(?:do not|don't|never|skip)\s+(?:use|load|review|audit|edit|fix|debug|test|deploy|push|run)\b"
    r"|use no (?:live|production) (?:data|records)\b)[^;.!?\n]*(?:[;.!?\n]\s*|$)"
)
_SCOPE_EXCLUSION = re.compile(
    r"(?:\s*[;,]\s*|\s+)(?:(?:but|and)\s+)?(?:do not|don't|never|without)\s+"
    r"(?:using|loading|reviewing|auditing|editing|fixing|debugging|testing|deploying|pushing|running"
    r"|use|load|review|audit|edit|fix|debug|test|deploy|push|run)\b"
)
_NAMED_SKILL = re.compile(r"^(?:use|load) (?:the )?`?([a-z0-9-]+)(?:/[a-z0-9-]+)?`?(?: (skill)\b|(?=\s|[.,;:]|$))")
_ROMAN_URDU_INTENT = re.compile(r"\b(review|audit|verify|validate|test)\s+(?:karo|karein|karen|kar (?:do|dein))\b")
_ROMAN_URDU_EXCLUSION = re.compile(
    r"\b(?:code change|edit|deploy|push|review|audit|verify|test|fix)\s+mat\s+(?:karna|karo|karein|karen)\b"
)



_ROUTING_TERMS = {
    "odoo-architecture-standardization": (
        "architecture standardization", "architecture review", "architecture audit",
        "standardize architecture", "standardise architecture", "standardize odoo modules",
        "cross-module design audit", "propose a standard.md",
    ),
    "odoo-view-development": (
        "xpath", "inherited view", "inherit_id", "form view", "list view",
        "tree view", "backend view", "xml view", "ir.ui.view", "studio view",
        "field placement", "add field to form", "button in view",
        "attrs states", "view priority",
        "dashboard", "spreadsheet dashboard", "my dashboard", "global filter",
    ),
    "odoo-accounting-reports": (
        "accounting report", "financial report", "invoice report", "ar aging",
        "aged receivable", "profit loss", "balance sheet", "tax report",
        "partner statement", "account report filter", "account_reports",
        "accountreportfilters", "updateoption", "report options",
    ),
    "odoo-runtime-debugging": (
        "traceback", "runtime error", "server error", "javascript error",
        "console error", "cron failed", "queue failed", "webhook failed",
        "same issue persists", "still not fixed", "repeated failure",
    ),
    "odoo-test-development": (
        "regression test", "savepointcase", "transactioncase", "httptest",
        "httpcase", "mocked test", "test case", "test coverage",
        "verify module install", "verify module upgrade", "module verification",
        "module regression", "module smoke test",
    ),
    "odoo-code-review": (
        "code review", "review this diff", "review this module", "audit this module",
        "security review", "production readiness", "pull request review",
    ),
    "odoo-upgrade-migration": (
        "version migration", "migrate from", "migrate to", "upgrade compatibility",
        "deprecated api", "migration script", "pre-migrate", "post-migrate",
    ),
    "odoo-ai-mcp-development": (
        "mcp tool", "mcp server", "model context protocol", "rag pipeline",
        "llm provider", "openai integration", "ai assistant", "embedding",
    ),
    "odoo-functional-flow-testing": (
        "flow test", "functional flow", "run sale order", "run purchase order",
        "create live record", "update live record", "record action",
        "record_create", "record_write", "persistent_test",
    ),
    "odoo-qweb-reports-development": (
        "qweb", "qweb report", "pdf report", "pdf layout", "print report",
        "report template", "paperformat", "wkhtmltopdf", "ir.actions.report",
    ),
    "odoo-sql-query-development": ("sql", "query", "search_read", "read_group", "domain", "group by", "aggregate", "record count", "analytics"),
    "odoo-frontend-owl-development": (
        "owl component", "client action", "field widget", "use service",
        "useservice", "registry category", "javascript patch", "web.assets_backend",
        "owl dashboard", "owl customization", "owl patch", "js_class", "ir.actions.client",
    ),
    "odoo-integration-development": (
        "external api", "api integration", "external integration", "webhook", "provider client",
        "rate limit", "external id", "sync queue", "third party",
        "controller", "api controller", "http.route", "json-rpc", "json rpc",
        "jsonrpc", "xml-rpc", "json-2",
    ),
    "odoo-security-development": (
        "access control", "access rights", "ir.model.access", "record rule",
        "ir.rule", "cross company", "portal token", "portal ownership",
        "public route", "public endpoint", "csrf", "sudo boundary",
        "access leak", "security leak", "permission denied",
    ),
    "odoo-backend-development": (
        "computed field", "onchange", "python constraint", "model constraint",
        "override create", "override write", "model inheritance", "_inherit",
        "message_post", "mail.thread", "batch method",
    ),
    "odoo-pos-development": (
        "point of sale", "pos", "pos_", "receipt", "payment screen", "restaurant pos",
        "pos receipt", "pos session", "pos checkout", "pos payment",
    ),
    "odoo-website-development": ("website", "web page", "landing page", "snippet", "ecommerce", "portal page", "seo", "website controller", "portal controller"),
    "odoo-manufacturing-development": ("manufacturing", "mrp", "bill of materials", "bom", "work order"),
    "odoo-inventory-development": ("inventory", "warehouse", "stock move", "picking", "location", "reservation"),
    "odoo-sales-development": ("sale order", "sales order", "quotation", "pricelist", "subscription"),
    "odoo-purchase-development": ("purchase order", "vendor", "procurement", "replenishment", "request for quotation", "rfq"),
    "odoo-hr-payroll-development": ("payroll", "payslip", "employee", "attendance", "leave", "timesheet", "contract"),
    "odoo-crm-pipeline-development": ("crm", "lead", "opportunity", "pipeline", "sales team"),
    "odoo-helpdesk-development": ("helpdesk", "ticket", "sla", "support team", "escalation"),
    "odoo-accounting-development": ("invoice", "journal", "payment", "tax", "reconciliation", "fiscal position", "account.move"),
    "odoo-all-modules-reference": ("which module", "module dependency", "module selection", "choose module", "available addons", "implementation roadmap"),
    "odoo-custom-module-development": ("custom module", "new module", "new addon", "standalone addon", "create addon", "scaffold addon", "module scaffold", "standalone module", "own model", "own table", "scratch module", "_name =", "not inherit"),
    "odoo-task-planning": ("plan", "planning", "reasoning guide", "scope this", "before implementing", "file checklist", "what files are needed", "break down the task"),
}


def _validate_registry() -> None:
    filenames = [filename for filename, _description in _SKILLS.values()]
    if len(filenames) != len(set(filenames)):
        raise RuntimeError("Each authoritative Odoo skill must own one unique source file.")
    unknown_aliases = sorted(set(_ALIASES.values()) - set(_SKILLS))
    route_names = set(_ROUTING_TERMS) | {name for name, _ in _INTENT_ROUTES}
    unknown_routes = sorted(route_names - set(_SKILLS))
    unknown_reference_owners = sorted({name.partition("/")[0] for name in _SKILL_REFERENCES} - set(_SKILLS))
    if unknown_aliases or unknown_routes or unknown_reference_owners:
        raise RuntimeError(
            f"Invalid skill registry references: aliases={unknown_aliases}, routes={unknown_routes}, "
            f"reference_owners={unknown_reference_owners}"
        )


_validate_registry()


def _skills_root() -> Path:
    return Path(__file__).resolve().parents[2] / "skills"


class SkillService:
    @staticmethod
    def names() -> list[str]:
        return list(_SKILLS)

    def list(self, task_description: str | None = None) -> dict:
        result = {
            "skills": [
                {"name": name, "description": description}
                for name, (_, description) in _SKILLS.items()
            ],
            "count": len(_SKILLS),
            "loading": "on_demand",
            "selection_policy": "single_primary_owner",
        }
        if str(task_description or "").strip():
            result["recommendation"] = self.recommend(task_description or "")
        return result

    @staticmethod
    def recommend(task_description: str) -> dict | None:
        request = _REQUEST_PREFIX.sub("", str(task_description or "").lower(), count=1)
        request = _LEADING_SCOPE_NOTE.sub("", request, count=1)
        request = _SCOPE_EXCLUSION.split(request, maxsplit=1)[0]
        request = _ROMAN_URDU_EXCLUSION.sub("", request).strip(" ,;")
        named = _NAMED_SKILL.match(request)
        named_owner = named[1] if named else ""
        if named and named[2]:
            named_owner = _ALIASES.get(named_owner, named_owner)
        if named_owner in _SKILLS:
            name, score, matched = named_owner, 3, [named_owner]
        else:
            for name, pattern in _INTENT_ROUTES:
                match = re.match(pattern, request)
                if match:
                    score, matched = 3, [match.group()]
                    break
            else:
                match = _ROMAN_URDU_INTENT.search(request)
                if match:
                    if match[1] in {"review", "audit"}:
                        name = ("odoo-architecture-standardization" if re.search(r"\barchitecture\b", request)
                                else "odoo-code-review")
                    else:
                        name = "odoo-test-development"
                    score, matched = 3, [match.group()]
                else:
                    ranked: list[tuple[int, str, list[str]]] = []
                    for name, terms in _ROUTING_TERMS.items():
                        matched = [term for term in terms if re.search(
                            r"(?<!\w)" + re.escape(term) + ("" if term.endswith("_") else r"(?!\w)"), request
                        )]
                        if matched:
                            score = sum(3 if " " in term or "." in term or "_" in term else 1 for term in matched)
                            ranked.append((score, name, matched))
                    ranked.sort(reverse=True)
                    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
                        return None
                    score, name, matched = ranked[0]
        return {
            "name": name,
            "matched_terms": matched[:5],
            "confidence": "high" if score >= 3 else "medium",
            "selection_policy": "single_primary_owner",
        }

    def read(self, name: str) -> dict:
        requested, separator, topic = str(name or "").strip().lower().partition("/")
        owner = _ALIASES.get(requested, requested)
        canonical = owner + separator + topic
        entry = _SKILL_REFERENCES.get(canonical) if separator else _SKILLS.get(owner)
        if not entry:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Unknown skill '{name}'. Use skills_list for owners or read the owner for its topics.",
            )
        filename, description = entry
        root = _skills_root().resolve()
        relative_path = Path("references", filename) if separator else Path(filename)
        path = (root / relative_path).resolve()
        if root not in path.parents or not path.is_file():
            raise HTTPException(status_code=500, detail=f"Skill resource missing: {canonical}")
        return {
            "name": canonical,
            "description": description,
            "content": path.read_text(encoding="utf-8"),
            "source": f"skills/{relative_path.as_posix()}",
            "exact": True,
        }
