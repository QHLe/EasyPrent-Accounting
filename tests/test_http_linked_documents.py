"""Linked document routes with a fake Paperless adapter."""

from __future__ import annotations

import base64
import sqlite3
import unittest

from tests.support import asgi_test_client, temporary_database


class FakePaperless:
    def __init__(self) -> None:
        self.uploads: list[bytes] = []
        self.queued_upload = False
        self.task_result: dict = {"upload_status": "paperless_queued"}
        self.task_lookups: list[str] = []
        self.during_lookup = None
        self.during_upload = None
        self.fail_upload_after: int | None = None

    def check_reachability(self, base_url: str, token: str) -> tuple[bool, str]:
        return True, "Paperless reachable"

    def upload_document(
        self, base_url: str, token: str, filename: str, content_type: str, content_blob: bytes
    ) -> dict:
        if self.during_upload:
            self.during_upload(len(self.uploads))
        self.uploads.append(content_blob)
        if self.fail_upload_after is not None and len(self.uploads) > self.fail_upload_after:
            return {
                "paperless_document_id": None, "paperless_task_id": None,
                "paperless_reference_url": None,
                "upload_status": "paperless_error", "upload_error": "upload failed",
            }
        if self.queued_upload:
            return {
                "paperless_document_id": None,
                "paperless_task_id": "task-uuid" if len(self.uploads) == 1 else f"task-uuid-{len(self.uploads)}",
                "paperless_reference_url": None,
                "upload_status": "paperless_queued", "upload_error": None,
            }
        return {
            "paperless_document_id": "7002", "paperless_task_id": None,
            "paperless_reference_url": base_url + "/documents/7002/details/",
            "upload_status": "paperless_uploaded", "upload_error": None,
        }

    def download_document(
        self, base_url: str, token: str, paperless_document_id: str, fallback_filename: str
    ) -> dict:
        return {
            "filename": fallback_filename, "content_type": "text/plain",
            "content_blob": b"document bytes",
        }

    def resolve_task(self, base_url: str, token: str, task_id: str) -> dict:
        self.task_lookups.append(task_id)
        if self.during_lookup:
            self.during_lookup()
        return self.task_result


class LinkedDocumentsHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(seeded=True))
        self.paperless = FakePaperless()
        self.client = asgi_test_client(self.database, paperless=self.paperless)
        configured = self.client.put("/api/v1/settings/paperless", json={
            "base_url": "https://paperless.example.test", "api_token": "test-token",
        })
        self.assertEqual(configured.status_code, 200, configured.text)

    def test_status_and_document_links_for_each_owner(self) -> None:
        status = self.client.get("/api/v1/paperless/status")
        self.assertEqual(status.status_code, 200, status.text)
        self.assertTrue(status.json()["reachable"])
        for owner in ("expenses", "tenants", "leases"):
            with self.subTest(owner=owner):
                path = f"/api/v1/{owner}/1/documents"
                created = self.client.post(path, json={
                    "documents": [{"paperless_document_id": "4711", "filename": "linked.pdf"}],
                })
                self.assertEqual(created.status_code, 201, created.text)
                document = created.json()["documents"][0]
                self.assertEqual(document["paperless_document_id"], "4711")
                document_id = document["id"]
                listed = self.client.get(path)
                self.assertEqual(listed.status_code, 200, listed.text)
                self.assertEqual(listed.json()["documents"][-1]["id"], document_id)
                downloaded = self.client.get(f"{path}/{document_id}/download")
                self.assertEqual(downloaded.status_code, 200, downloaded.text)
                self.assertEqual(downloaded.content, b"document bytes")
                self.assertIn("linked.pdf", downloaded.headers["content-disposition"])
                deleted = self.client.delete(f"{path}/{document_id}")
                self.assertEqual(deleted.status_code, 200, deleted.text)
                self.assertTrue(deleted.json()["deleted"])

    def test_browser_can_open_supported_document_types_inline(self) -> None:
        path = "/api/v1/expenses/1/documents"
        created = self.client.post(path, json={
            "documents": [{"paperless_document_id": "7002", "filename": "notes.txt"}],
        })
        self.assertEqual(created.status_code, 201, created.text)
        document_id = created.json()["documents"][0]["id"]

        opened = self.client.get(f"{path}/{document_id}/download")

        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(opened.content, b"document bytes")
        self.assertTrue(opened.headers["content-disposition"].startswith("inline;"))
        self.assertEqual(opened.headers["content-type"], "text/plain; charset=utf-8")

    def test_upload_and_invalid_owner_document_are_handled(self) -> None:
        path = "/api/v1/tenants/1/documents"
        uploaded = self.client.post(path, json={
            "documents": [{
                "filename": "passport.txt", "content_type": "text/plain",
                "content_base64": base64.b64encode(b"passport").decode("ascii"),
            }],
        })
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        self.assertEqual(self.paperless.uploads, [b"passport"])
        self.assertEqual(uploaded.json()["documents"][0]["upload_status"], "paperless_uploaded")
        missing = self.client.get("/api/v1/tenants/999/documents")
        self.assertEqual(missing.status_code, 422)
        self.assertEqual(missing.json()["error"]["code"], "invalid_value")

    def test_queued_upload_resolves_and_persists_before_download(self) -> None:
        self.paperless.queued_upload = True
        path = "/api/v1/tenants/1/documents"
        created = self.client.post(path, json={
            "documents": [{
                "filename": "contract.pdf",
                "content_type": "application/pdf",
                "content_base64": base64.b64encode(b"PDF").decode("ascii"),
            }],
        })
        self.assertEqual(created.status_code, 201, created.text)
        queued = created.json()["documents"][0]
        self.assertEqual(queued["upload_status"], "paperless_queued")
        self.assertIsNone(queued["paperless_document_id"])

        self.paperless.task_result = {
            "upload_status": "paperless_uploaded",
            "paperless_document_id": "7003",
            "paperless_reference_url": "https://paperless.example.test/documents/7003/details/",
            "upload_error": None,
        }
        listed = self.client.get(path)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["documents"][0]["paperless_document_id"], "7003")

        self.paperless.task_result = {"upload_status": "paperless_error", "upload_error": "late"}
        reloaded = self.client.get(path)
        self.assertEqual(reloaded.status_code, 200, reloaded.text)
        self.assertEqual(reloaded.json()["documents"][0]["paperless_document_id"], "7003")
        self.assertEqual(self.paperless.task_lookups, ["task-uuid"])

        opened = self.client.get(f'{path}/{queued["id"]}/download')
        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(opened.content, b"document bytes")


    def test_queued_task_lookup_is_bounded_and_rotates(self) -> None:
        self.paperless.queued_upload = True
        path = "/api/v1/tenants/1/documents"
        created = self.client.post(path, json={
            "documents": [{
                "filename": f"contract-{index}.pdf",
                "content_type": "application/pdf",
                "content_base64": base64.b64encode(b"PDF").decode("ascii"),
            } for index in range(5)],
        })
        self.assertEqual(created.status_code, 201, created.text)

        for _ in range(5):
            before = len(self.paperless.task_lookups)
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertLessEqual(len(self.paperless.task_lookups) - before, 1)

        self.assertEqual(set(self.paperless.task_lookups), {
            "task-uuid", "task-uuid-2", "task-uuid-3", "task-uuid-4", "task-uuid-5",
        })

    def test_upload_batch_does_not_hold_a_sqlite_transaction(self) -> None:
        path = "/api/v1/tenants/1/documents"
        concurrent_writes: list[bool] = []

        def write_during_second_upload(previous_uploads: int) -> None:
            if previous_uploads != 1:
                return
            connection = sqlite3.connect(self.database.path, timeout=0.1)
            try:
                connection.execute("UPDATE paperless_settings SET updated_at = updated_at")
                connection.commit()
                concurrent_writes.append(True)
            except sqlite3.OperationalError:
                concurrent_writes.append(False)
            finally:
                connection.close()

        self.paperless.during_upload = write_during_second_upload
        response = self.client.post(path, json={
            "documents": [{
                "filename": f"contract-{index}.pdf", "content_type": "application/pdf",
                "content_base64": base64.b64encode(b"PDF").decode("ascii"),
            } for index in range(2)],
        })

        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(concurrent_writes, [True])
        self.assertEqual(len(response.json()["documents"]), 2)

    def test_failed_second_upload_leaves_no_local_batch_rows(self) -> None:
        path = "/api/v1/tenants/1/documents"
        self.paperless.fail_upload_after = 1

        response = self.client.post(path, json={
            "documents": [{
                "filename": f"contract-{index}.pdf", "content_type": "application/pdf",
                "content_base64": base64.b64encode(b"PDF").decode("ascii"),
            } for index in range(2)],
        })

        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(len(self.paperless.uploads), 2)
        listed = self.client.get(path)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["documents"], [])

    def test_network_lookup_does_not_hold_a_sqlite_transaction(self) -> None:
        self.paperless.queued_upload = True
        path = "/api/v1/tenants/1/documents"
        created = self.client.post(path, json={
            "documents": [{
                "filename": "contract.pdf", "content_type": "application/pdf",
                "content_base64": base64.b64encode(b"PDF").decode("ascii"),
            }],
        })
        self.assertEqual(created.status_code, 201, created.text)
        concurrent_writes: list[bool] = []

        def write_from_another_connection() -> None:
            connection = sqlite3.connect(self.database.path, timeout=0.1)
            try:
                connection.execute("UPDATE paperless_settings SET updated_at = updated_at")
                connection.commit()
                concurrent_writes.append(True)
            except sqlite3.OperationalError:
                concurrent_writes.append(False)
            finally:
                connection.close()

        self.paperless.during_lookup = write_from_another_connection
        response = self.client.get(path)

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(concurrent_writes, [True])


if __name__ == "__main__":
    unittest.main()
