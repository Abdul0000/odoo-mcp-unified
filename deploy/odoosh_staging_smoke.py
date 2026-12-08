"""Verify the deployed Odoo.sh source and run one addon's native test upgrade."""

import json
import os
import re

from odoo_agent_server.services.client_resolver_service import ClientResolverService
from odoo_agent_server.services.module_test_service import ModuleTestService
from odoo_agent_server.services.odoosh_service import OdooShService


def run(client_name: str, database: str, module: str, expected_sha: str) -> dict:
    if not client_name or not database or not re.fullmatch(r"[a-zA-Z0-9_]+", module):
        raise ValueError("Set a staging client, disposable database, and addon technical name.")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_sha):
        raise ValueError("Set the full SHA expected on the Odoo.sh checkout.")

    client = ClientResolverService().resolve_client(client_name=client_name, require_complete=False)
    if (client is None or client.environment != "test" or
            (client.odoosh_db_name or client.odoo_db) != database or not client.odoosh_ssh_host):
        raise ValueError("Select a configured Odoo.sh test client on the named disposable database.")

    odoo = OdooShService(client)
    deployed = odoo.deployed_sha()
    if deployed.exit_code or deployed.stdout.strip() != expected_sha:
        raise ValueError("Odoo.sh source did not match the expected SHA before the upgrade.")

    result = odoo.run_module_tests(module, [f"/{module}"])
    summary = ModuleTestService.native_test_summary(result.stdout, result.stderr)
    if result.exit_code or not summary or not summary["tests"] or summary["failed"] or summary["errors"]:
        raise ValueError("Odoo.sh addon upgrade and native tests did not pass with a nonzero test count.")

    deployed = odoo.deployed_sha()
    if deployed.exit_code or deployed.stdout.strip() != expected_sha:
        raise ValueError("Odoo.sh source changed during the upgrade.")
    return {"expected_sha": expected_sha, "addon": module, "native_tests": summary, "status": "passed"}


if __name__ == "__main__":
    try:
        print(json.dumps(run(
            os.environ.get("STAGING_CLIENT", ""),
            os.environ.get("STAGING_DATABASE", ""),
            os.environ.get("STAGING_ADDON", ""),
            os.environ.get("STAGING_EXPECTED_SHA", ""),
        )))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
