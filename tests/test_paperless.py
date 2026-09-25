from __future__ import annotations

import unittest

from easyprent_accounting.integrations.paperless import UrllibPaperlessAdapter


class _Response:
    def __init__(self, *, status: int = 200, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.body = body
        self.headers = headers or {}

    def read(self) -> bytes:
        return self.body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class PaperlessAdapterTests(unittest.TestCase):
    def test_status_checks_document_types_with_token_and_short_timeout(self) -> None:
        requests: list[tuple[object, int]] = []

        def open_url(request, timeout):
            requests.append((request, timeout))
            return _Response()

        adapter = UrllibPaperlessAdapter(opener=open_url)

        self.assertEqual(
            adapter.check_reachability("https://paperless.example.org/", "secret"),
            (True, "Paperless Server erreichbar."),
        )
        request, timeout = requests[0]
        self.assertEqual(request.full_url, "https://paperless.example.org/api/document_types/?page_size=1")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("Authorization"), "Token secret")
        self.assertEqual(request.get_header("Accept"), "application/json")
        self.assertEqual(timeout, 5)

    def test_upload_sends_multipart_content_and_returns_document_reference(self) -> None:
        requests: list[tuple[object, int]] = []

        def open_url(request, timeout):
            requests.append((request, timeout))
            return _Response(body=b'{"document_id": 7002}')

        adapter = UrllibPaperlessAdapter(opener=open_url)

        self.assertEqual(
            adapter.upload_document(
                "https://paperless.example.org/", "secret", 'invoice".pdf', "application/pdf", b"PDF contents"
            ),
            {
                "upload_status": "paperless_uploaded",
                "paperless_document_id": "7002",
                "paperless_task_id": None,
                "paperless_reference_url": "https://paperless.example.org/documents/7002/details/",
                "upload_error": None,
            },
        )
        request, timeout = requests[0]
        self.assertEqual(request.full_url, "https://paperless.example.org/api/documents/post_document/")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Token secret")
        self.assertEqual(request.get_header("Accept"), "application/json")
        self.assertIn("multipart/form-data; boundary=", request.get_header("Content-type"))
        self.assertIn(b'name="document"; filename="invoice_.pdf"', request.data)
        self.assertIn(b"Content-Type: application/pdf", request.data)
        self.assertIn(b"PDF contents", request.data)
        self.assertEqual(timeout, 15)

    def test_upload_task_is_resolved_to_document_id_without_using_task_record_id(self) -> None:
        requests: list[tuple[object, int]] = []

        def open_url(request, timeout):
            requests.append((request, timeout))
            if request.get_method() == "POST":
                return _Response(body=b'"task-uuid"')
            return _Response(body=(
                b'[{"id":458,"task_id":"task-uuid","status":"SUCCESS",'
                b'"related_document":"7002"}]'
            ))

        adapter = UrllibPaperlessAdapter(opener=open_url)
        uploaded = adapter.upload_document(
            "https://paperless.example.org/", "secret", "invoice.pdf", "application/pdf", b"PDF"
        )
        self.assertEqual(uploaded["upload_status"], "paperless_queued")
        self.assertEqual(uploaded["paperless_task_id"], "task-uuid")
        self.assertIsNone(uploaded["paperless_document_id"])

        resolved = adapter.resolve_task("https://paperless.example.org/", "secret", "task-uuid")

        self.assertEqual(resolved["upload_status"], "paperless_uploaded")
        self.assertEqual(resolved["paperless_document_id"], "7002")
        self.assertEqual(
            resolved["paperless_reference_url"],
            "https://paperless.example.org/documents/7002/details/",
        )
        request, timeout = requests[-1]
        self.assertEqual(request.full_url, "https://paperless.example.org/api/tasks/?task_id=task-uuid")
        self.assertEqual(request.get_header("Authorization"), "Token secret")
        self.assertEqual(timeout, 5)

    def test_upload_without_document_or_task_id_reports_error(self) -> None:
        def open_url(request, timeout):
            return _Response(body=b'{}')

        result = UrllibPaperlessAdapter(opener=open_url).upload_document(
            "https://paperless.example.org", "secret", "invoice.pdf", "application/pdf", b"PDF"
        )

        self.assertEqual(result["upload_status"], "paperless_error")
        self.assertIn("task", result["upload_error"].lower())

    def test_task_poll_handles_pending_failure_and_paginated_success(self) -> None:
        bodies = [
            b'[]',
            b'[{"task_id":"task-uuid","status":"FAILURE","result":"OCR failed"}]',
            b'{"results":[{"id":458,"task_id":"task-uuid","status":"SUCCESS",'
            b'"result_data":{"document_id":7003}}]}',
        ]

        def open_url(_request, timeout):
            return _Response(body=bodies.pop(0))

        adapter = UrllibPaperlessAdapter(opener=open_url)
        pending = adapter.resolve_task("https://paperless.example.org", "secret", "task-uuid")
        failed = adapter.resolve_task("https://paperless.example.org", "secret", "task-uuid")
        succeeded = adapter.resolve_task("https://paperless.example.org", "secret", "task-uuid")

        self.assertEqual(pending["upload_status"], "paperless_queued")
        self.assertEqual(failed["upload_status"], "paperless_error")
        self.assertIn("OCR failed", failed["upload_error"])
        self.assertEqual(succeeded["paperless_document_id"], "7003")


if __name__ == "__main__":
    unittest.main()
