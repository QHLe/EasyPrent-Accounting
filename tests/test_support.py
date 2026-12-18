from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
import unittest
from unittest import mock

from easyprent_accounting.runtime_schema import prepare_database
from tests.support import (
    TemporaryDatabase,
    asgi_test_client,
    in_memory_database,
    running_server,
    temporary_database,
    temporary_legacy_database,
)


class TestSupportTests(unittest.TestCase):
    def test_seeded_in_memory_database_has_demo_data(self) -> None:
        connection = in_memory_database()
        self.addCleanup(connection.close)

        property_count = connection.execute("SELECT COUNT(*) FROM properties").fetchone()[0]

        self.assertGreater(property_count, 0)
        self.assertEqual(
            connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0],
            5,
        )
        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_temporary_database_is_seeded_without_mutating_environment(self) -> None:
        original_database_path = os.environ.get("EASYPRENT_DB_PATH")

        with temporary_database(seeded=True) as database:
            self.assertEqual(os.environ.get("EASYPRENT_DB_PATH"), original_database_path)
            self.assertTrue(database.path.exists())
            connection = database.connect()
            try:
                property_count = connection.execute("SELECT COUNT(*) FROM properties").fetchone()[0]
                self.assertEqual(
                    connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0],
                    5,
                )
            finally:
                connection.close()
            prepare_database(database.path)
            with asgi_test_client(database) as client:
                self.assertEqual(client.get("/api/v1/health").status_code, 200)

        self.assertGreater(property_count, 0)
        self.assertFalse(database.path.exists())
        self.assertEqual(os.environ.get("EASYPRENT_DB_PATH"), original_database_path)

    def test_seed_script_creates_demo_database_accepted_by_asgi_startup(self) -> None:
        script = Path(__file__).resolve().parents[1] / "scripts" / "seed_demo_data.py"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "demo.sqlite"
            result = subprocess.run(
                [sys.executable, str(script), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            prepare_database(path)
            with closing(sqlite3.connect(path)) as connection:
                self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            with asgi_test_client(TemporaryDatabase(path)) as client:
                response = client.get("/api/v1/assets")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["properties"][0]["name"], "Wohnpark Lindenhof")

    def test_asgi_test_client_rejects_legacy_database(self) -> None:
        with temporary_legacy_database() as database:
            before = database.path.read_bytes()
            with self.assertRaisesRegex(RuntimeError, "migrate --database"):
                asgi_test_client(database)
            self.assertEqual(database.path.read_bytes(), before)

    def test_running_asgi_server_serves_health_and_creates_current_database(self) -> None:
        with temporary_database(initialized=False) as database:
            with mock.patch.dict(os.environ, {"EASYPRENT_DB_PATH": str(database.path)}):
                with running_server("127.0.0.1", 0) as server:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{server.server_port}/api/v1/health"
                    ) as response:
                        self.assertEqual(response.status, 200)
                        self.assertEqual(json.load(response)["status"], "ok")
            with database.connect() as connection:
                self.assertEqual(
                    connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0],
                    5,
                )
