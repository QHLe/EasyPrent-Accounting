"""Settlement document downloads through the public HTTP routes."""

from __future__ import annotations

from io import BytesIO
import unittest
from zipfile import ZipFile

from easyprent_accounting.settlement_runs import create_or_open_settlement_run
from tests.test_pdf_document import _extract_pdf_stream_text
from tests.support import asgi_test_client, temporary_database


class SettlementDocumentHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(seeded=True))
        self.client = asgi_test_client(self.database)

    def test_period_pdf_is_a_named_attachment(self) -> None:
        response = self.client.get(
            "/api/v1/settlements/document.pdf",
            params={
                "property_id": 1,
                "lease_id": 1,
                "period_start": "2025-01-01",
                "period_end": "2025-12-31",
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn("Nebenkostenabrechnung-Anna-Schulz-2025.pdf", response.headers["content-disposition"])

    def test_period_ods_contains_the_selected_lease_and_period(self) -> None:
        response = self.client.get(
            "/api/v1/settlements/document.ods",
            params={
                "property_id": 1,
                "lease_id": 1,
                "period_start": "2025-01-01",
                "period_end": "2025-12-31",
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.headers["content-type"],
            "application/vnd.oasis.opendocument.spreadsheet",
        )
        self.assertIn("Nebenkostenabrechnung-Anna-Schulz-2025.ods", response.headers["content-disposition"])
        with ZipFile(BytesIO(response.content)) as archive:
            self.assertIsNone(archive.testzip())
            content = archive.read("content.xml").decode("utf-8")
        self.assertIn("Anna Schulz", content)
        self.assertIn("01.01.2025 – 31.12.2025", content)
        self.assertNotIn("Nachzahlung", content)
        self.assertNotIn("Guthaben", content)

    def test_run_ods_uses_the_saved_run_period(self) -> None:
        connection = self.database.connect(rows=True)
        try:
            with connection:
                run, _ = create_or_open_settlement_run(
                    connection, {"property_id": 1, "year": 2025}
                )
        finally:
            connection.close()

        response = self.client.get(
            f"/api/v1/settlement-runs/{run['id']}/leases/1/document.ods"
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.headers["content-type"],
            "application/vnd.oasis.opendocument.spreadsheet",
        )
        self.assertIn("attachment", response.headers["content-disposition"])
        with ZipFile(BytesIO(response.content)) as archive:
            content = archive.read("content.xml").decode("utf-8")
        self.assertIn("Anna Schulz", content)
        self.assertIn("01.01.2025 – 31.12.2025", content)

    def test_run_pdf_and_ods_use_only_considered_payments(self) -> None:
        run = self.client.post(
            "/api/v1/settlement-runs", json={"property_id": 1, "year": 2025}
        ).json()
        connection = self.database.connect()
        try:
            with connection:
                for guid, amount in (("considered", "-75.05"), ("open", "-100.00")):
                    connection.execute(
                        """INSERT INTO gnucash_payments
                        (split_guid, transaction_guid, tenant_id, lease_id, account_guid,
                         booking_date, amount, description, imported_at)
                        VALUES (?, ?, 1, 1, 'nk-1', '2025-01-05', ?, ?, '2025-01-06')""",
                        (guid, guid, amount, guid),
                    )
        finally:
            connection.close()
        assignment = self.client.post(
            f"/api/v1/settlement-runs/{run['id']}/payments/considered/consider"
        )
        self.assertEqual(assignment.status_code, 200, assignment.text)

        path = f"/api/v1/settlement-runs/{run['id']}/leases/1/document"
        pdf = self.client.get(f"{path}.pdf")
        ods = self.client.get(f"{path}.ods")

        self.assertEqual(pdf.status_code, 200, pdf.text)
        self.assertEqual(ods.status_code, 200, ods.text)
        pdf_text = _extract_pdf_stream_text(pdf.content)
        with ZipFile(BytesIO(ods.content)) as archive:
            ods_text = archive.read("content.xml").decode("utf-8")
        pdf_payment_section = pdf_text.split("Geleistete Vorauszahlungen", 1)[1]
        ods_payment_section = ods_text.split("<text:p>Geleistete Vorauszahlungen</text:p>", 1)[1]
        for payment_section in (pdf_payment_section, ods_payment_section):
            self.assertIn("75,05", payment_section)
            self.assertNotIn("100,00 €", payment_section)

    def test_document_routes_validate_ids_dates_and_missing_runs(self) -> None:
        malformed: tuple[tuple[str, dict[str, str | int]], ...] = (
            ("/api/v1/settlements/document.pdf", {"property_id": "no", "lease_id": 1,
                "period_start": "2025-01-01", "period_end": "2025-12-31"}),
            ("/api/v1/settlements/document.ods", {"property_id": 1, "lease_id": 0,
                "period_start": "2025-01-01", "period_end": "2025-12-31"}),
            ("/api/v1/settlements/document.pdf", {"property_id": 1, "lease_id": 1,
                "period_start": "not-a-date", "period_end": "2025-12-31"}),
            ("/api/v1/settlement-runs/unknown/leases/0/document.pdf", {}),
            ("/api/v1/settlement-runs/unknown/leases/0/document.ods", {}),
        )
        for path, params in malformed:
            with self.subTest(path=path, params=params):
                response = self.client.get(path, params=params)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["error"]["code"], "invalid_request")

        for extension in ("pdf", "ods"):
            with self.subTest(extension=extension):
                missing = self.client.get(
                    f"/api/v1/settlement-runs/unknown/leases/1/document.{extension}"
                )
                self.assertEqual(missing.status_code, 422, missing.text)
                self.assertEqual(missing.json()["error"]["code"], "invalid_value")

    def test_period_documents_require_one_settlement_target(self) -> None:
        for extension in ("pdf", "ods"):
            with self.subTest(extension=extension):
                response = self.client.get(
                    f"/api/v1/settlements/document.{extension}",
                    params={
                        "property_id": 1,
                        "unit_id": 1,
                        "lease_id": 1,
                        "period_start": "2025-01-01",
                        "period_end": "2025-12-31",
                    },
                )
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["error"]["code"], "invalid_value")
                self.assertIn("exactly one property or standalone unit", response.json()["error"]["reason"])

    def test_openapi_describes_binary_downloads(self) -> None:
        paths = self.client.get("/openapi.json").json()["paths"]
        for path, media_type in (
            ("/api/v1/settlements/document.pdf", "application/pdf"),
            ("/api/v1/settlements/document.ods", "application/vnd.oasis.opendocument.spreadsheet"),
            ("/api/v1/settlement-runs/{settlement_id}/leases/{lease_id}/document.pdf",
             "application/pdf"),
            ("/api/v1/settlement-runs/{settlement_id}/leases/{lease_id}/document.ods",
             "application/vnd.oasis.opendocument.spreadsheet"),
        ):
            with self.subTest(path=path):
                schema = paths[path]["get"]["responses"]["200"]["content"][media_type]["schema"]
                self.assertEqual(schema, {"type": "string", "format": "binary"})


if __name__ == "__main__":
    unittest.main()
