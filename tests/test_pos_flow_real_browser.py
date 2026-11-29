"""Real (non-mocked) CDP integration test for CdpBrowserService.run_pos_flow.

This test serves a tiny local fixture site that mimics the DOM shape of a
real POS OWL flow (login -> config select -> new session -> product tile ->
payment button -> payment method -> validate -> receipt) and points
run_pos_flow's base_url at it, so the exact CDP calls in
browser_cdp_service.py run for real.

CI provides a dedicated headless Chrome. Local runs skip these tests unless
ODOO_AGENT_CDP_URL points at a running Chrome DevTools endpoint.
"""
from __future__ import annotations

import asyncio
import http.server
import os
import threading
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "fake_pos_site"


def _cdp_available() -> bool:
    return bool(os.environ.get("ODOO_AGENT_CDP_URL"))


@pytest.fixture(scope="module")
def fake_pos_server():
    """Serve tests/fixtures/fake_pos_site on a background thread for the module's lifetime."""
    class FixtureHandler(http.server.SimpleHTTPRequestHandler):
        routes = {
            "/web/login": "/login.html",
            "/odoo/point-of-sale": "/pos_backend.html",
            "/pos/ui": "/pos_ui.html",
        }

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(FIXTURE_DIR), **kwargs)

        def do_GET(self):
            self.path = self.routes.get(self.path, self.path)
            super().do_GET()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.mark.skipif(not _cdp_available(), reason="ODOO_AGENT_CDP_URL is not configured")
def test_run_pos_flow_happy_path_real_browser(fake_pos_server):
    """Drives the real run_pos_flow against a fixture site that mimics an
    Odoo POS OWL session end-to-end. Fails if any selector/click in
    browser_cdp_service.py stops matching the DOM shape it expects.
    """
    from odoo_agent_server.services.browser_cdp_service import CdpBrowserService
    from odoo_agent_server.schemas import PosFlowCheckRequest

    request = PosFlowCheckRequest(
        base_url=fake_pos_server,
        login="admin",
        password="admin",
        pos_config_name="Main Register",
        screenshot_prefix="test_pos_flow_happy",
        timeout_seconds=15,
    )

    result = asyncio.run(CdpBrowserService().run_pos_flow(request))

    step_names = [s.step for s in result.steps]
    assert "login" in step_names
    assert "open_pos_backend" in step_names
    assert "open_pos_session" in step_names
    assert "click_product" in step_names
    assert "open_payment_screen" in step_names
    assert "validate_order" in step_names

    click_product_step = next(s for s in result.steps if s.step == "click_product")
    assert click_product_step.status == "ok", f"click_product failed: {click_product_step.error}"

    payment_step = next(s for s in result.steps if s.step == "open_payment_screen")
    assert payment_step.status == "ok", f"open_payment_screen failed: {payment_step.error}"

    validate_step = next(s for s in result.steps if s.step == "validate_order")
    assert validate_step.status == "ok", f"validate_order failed: {validate_step.error}"

    assert result.status == "ok"


@pytest.mark.skipif(not _cdp_available(), reason="ODOO_AGENT_CDP_URL is not configured")
def test_run_pos_flow_reports_failure_when_product_tile_missing(fake_pos_server):
    """A missing requested product fails after the working POS catalog loads."""
    from odoo_agent_server.services.browser_cdp_service import CdpBrowserService
    from odoo_agent_server.schemas import PosFlowCheckRequest

    request = PosFlowCheckRequest(
        base_url=fake_pos_server,
        login="admin",
        password="admin",
        pos_config_name="Main Register",
        product_name="Nonexistent Product XYZ",
        screenshot_prefix="test_pos_flow_broken",
        timeout_seconds=15,
    )

    result = asyncio.run(CdpBrowserService().run_pos_flow(request))

    steps = {step.step: step.status for step in result.steps}
    assert [steps[name] for name in ("login", "open_pos_backend", "open_pos_session")] == ["ok"] * 3
    assert any("product catalog loaded" in message for message in result.console_all)
    click_product_step = next(s for s in result.steps if s.step == "click_product")
    assert click_product_step.status == "failed"
    assert click_product_step.error
    assert result.status == "failed"
