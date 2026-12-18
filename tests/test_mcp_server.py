"""Unit and integration tests for the EasyPrent Accounting MCP server."""

from __future__ import annotations

import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
import sys
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from easyprent_accounting import cli
from easyprent_accounting.asgi import create_asgi_app
from easyprent_accounting.config import AppConfig, SenderAddress
from easyprent_accounting.mcp_server import create_mcp_server, run_mcp_server
from tests.support import temporary_database, temporary_legacy_database


class McpServerDomainToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(seeded=True))
        self.config = AppConfig(
            db_path=self.database.path,
            project_root=self.database.path.parent,
            sender=SenderAddress(),
        )
        self.mcp = create_mcp_server(self.config)

    def _call_tool(self, name: str, arguments: dict | None = None) -> dict:
        result = asyncio.run(self.mcp.call_tool(name, arguments or {}))
        if isinstance(result, tuple):
            _blocks, structured = result
            return structured
        self.assertTrue(result, f"Empty tool response for {name}")
        return json.loads(result[0].text)

    def test_exposes_only_non_destructive_tools(self) -> None:
        tools = asyncio.run(self.mcp.list_tools())
        names = {tool.name for tool in tools}
        self.assertIn("get_dashboard_summary", names)
        self.assertIn("list_assets", names)
        self.assertIn("create_cost_booking", names)
        self.assertIn("get_yearly_costs", names)
        self.assertIn("calculate_settlement", names)
        self.assertIn("create_depreciation_asset", names)

        forbidden_prefixes = ("delete_", "archive_", "restore_", "import_")
        for tool in tools:
            self.assertFalse(
                tool.name.startswith(forbidden_prefixes),
                f"Destructive tool should not be exposed: {tool.name}",
            )
            self.assertIsNotNone(tool.annotations, f"Missing annotations on {tool.name}")
            assert tool.annotations is not None
            self.assertFalse(tool.annotations.destructiveHint, f"{tool.name} marked destructive")

    def test_read_tools_and_resources_on_seeded_database(self) -> None:
        summary = self._call_tool("get_dashboard_summary")
        self.assertGreaterEqual(summary["summary"]["properties"], 1)

        assets = self._call_tool("list_assets")
        self.assertGreaterEqual(len(assets["properties"]), 1)
        property_id = assets["properties"][0]["id"]

        tenancy = self._call_tool("list_tenancy")
        self.assertGreaterEqual(len(tenancy["leases"]), 1)

        metering = self._call_tool("list_metering")
        self.assertIn("meters", metering)

        expenses = self._call_tool("list_expenses")
        self.assertIn("expenses", expenses)

        development = self._call_tool("get_expense_development", {"year": 2026})
        self.assertEqual(development["year"], 2026)

        settlement = self._call_tool(
            "calculate_settlement",
            {
                "property_id": property_id,
                "period_start": "2026-01-01",
                "period_end": "2026-12-31",
            },
        )
        self.assertEqual(settlement["property_id"], property_id)

        run_lookup = self._call_tool("find_settlement_run", {"property_id": property_id, "year": 2026})
        self.assertIn("id", run_lookup)

        app_settings = self._call_tool("get_application_settings")
        self.assertIn("show_delete_actions", app_settings)

        resources = asyncio.run(self.mcp.list_resources())
        uris = {str(resource.uri) for resource in resources}
        self.assertIn("easyprent://dashboard/summary", uris)
        self.assertIn("easyprent://assets", uris)
        self.assertIn("easyprent://tenancy", uris)
        self.assertIn("easyprent://expenses", uris)
        self.assertIn("easyprent://depreciation/assets", uris)

        resource_contents = asyncio.run(self.mcp.read_resource("easyprent://dashboard/summary"))
        parsed_resource = json.loads(resource_contents[0].content)
        self.assertEqual(parsed_resource["summary"], summary["summary"])

    def test_create_and_update_workflows_persist_across_domains(self) -> None:
        org = self._call_tool(
            "create_organization",
            {"name": "MCP Vermietung", "organization_type": "private"},
        )
        prop = self._call_tool(
            "create_property",
            {
                "organization_id": org["id"],
                "name": "Gartenhaus",
                "street": "Parkweg 1",
                "city": "Berlin",
                "postal_code": "10115",
            },
        )
        updated_prop = self._call_tool(
            "update_property",
            {
                "property_id": prop["id"],
                "organization_id": org["id"],
                "name": "Gartenhaus Nord",
                "street": "Parkweg 1",
                "city": "Berlin",
                "postal_code": "10115",
            },
        )
        self.assertEqual(updated_prop["name"], "Gartenhaus Nord")

        building = self._call_tool(
            "create_building",
            {
                "property_id": prop["id"],
                "name": "Haus A",
                "street": "Parkweg 1",
                "city": "Berlin",
                "postal_code": "10115",
                "year_built": 1998,
            },
        )
        unit = self._call_tool(
            "create_unit",
            {
                "building_id": building["id"],
                "label": "WE 1",
                "area_sqm": "65.5",
                "mea_percent": "100",
                "room_count": 2,
            },
        )
        room = self._call_tool(
            "create_room",
            {"unit_id": unit["id"], "label": "Zimmer 1", "area_sqm": "20.0"},
        )
        self.assertEqual(room["unit_id"], unit["id"])

        tenant = self._call_tool(
            "create_tenant",
            {"full_name": "Erika Musterfrau", "email": "erika@example.org"},
        )
        lease = self._call_tool(
            "create_lease",
            {
                "tenant_id": tenant["id"],
                "unit_id": unit["id"],
                "rent_cold": "850.00",
                "additional_charges_advance": "180.00",
                "occupant_count": 1,
                "start_date": "2026-01-01",
            },
        )
        self.assertEqual(lease["tenant_id"], tenant["id"])

        meter = self._call_tool(
            "create_meter",
            {
                "object_type": "unit",
                "object_id": unit["id"],
                "label": "Kaltwasser WE 1",
                "unit": "m3",
                "meter_type": "water",
            },
        )
        self._call_tool(
            "create_meter_reading",
            {"meter_id": meter["id"], "reading_date": "2026-01-01", "reading_value": "100"},
        )
        self._call_tool(
            "create_meter_reading",
            {"meter_id": meter["id"], "reading_date": "2026-07-01", "reading_value": "130"},
        )
        consumption = self._call_tool(
            "get_meter_consumption",
            {"meter_id": meter["id"], "start": "2026-01-01", "end": "2026-06-30"},
        )
        self.assertEqual(consumption["quantity"], "30")

        expense = self._call_tool(
            "create_expense",
            {
                "object_type": "property",
                "object_id": prop["id"],
                "expense_category": "Wasser",
                "allocation_method": "area",
                "charge_type": "one_time",
                "amount": "240.00",
                "period_start": "2026-01-01",
                "period_end": "2026-12-31",
            },
        )
        with closing(self.database.connect()) as conn:
            conn.execute("UPDATE expense_items SET booking_date = NULL WHERE id = ?", (expense["id"],))
            conn.commit()
        completed = self._call_tool(
            "complete_invoice_booking_date",
            {"expense_id": expense["id"], "booking_date": "2026-05-10"},
        )
        self.assertEqual(completed["booking_date"], "2026-05-10")

        booking = self._call_tool(
            "create_cost_booking",
            {
                "object_type": "unit",
                "object_id": unit["id"],
                "label": "Reparatur Wasserhahn",
                "booking_date": "2026-04-15",
                "amount": "150.00",
                "is_recoverable": False,
            },
        )
        updated_booking = self._call_tool(
            "update_cost_booking",
            {
                "booking_id": booking["id"],
                "object_type": "unit",
                "object_id": unit["id"],
                "label": "Reparatur Wasserhahn Bad",
                "booking_date": "2026-04-15",
                "amount": "175.50",
                "is_recoverable": False,
            },
        )
        self.assertEqual(updated_booking["amount"], "175.50")

        afa = self._call_tool(
            "create_depreciation_asset",
            {
                "object_type": "unit",
                "object_id": unit["id"],
                "asset_name": "Einbaukueche",
                "acquisition_cost": "6000.00",
                "building_share_percent": "100",
                "useful_life_years": 5,
                "placed_in_service": "2026-06-15",
            },
        )
        self.assertEqual(afa["object_type"], "unit")

        yearly = self._call_tool(
            "get_yearly_costs",
            {"year": 2026, "object_type": "property", "object_id": prop["id"]},
        )
        self.assertEqual(yearly["recoverable_total"], "240.00")
        self.assertEqual(yearly["non_recoverable_total"], "175.50")
        self.assertEqual(yearly["depreciation_total"], "700.00")

        schedule = self._call_tool("get_depreciation_schedule", {"year": 2026})
        matching = [row for row in schedule["rows"] if row["id"] == afa["id"]]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["yearly_depreciation"], "700.00")

        docs = self._call_tool(
            "list_linked_documents",
            {"owner_type": "expense", "owner_id": expense["id"]},
        )
        self.assertEqual(docs["documents"], [])


