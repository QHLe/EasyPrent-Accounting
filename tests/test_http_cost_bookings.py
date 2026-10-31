"""Actual invoice bookings and annual costs through the public HTTP boundary."""

from __future__ import annotations

import unittest

from tests.support import asgi_test_client, temporary_database


class CostBookingHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(seeded=True))
        self.client = asgi_test_client(self.database)

    def booking(self, **changes: object) -> dict:
        return {
            "object_type": "property", "object_id": 1,
            "label": "Reparatur", "booking_date": "2026-01-15",
            "amount": "1000.00", "is_recoverable": False,
            **changes,
        }

    def overview(self, year: int = 2026, **target: object) -> dict:
        response = self.client.get("/api/v1/yearly-costs", params={
            "year": year, "object_type": "property", "object_id": 1, **target,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_manual_booking_appears_in_booking_year_without_changing_nk_costs(self) -> None:
        period = {"property_id": 1, "period_start": "2026-01-01", "period_end": "2026-12-31"}
        before = self.client.get("/api/v1/settlements", params=period).json()

        created = self.client.post("/api/v1/cost-bookings", json=self.booking())
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["amount"], "1000.00")
        listed = self.client.get("/api/v1/cost-bookings").json()
        self.assertEqual(listed, [created.json()])
        overview = self.overview()
        self.assertEqual(overview["non_recoverable_total"], "1000.00")
        self.assertEqual(overview["positions"][0]["label"], "Reparatur")
        self.assertEqual(self.overview(2025)["non_recoverable_total"], "0.00")
        self.assertEqual(self.client.get("/api/v1/settlements", params=period).json(), before)

    def test_bookings_survive_portable_backup_and_restore(self) -> None:
        created = self.client.post("/api/v1/cost-bookings", json=self.booking()).json()
        exported = self.client.get("/api/v1/settings/export")
        self.assertEqual(exported.status_code, 200, exported.text)
        backup = exported.json()
        self.assertEqual(backup["format_version"], 3)
        self.assertEqual(len(backup["tables"]["cost_bookings"]), 1)
        self.client.post("/api/v1/cost-bookings", json=self.booking(label="Später"))
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.client.get("/api/v1/cost-bookings").json(), [created])

    def test_period_invoice_and_manual_recoverable_cost_use_the_booking_year(self) -> None:
        invoice = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1,
            "expense_category": "Versicherung", "amount": "123.45",
            "allocation_method": "area", "charge_type": "one_time",
            "booking_date": "2031-01-15", "period_start": "2030-10-01", "period_end": "2031-03-31",
        })
        self.assertEqual(invoice.status_code, 201, invoice.text)
        created = self.client.post("/api/v1/cost-bookings", json=self.booking(
            booking_date="2031-02-01", amount="10.005", is_recoverable=True,
        ))
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.overview(2031)["recoverable_total"], "133.46")
        self.assertEqual(self.overview(2030)["recoverable_total"], "0.00")

    def test_invalid_booking_is_rejected_without_saving(self) -> None:
        for changes in ({"amount": 12.5}, {"amount": "NaN"}, {"booking_date": "2026-02-30"},
                        {"object_id": 99999}, {"is_recoverable": "false"}, {"label": "  "}):
            with self.subTest(changes=changes):
                response = self.client.post("/api/v1/cost-bookings", json=self.booking(**changes))
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("error", response.json())
        self.assertEqual(self.client.get("/api/v1/cost-bookings").json(), [])

    def test_booking_prevents_deleting_its_target(self) -> None:
        target = self.client.post("/api/v1/properties", json={
            "organization_id": 1, "name": "Test", "street": "Testweg", "city": "Berlin", "postal_code": "10000",
        }).json()
        created = self.client.post("/api/v1/cost-bookings", json=self.booking(object_id=target["id"]))
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.client.post(f"/api/v1/properties/{target['id']}/archive").status_code, 200)
        deleted = self.client.delete(f"/api/v1/properties/{target['id']}")
        self.assertEqual(deleted.status_code, 422, deleted.text)


if __name__ == "__main__":
    unittest.main()
