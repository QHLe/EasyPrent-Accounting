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

    def test_recurring_rule_can_have_multiple_actual_invoices_and_preserves_links_in_backup(self) -> None:
        rule = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1, "expense_category": "Verwaltung",
            "amount": "100.00", "allocation_method": "area", "charge_type": "monthly",
            "period_start": "2033-01-01",
        }).json()
        for month in (1, 2):
            created = self.client.post("/api/v1/cost-bookings", json=self.booking(
                amount="100.00", booking_date=f"2033-{month:02}-01", is_recoverable=True, expense_id=rule["id"],
            ))
            self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.overview(2033)["recoverable_total"], "200.00")
        backup = self.client.get("/api/v1/settings/export").json()
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual([row["expense_id"] for row in self.client.get("/api/v1/cost-bookings").json()],
                         [rule["id"], rule["id"]])
        self.client.post(f"/api/v1/expenses/{rule['id']}/archive")
        deleted = self.client.delete(f"/api/v1/expenses/{rule['id']}")
        self.assertEqual(deleted.status_code, 422, deleted.text)

    def test_bookings_survive_portable_backup_and_restore(self) -> None:
        created = self.client.post("/api/v1/cost-bookings", json=self.booking()).json()
        exported = self.client.get("/api/v1/settings/export")
        self.assertEqual(exported.status_code, 200, exported.text)
        backup = exported.json()
        self.assertEqual(backup["format_version"], 5)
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

    def test_linked_invoice_counts_once_and_keeps_nk_costs(self) -> None:
        invoice = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1,
            "expense_category": "Versicherung", "label": "Rechnung", "amount": "120.00",
            "allocation_method": "area", "charge_type": "one_time", "booking_date": "2032-01-15",
        }).json()
        period = {"property_id": 1, "period_start": "2032-01-01", "period_end": "2032-12-31"}
        before = self.client.get("/api/v1/settlements", params=period).json()
        self.assertEqual(self.overview(2032)["recoverable_total"], "120.00")
        payload = self.booking(amount="120.00", booking_date="2032-01-15", is_recoverable=True,
                               expense_id=invoice["id"])
        created = self.client.post("/api/v1/cost-bookings", json=payload)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["expense_id"], invoice["id"])
        self.assertEqual(self.overview(2032)["recoverable_total"], "120.00")
        self.assertEqual(len(self.overview(2032)["positions"]), 1)
        self.assertEqual(self.client.get("/api/v1/settlements", params=period).json(), before)

    def test_existing_booking_can_be_linked_and_invalid_changes_preserve_it(self) -> None:
        invoice = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1, "expense_category": "Test",
            "amount": "120.00", "allocation_method": "area", "charge_type": "one_time", "booking_date": "2034-01-15",
        }).json()
        payload = self.booking(amount="120.00", booking_date="2034-01-15", is_recoverable=True)
        created = self.client.post("/api/v1/cost-bookings", json=payload).json()
        updated = self.client.put(f"/api/v1/cost-bookings/{created['id']}", json=payload | {"expense_id": invoice["id"]})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(self.overview(2034)["recoverable_total"], "120.00")
        for changes in ({"expense_id": 999999},):
            rejected = self.client.put(f"/api/v1/cost-bookings/{created['id']}", json=payload | changes)
            self.assertEqual(rejected.status_code, 422, rejected.text)
        self.assertEqual(self.client.get("/api/v1/cost-bookings").json(), [updated.json()])

        duplicate = self.client.post("/api/v1/cost-bookings", json=payload | {"expense_id": invoice["id"]})
        self.assertEqual(duplicate.status_code, 422, duplicate.text)
        backup = self.client.get("/api/v1/settings/export").json()
        backup["tables"]["cost_bookings"].append(backup["tables"]["cost_bookings"][0] | {"id": 999})
        backup["row_count"] += 1
        imported = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(imported.status_code, 422, imported.text)
        self.assertEqual(self.client.get("/api/v1/cost-bookings").json(), [updated.json()])

    def test_each_object_level_includes_only_itself_and_its_descendants(self) -> None:
        room = self.client.post("/api/v1/rooms", json={"unit_id": 1, "label": "Arbeitszimmer", "area_sqm": "10"})
        self.assertEqual(room.status_code, 201, room.text)
        room_id = room.json()["id"]
        entries = [("property", 1, "100.00"), ("building", 1, "200.00"),
                   ("unit", 1, "300.00"), ("room", room_id, "400.00"), ("unit", 2, "500.00")]
        for object_type, object_id, amount in entries:
            created = self.client.post("/api/v1/cost-bookings", json=self.booking(
                object_type=object_type, object_id=object_id, amount=amount,
            ))
            self.assertEqual(created.status_code, 201, created.text)
        expected = [("property", 1, "1500.00", 5), ("building", 1, "1400.00", 4),
                    ("unit", 1, "700.00", 2), ("room", room_id, "400.00", 1), ("unit", 2, "500.00", 1)]
        for object_type, object_id, amount, count in expected:
            with self.subTest(object_type=object_type, object_id=object_id):
                overview = self.overview(object_type=object_type, object_id=object_id)
                self.assertEqual(overview["non_recoverable_total"], amount)
                self.assertEqual(len(overview["positions"]), count)
        backup = self.client.get("/api/v1/settings/export").json()
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.overview(object_type="unit", object_id=1)["non_recoverable_total"], "700.00")

    def test_undated_invoice_can_be_completed_without_changing_nk_periods(self) -> None:
        invoice = self.client.post("/api/v1/expenses", json={
            "object_type": "unit", "object_id": 1, "expense_category": "Versicherung",
            "amount": "123.00", "allocation_method": "area", "charge_type": "total",
            "period_start": "2036-10-01", "period_end": "2037-03-31",
        })
        self.assertEqual(invoice.status_code, 201, invoice.text)
        expense_id = invoice.json()["id"]
        period = {"property_id": 1, "period_start": "2036-01-01", "period_end": "2036-12-31"}
        before = self.client.get("/api/v1/settlements", params=period).json()
        overview = self.overview(2036)
        self.assertIn(expense_id, {row["expense_id"] for row in overview["missing_booking_dates"]})
        self.assertEqual(overview["recoverable_total"], "0.00")
        self.assertNotIn(expense_id, {row["expense_id"] for row in self.overview(2036, object_type="unit", object_id=2)["missing_booking_dates"]})
        completed = self.client.patch(f"/api/v1/expenses/{expense_id}/booking-date", json={"booking_date": "2037-01-15"})
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertNotIn(expense_id, {row["expense_id"] for row in self.overview(2036)["missing_booking_dates"]})
        self.assertEqual(self.overview(2036)["recoverable_total"], "0.00")
        self.assertEqual(self.overview(2037)["recoverable_total"], "123.00")
        self.assertEqual(self.client.get("/api/v1/settlements", params=period).json(), before)
        listed = next(row for row in self.client.get("/api/v1/expenses").json()["expenses"] if row["id"] == expense_id)
        self.assertEqual((listed["period_start"], listed["period_end"]), ("2036-10-01", "2037-03-31"))
        backup = self.client.get("/api/v1/settings/export").json()
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.overview(2037)["recoverable_total"], "123.00")

    def test_rule_with_multiple_invoices_cannot_be_changed_to_one_time(self) -> None:
        payload = {"object_type": "property", "object_id": 1, "expense_category": "Verwaltung",
                   "amount": "100.00", "allocation_method": "area", "charge_type": "monthly", "period_start": "2038-01-01"}
        rule = self.client.post("/api/v1/expenses", json=payload).json()
        for month in (1, 2):
            created = self.client.post("/api/v1/cost-bookings", json=self.booking(
                amount="100.00", booking_date=f"2038-{month:02}-01", is_recoverable=True, expense_id=rule["id"],
            ))
            self.assertEqual(created.status_code, 201, created.text)
        changed = self.client.put(f"/api/v1/expenses/{rule['id']}", json=payload | {
            "charge_type": "one_time", "booking_date": "2038-01-15", "period_end": "2038-12-31",
        })
        self.assertEqual(changed.status_code, 422, changed.text)
        listed = next(row for row in self.client.get("/api/v1/expenses").json()["expenses"] if row["id"] == rule["id"])
        self.assertEqual(listed["charge_type"], "monthly")
        backup = self.client.get("/api/v1/settings/export").json()
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.overview(2038)["recoverable_total"], "200.00")

    def test_nonrecoverable_booking_can_reference_a_rule_without_changing_nk_costs(self) -> None:
        rule = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1, "expense_category": "Verwaltung",
            "amount": "100.00", "allocation_method": "area", "charge_type": "monthly", "period_start": "2038-01-01",
        }).json()
        period = {"property_id": 1, "period_start": "2038-01-01", "period_end": "2038-12-31"}
        before = self.client.get("/api/v1/settlements", params=period).json()
        created = self.client.post("/api/v1/cost-bookings", json=self.booking(
            amount="50.00", booking_date="2038-01-15", is_recoverable=False, expense_id=rule["id"],
        ))
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.overview(2038)["non_recoverable_total"], "50.00")
        self.assertEqual(self.client.get("/api/v1/settlements", params=period).json(), before)

    def test_cost_rules_are_not_offered_as_undated_invoices(self) -> None:
        rule = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1, "expense_category": "Verwaltung",
            "amount": "100.00", "allocation_method": "area", "charge_type": "monthly",
            "period_start": "2038-01-01",
        }).json()
        self.assertNotIn(rule["id"], {row["expense_id"] for row in self.overview()["missing_booking_dates"]})
        rejected = self.client.patch(f"/api/v1/expenses/{rule['id']}/booking-date", json={"booking_date": "2038-01-15"})
        self.assertEqual(rejected.status_code, 422, rejected.text)
        invoice = self.client.post("/api/v1/expenses", json={
            "object_type": "property", "object_id": 1, "expense_category": "Versicherung",
            "amount": "123.00", "allocation_method": "area", "charge_type": "total",
            "period_start": "2038-01-01", "period_end": "2038-12-31",
        }).json()
        invalid = self.client.patch(f"/api/v1/expenses/{invoice['id']}/booking-date", json={"booking_date": "2038-02-30"})
        self.assertEqual(invalid.status_code, 422, invalid.text)
        self.assertIn(invoice["id"], {row["expense_id"] for row in self.overview()["missing_booking_dates"]})

    def test_unrelated_objects_are_not_included_and_dated_nk_invoices_follow_hierarchy(self) -> None:
        building = self.client.post("/api/v1/buildings", json={
            "name": "Haus A", "street": "Lindenweg 12", "city": "Berlin", "postal_code": "10439",
        })
        self.assertEqual(building.status_code, 201, building.text)
        building_id = building.json()["id"]
        created = self.client.post("/api/v1/cost-bookings", json=self.booking(
            object_type="building", object_id=building_id, amount="12.34",
        ))
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(self.overview()["non_recoverable_total"], "0.00")
        self.assertEqual(self.overview(object_type="building", object_id=building_id)["non_recoverable_total"], "12.34")
        invoice = self.client.post("/api/v1/expenses", json={
            "object_type": "unit", "object_id": 1, "expense_category": "Reparatur",
            "amount": "30.00", "allocation_method": "area", "charge_type": "one_time", "booking_date": "2035-01-15",
        })
        self.assertEqual(invoice.status_code, 201, invoice.text)
        self.assertEqual(self.overview(2035)["recoverable_total"], "30.00")
        self.assertEqual(self.overview(2035, object_type="unit", object_id=1)["recoverable_total"], "30.00")
        self.assertEqual(self.overview(2035, object_type="unit", object_id=2)["recoverable_total"], "0.00")


if __name__ == "__main__":
    unittest.main()
