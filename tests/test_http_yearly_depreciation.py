"""Automatic annual depreciation in the owner cost overview via HTTP."""

import unittest

from tests.support import asgi_test_client, temporary_database


class YearlyDepreciationHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(seeded=True))
        self.client = asgi_test_client(self.database)
        created = self.client.post("/api/v1/properties", json={
            "organization_id": 1, "name": "AfA-Test", "street": "Testweg", "city": "Berlin", "postal_code": "10000",
        })
        self.assertEqual(created.status_code, 201, created.text)
        self.property_id = created.json()["id"]

    def asset(self, **changes: object) -> dict:
        return {"property_id": self.property_id, "asset_name": "Einbauküche", "acquisition_cost": "6000.00",
                "building_share_percent": "100", "useful_life_years": 10, "placed_in_service": "2039-07-01", **changes}

    def overview(self, year: int, **target: object) -> dict:
        response = self.client.get("/api/v1/yearly-costs", params={
            "year": year, "object_type": "property", "object_id": self.property_id, **target,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_automatic_annual_value_is_separate_from_bookings_and_acquisition(self) -> None:
        created = self.client.post("/api/v1/depreciation/assets", json=self.asset())
        self.assertEqual(created.status_code, 201, created.text)
        first = self.overview(2039)
        self.assertEqual(first["depreciation_total"], "300.00")
        self.assertEqual(first["recoverable_total"], "0.00")
        self.assertEqual(first["non_recoverable_total"], "0.00")
        self.assertEqual(first["positions"], [])
        self.assertEqual(first["depreciation_positions"][0]["asset_name"], "Einbauküche")
        self.assertEqual(self.overview(2040)["depreciation_total"], "600.00")
        self.assertEqual(self.overview(2049)["depreciation_total"], "300.00")
        self.assertEqual(self.overview(2050)["depreciation_total"], "0.00")
        self.assertEqual(self.client.get("/api/v1/cost-bookings").json(), [])

    def test_direct_depreciation_targets_follow_the_object_hierarchy_and_survive_backup(self) -> None:
        building = self.client.post("/api/v1/buildings", json={
            "property_id": self.property_id, "name": "Haus", "street": "Testweg", "city": "Berlin", "postal_code": "10000",
        }).json()
        unit_response = self.client.post("/api/v1/units", json={
            "building_id": building["id"], "label": "Wohnung", "area_sqm": "50", "mea_percent": "100", "room_count": 2,
            "street": "Testweg", "city": "Berlin", "postal_code": "10000",
        })
        self.assertEqual(unit_response.status_code, 201, unit_response.text)
        unit = unit_response.json()
        room = self.client.post("/api/v1/rooms", json={"unit_id": unit["id"], "label": "Zimmer", "area_sqm": "20"}).json()
        targets = [("property", self.property_id, "2400.00"), ("building", building["id"], "1800.00"),
                   ("unit", unit["id"], "1200.00"), ("room", room["id"], "600.00")]
        for object_type, object_id, _ in targets:
            created = self.client.post("/api/v1/depreciation/assets", json=self.asset(
                property_id=None, object_type=object_type, object_id=object_id, placed_in_service="2040-01-01",
            ))
            self.assertEqual(created.status_code, 201, created.text)
        for object_type, object_id, amount in targets:
            with self.subTest(object_type=object_type):
                self.assertEqual(self.overview(2040, object_type=object_type, object_id=object_id)["depreciation_total"], amount)
        before = self.client.get("/api/v1/depreciation/assets").json()
        backup = self.client.get("/api/v1/settings/export").json()
        self.assertEqual(backup["format_version"], 5)
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.client.get("/api/v1/depreciation/assets").json(), before)
        self.assertEqual(self.overview(2040)["depreciation_total"], "2400.00")
        self.client.post(f"/api/v1/rooms/{room['id']}/archive")
        self.assertEqual(self.client.delete(f"/api/v1/rooms/{room['id']}").status_code, 422)

    def test_invalid_targets_and_imports_preserve_existing_assets(self) -> None:
        before = self.client.get("/api/v1/depreciation/assets").json()
        for changes in ({"property_id": None, "object_type": "unit", "object_id": 99999},
                        {"property_id": None, "object_type": "room"},
                        {"object_type": "unit", "object_id": 1}):
            rejected = self.client.post("/api/v1/depreciation/assets", json=self.asset(**changes))
            self.assertEqual(rejected.status_code, 422, rejected.text)
        backup = self.client.get("/api/v1/settings/export").json()
        backup["tables"]["depreciation_assets"][0].update(property_id=None, object_type="unit", object_id=99999)
        imported = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(imported.status_code, 422, imported.text)
        self.assertEqual(self.client.get("/api/v1/depreciation/assets").json(), before)

    def test_old_property_backup_retains_target_and_schedule(self) -> None:
        created = self.client.post("/api/v1/depreciation/assets", json=self.asset())
        self.assertEqual(created.status_code, 201, created.text)
        before = self.client.get("/api/v1/depreciation/schedule/2040").json()
        backup = self.client.get("/api/v1/settings/export").json()
        backup["format_version"] = 4
        for asset in backup["tables"]["depreciation_assets"]:
            asset.pop("object_type")
            asset.pop("object_id")
        restored = self.client.post("/api/v1/settings/import", json=backup)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertEqual(self.client.get("/api/v1/depreciation/schedule/2040").json(), before)
        self.assertEqual(self.overview(2040)["depreciation_total"], "600.00")


if __name__ == "__main__":
    unittest.main()