class McpHttpAndCliIntegrationTests(unittest.TestCase):
    def test_streamable_http_endpoint_in_fastapi_handles_json_mcp_session_without_sse(self) -> None:
        database = self.enterContext(temporary_database(seeded=True))
        config = AppConfig(
            db_path=database.path,
            project_root=database.path.parent,
            sender=SenderAddress(),
        )
        app = create_asgi_app(config)
        headers = {"Accept": "application/json"}

        with TestClient(app) as client:
            init_resp = client.post(
                "/mcp",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "test-client", "version": "1.0"},
                    },
                },
            )
            self.assertEqual(init_resp.status_code, 200)
            self.assertTrue(init_resp.headers["content-type"].startswith("application/json"))
            session_id = init_resp.headers.get("mcp-session-id")
            self.assertTrue(session_id)
            init_payload = init_resp.json()
            self.assertEqual(init_payload["result"]["serverInfo"]["name"], "easyprent-accounting")

            session_headers = {**headers, "mcp-session-id": session_id}
            notify_resp = client.post(
                "/mcp",
                headers=session_headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )
            self.assertIn(notify_resp.status_code, (200, 202))

            call_resp = client.post(
                "/mcp",
                headers=session_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "get_dashboard_summary", "arguments": {}},
                },
            )
            self.assertEqual(call_resp.status_code, 200)
            self.assertTrue(call_resp.headers["content-type"].startswith("application/json"))
            call_payload = call_resp.json()
            self.assertFalse(call_payload["result"].get("isError", False))
            structured = call_payload["result"]["structuredContent"]
            self.assertGreaterEqual(structured["summary"]["properties"], 1)

            # SSE GET streams are explicitly disabled on /mcp.
            sse_get = client.get(
                "/mcp",
                headers={"Accept": "text/event-stream", "mcp-session-id": session_id},
            )
            self.assertEqual(sse_get.status_code, 405)
            self.assertEqual(sse_get.headers.get("allow"), "POST, DELETE")

            # OpenAPI schema must remain unaffected by the mounted MCP route.
            openapi = client.get("/openapi.json").json()
            self.assertNotIn("/mcp", openapi["paths"])

    def test_streamable_http_endpoint_enforces_configured_mcp_api_key(self) -> None:
        database = self.enterContext(temporary_database(seeded=True))
        config = AppConfig(
            db_path=database.path,
            project_root=database.path.parent,
            sender=SenderAddress(),
        )
        app = create_asgi_app(config)
        base_headers = {"Accept": "application/json"}
        init_body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "auth-test", "version": "1.0"},
            },
        }

        with TestClient(app) as client:
            created = client.post("/api/v1/settings/mcp/api-key")
            self.assertEqual(created.status_code, 201, created.text)
            api_key = created.json()["api_key"]

            missing_auth = client.post("/mcp", headers=base_headers, json=init_body)
            self.assertEqual(missing_auth.status_code, 401)
            self.assertEqual(missing_auth.json()["error"]["code"], "unauthorized")

            wrong_auth = client.post(
                "/mcp",
                headers={**base_headers, "Authorization": "Bearer ep_mcp_wrong"},
                json=init_body,
            )
            self.assertEqual(wrong_auth.status_code, 401)

            bearer_ok = client.post(
                "/mcp",
                headers={**base_headers, "Authorization": f"Bearer {api_key}"},
                json=init_body,
            )
            self.assertEqual(bearer_ok.status_code, 200)

            x_api_key_ok = client.post(
                "/mcp",
                headers={**base_headers, "X-API-Key": api_key},
                json=init_body,
            )
            self.assertEqual(x_api_key_ok.status_code, 200)

            rotated = client.post("/api/v1/settings/mcp/api-key")
            self.assertEqual(rotated.status_code, 201)
            new_key = rotated.json()["api_key"]
            self.assertNotEqual(new_key, api_key)

            old_key_rejected = client.post(
                "/mcp",
                headers={**base_headers, "Authorization": f"Bearer {api_key}"},
                json=init_body,
            )
            self.assertEqual(old_key_rejected.status_code, 401)

            revoked = client.delete("/api/v1/settings/mcp/api-key")
            self.assertEqual(revoked.status_code, 200)
            open_again = client.post("/mcp", headers=base_headers, json=init_body)
            self.assertEqual(open_again.status_code, 200)

    def test_cli_mcp_subcommand_routes_arguments_to_runner(self) -> None:
        database = self.enterContext(temporary_database())
        with mock.patch.object(cli, "run_mcp_server", return_value=0) as run_mock:
            exit_code = cli.main(
                [
                    "mcp",
                    "--database",
                    str(database.path),
                    "--transport",
                    "streamable-http",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8099",
                ]
            )
        self.assertEqual(exit_code, 0)
        run_mock.assert_called_once()
        passed_config = run_mock.call_args.args[0]
        self.assertEqual(passed_config.db_path, database.path.resolve())
        self.assertEqual(run_mock.call_args.kwargs["transport"], "streamable-http")
        self.assertEqual(run_mock.call_args.kwargs["host"], "127.0.0.1")
        self.assertEqual(run_mock.call_args.kwargs["port"], 8099)

    def test_run_mcp_server_rejects_legacy_db_on_stderr_without_polluting_stdout(self) -> None:
        database = self.enterContext(temporary_legacy_database())
        config = AppConfig(db_path=database.path, project_root=database.path.parent)
        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = run_mcp_server(config, transport="stdio")

        self.assertEqual(exit_code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("migrate --database", stderr.getvalue())

    def test_stdio_transport_subprocess_smoke(self) -> None:
        database = self.enterContext(temporary_database(seeded=True))
        env = os.environ.copy()
        env["EASYPRENT_DB_PATH"] = str(database.path)

        async def exercise_stdio() -> None:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "easyprent_accounting.cli", "mcp"],
                env=env,
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    init = await session.initialize()
                    self.assertEqual(init.serverInfo.name, "easyprent-accounting")

                    tools = await session.list_tools()
                    self.assertIn("get_dashboard_summary", {tool.name for tool in tools.tools})

                    result = await session.call_tool("get_dashboard_summary", {})
                    self.assertFalse(result.isError)
                    self.assertIsNotNone(result.structuredContent)
                    assert result.structuredContent is not None
                    self.assertGreaterEqual(result.structuredContent["summary"]["properties"], 1)

        asyncio.run(asyncio.wait_for(exercise_stdio(), timeout=10))


if __name__ == "__main__":
    unittest.main()
