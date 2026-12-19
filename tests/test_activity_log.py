"""Unit and HTTP integration tests for database activity log history."""

from __future__ import annotations

import unittest

from easyprent_accounting.activity_log import ActivityLog, parse_history_limit
from tests.support import asgi_test_client, in_memory_database, temporary_database


class ActivityLogUnitTests(unittest.TestCase):
    def test_parse_history_limit_supports_negative_positive_and_empty(self) -> None:
        self.assertIsNone(parse_history_limit(None))
        self.assertIsNone(parse_history_limit(""))
        self.assertIsNone(parse_history_limit("   "))
        self.assertEqual(parse_history_limit(-5), 5)
        self.assertEqual(parse_history_limit("-5"), 5)
        self.assertEqual(parse_history_limit(5), 5)
        self.assertEqual(parse_history_limit("5"), 5)
        with self.assertRaises(ValueError):
            parse_history_limit(0)
        with self.assertRaises(ValueError):
            parse_history_limit("0")
        with self.assertRaises(ValueError):
            parse_history_limit("abc")
        with self.assertRaises(ValueError):
            parse_history_limit(True)

    def test_records_sanitized_entries_and_returns_latest_first(self) -> None:
        conn = in_memory_database(seeded=False)
        self.addCleanup(conn.close)
        log = ActivityLog(conn)

        for idx in range(1, 8):
            log.record(
                source="mcp",
                action="create_tenant",
                entity_type="tenant",
                entity_id=idx,
                summary=f"Mieter #{idx} erstellt",
                details={"name": f"Mieter {idx}", "password": "secret", "api_key": "ep_mcp_xxx"},
                occurred_at=f"2026-12-19T10:00:0{idx}+00:00",
            )
        conn.commit()

        all_entries = log.list_entries()
        self.assertEqual(all_entries["total_count"], 7)
        self.assertEqual(all_entries["returned_count"], 7)
        self.assertIsNone(all_entries["limit"])
        self.assertEqual([e["entity_id"] for e in all_entries["entries"]], ["7", "6", "5", "4", "3", "2", "1"])
        self.assertEqual(all_entries["entries"][0]["details"], {"name": "Mieter 7"})

        last_five = log.list_entries(-5)
        self.assertEqual(last_five["total_count"], 7)
        self.assertEqual(last_five["returned_count"], 5)
        self.assertEqual(last_five["limit"], -5)
        self.assertEqual([e["entity_id"] for e in last_five["entries"]], ["7", "6", "5", "4", "3"])


class ActivityLogHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(seeded=True))
        self.client = asgi_test_client(self.database)

    def test_logs_only_successful_database_write_actions_and_supports_negative_limit(self) -> None:
        # Pure read requests must not add any activity log entries.
        self.assertEqual(self.client.get("/api/v1/assets").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/dashboard/summary").status_code, 200)
        empty = self.client.get("/api/v1/activity-log")
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["entries"], [])

        # Failed write request must roll back and not be logged.
        failed = self.client.post("/api/v1/tenants", json={"full_name": ""})
        self.assertEqual(failed.status_code, 422)
        self.assertEqual(self.client.get("/api/v1/activity-log").json()["total_count"], 0)

        # Create 6 tenants + generate MCP key = 7 successful DB write actions.
        for idx in range(1, 7):
            resp = self.client.post("/api/v1/tenants", json={"full_name": f"Mieter {idx}"})
            self.assertEqual(resp.status_code, 201, resp.text)
        key_resp = self.client.post("/api/v1/settings/mcp/api-key")
        self.assertEqual(key_resp.status_code, 201, key_resp.text)
        api_key = key_resp.json()["api_key"]

        # Without limit -> all 7 entries; secret API key must never appear in logs.
        all_resp = self.client.get("/api/v1/activity-log")
        self.assertEqual(all_resp.status_code, 200, all_resp.text)
        all_data = all_resp.json()
        self.assertEqual(all_data["total_count"], 7)
        self.assertEqual(all_data["returned_count"], 7)
        self.assertIsNone(all_data["limit"])
        self.assertEqual(all_data["entries"][0]["action"], "generate_mcp_api_key")
        self.assertEqual(all_data["entries"][0]["source"], "http")
        self.assertNotIn(api_key, all_resp.text)

        # With limit=-5 -> last 5 entries.
        last5_resp = self.client.get("/api/v1/activity-log", params={"limit": "-5"})
        self.assertEqual(last5_resp.status_code, 200, last5_resp.text)
        last5 = last5_resp.json()
        self.assertEqual(last5["total_count"], 7)
        self.assertEqual(last5["returned_count"], 5)
        self.assertEqual(last5["limit"], -5)

        # Invalid limit=0 returns 422 error envelope.
        invalid = self.client.get("/api/v1/activity-log", params={"limit": "0"})
        self.assertEqual(invalid.status_code, 422)


if __name__ == "__main__":
    unittest.main()
