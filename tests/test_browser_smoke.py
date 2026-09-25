"""Critical journeys through the bundled frontend and production ASGI server."""

from __future__ import annotations

import json
import os
import sqlite3
import unittest
from unittest import mock

try:
    from playwright.sync_api import sync_playwright
    HAVE_PLAYWRIGHT = True
except ImportError:
    HAVE_PLAYWRIGHT = False

from easyprent_accounting.asset_registry import AssetRegistry
from easyprent_accounting.migration import migrate_database
from tests.legacy_fixture import create_legacy_fixture
from tests.support import running_server, temporary_database


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is required for browser smoke tests")
class BrowserSmokeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.database = self.enterContext(temporary_database(initialized=False))
        create_legacy_fixture(self.database.path)
        migrate_database(self.database.path, cutover=True)
        with self.database.connect(rows=True) as connection:
            AssetRegistry(connection).restore_unit(30)
            connection.commit()
        self.enterContext(mock.patch.dict(os.environ, {"EASYPRENT_DB_PATH": str(self.database.path)}))
        self.server = self.enterContext(running_server("127.0.0.1", 0))
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

    def _open_page(self, playwright):
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(accept_downloads=True)
        page.set_default_timeout(5000)
        response = page.goto(self.origin)
        self.assertIsNotNone(response)
        self.assertEqual(response.status, 200)
        page.get_by_role("navigation", name="Hauptnavigation").wait_for()
        return page

    def test_offline_start_navigation_and_clean_console(self) -> None:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                errors: list[str] = []
                external_requests: list[str] = []
                page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: external_requests.append(request.url) if not request.url.startswith(self.origin) else None)
                response = page.goto(self.origin)
                self.assertIsNotNone(response)
                self.assertEqual(response.status, 200)
                for label in (
                    "Übersicht", "Objektverwaltung", "Kostenverwaltung",
                    "Mieterverwaltung", "Abrechnungen", "Abschreibungen", "Einstellungen",
                ):
                    link = page.get_by_role("navigation", name="Hauptnavigation").get_by_role("link", name=label)
                    link.click()
                    self.assertEqual(link.get_attribute("aria-current"), "page")
                    page.locator(".shell-content h2").first.wait_for()
                page.get_by_role("navigation", name="Hauptnavigation").get_by_role("link", name="Kostenverwaltung").click()
                meter_tab = page.get_by_role("tab", name="Zähler")
                meter_tab.click()
                self.assertEqual(meter_tab.get_attribute("aria-selected"), "true")
                page.get_by_role("heading", name="Zähler und Messwerte").wait_for()
                page.goto(self.origin + "/#metering")
                bookmarked_meter_tab = page.get_by_role("tab", name="Zähler")
                bookmarked_meter_tab.wait_for()
                self.assertEqual(bookmarked_meter_tab.get_attribute("aria-selected"), "true")
                page.get_by_text("Server erreichbar").wait_for()
                self.assertEqual(external_requests, [])
                self.assertEqual(errors, [])
            finally:
                browser.close()

    def test_main_navigation_stays_within_narrow_viewports(self) -> None:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                for width in (390, 320):
                    page = browser.new_page(viewport={"width": width, "height": 780})
                    page.set_default_timeout(5000)
                    page.goto(self.origin)
                    for label in (
                        "Übersicht", "Objektverwaltung", "Kostenverwaltung", "Mieterverwaltung",
                        "Abrechnungen", "Abschreibungen", "Einstellungen",
                    ):
                        page.get_by_role("navigation", name="Hauptnavigation").get_by_role("link", name=label).click()
                        page.locator(".shell-content h2").first.wait_for()
                        scroll_width = page.evaluate("document.documentElement.scrollWidth")
                        self.assertLessEqual(scroll_width, width + 1, f"{label} overflows at {width}px: {scroll_width}px")
                    page.get_by_role("navigation", name="Hauptnavigation").get_by_role("link", name="Kostenverwaltung").click()
                    page.get_by_role("tab", name="Zähler").click()
                    page.get_by_role("heading", name="Zähler und Messwerte").wait_for()
                    scroll_width = page.evaluate("document.documentElement.scrollWidth")
                    self.assertLessEqual(scroll_width, width + 1, f"Zähler overflows at {width}px: {scroll_width}px")
                    page.close()
            finally:
                browser.close()

    def test_property_expense_entry_and_clear_transport_error(self) -> None:
        with sync_playwright() as playwright:
            page = self._open_page(playwright)
            page.get_by_role("link", name="Objektverwaltung").click()
            page.locator(".asset-registry-view > div select").first.select_option("property")
            form = page.locator(".asset-registry-view .inline-edit form")
            form.wait_for()
            self.assertNotEqual(form.locator("select#property-organization").input_value(), "")
            inputs = form.locator("input")
            inputs.nth(0).fill("Browser Anlage")
            inputs.nth(1).fill("Prüfweg 8")
            inputs.nth(2).fill("10000")
            inputs.nth(3).fill("Teststadt")
            form.get_by_role("button", name="Speichern").click()
            page.get_by_text("Browser Anlage").wait_for()

            page.get_by_role("link", name="Kostenverwaltung").click()
            page.get_by_role("button", name="Kosten erfassen").click()
            form = page.locator(".shell-content form")
            form.get_by_label("Zielobjekt").select_option(label="Anlage: Browser Anlage")
            form.get_by_label("Kostenart").fill("Browser Kostenart")
            form.get_by_label("Bezeichnung").fill("Browser Kosten")
            form.get_by_label("Empfänger").fill("Testversorger")
            form.get_by_label("Wert (EUR)").fill("25")
            form.get_by_label("Verteilerschlüssel").select_option("unit_count")
            form.get_by_label("Buchungsdatum").fill("2025-06-01")
            form.get_by_role("button", name="Speichern").click()
            page.get_by_label("Jahr", exact=True).fill("2025")
            page.get_by_text("Browser Kosten", exact=True).wait_for()
            with sqlite3.connect(self.database.path) as connection:
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM expense_items WHERE label = ?", ("Browser Kosten",)
                    ).fetchone()[0], 1,
                )

            def invalid_expense(route):
                if route.request.method == "POST":
                    route.fulfill(
                        status=422,
                        content_type="application/json",
                        body=json.dumps({"error": {"code": "invalid_value", "reason": "Der Kostenbetrag ist ungültig."}}),
                    )
                else:
                    route.continue_()

            page.route("**/api/v1/expenses", invalid_expense)
            page.get_by_role("button", name="Kosten erfassen").click()
            form = page.locator(".shell-content form")
            form.get_by_label("Zielobjekt").select_option(label="Anlage: Browser Anlage")
            form.get_by_label("Kostenart").fill("Fehlerfall")
            form.get_by_label("Wert (EUR)").fill("25")
            form.get_by_label("Buchungsdatum").fill("2025-06-01")
            form.get_by_role("button", name="Speichern").click()
            page.get_by_role("alert").get_by_text("Der Kostenbetrag ist ungültig.").wait_for()

    def test_archive_buttons_follow_application_setting(self) -> None:
        with sync_playwright() as playwright:
            page = self._open_page(playwright)
            page.get_by_role("link", name="Einstellungen").click()
            general = page.locator(".panel").filter(has=page.get_by_role("heading", name="Allgemein"))
            general.get_by_role("checkbox", name="Löschaktionen in der Benutzeroberfläche anzeigen").uncheck()
            general.get_by_role("button", name="Speichern").click()
            page.get_by_text("Allgemeine Einstellungen gespeichert.").wait_for()

            page.get_by_role("link", name="Objektverwaltung").click()
            page.get_by_role("heading", name="Objektverwaltung").wait_for()
            self.assertEqual(page.get_by_role("button", name="Archivieren").count(), 0)

            page.get_by_role("link", name="Kostenverwaltung").click()
            page.get_by_label("Jahr", exact=True).fill("2025")
            page.get_by_role("button", name="Bearbeiten").first.click()
            self.assertEqual(page.get_by_role("button", name="Archivieren").count(), 0)

            page.get_by_role("tab", name="Zähler").click()
            page.get_by_role("heading", name="Zähler und Messwerte").wait_for()
            self.assertEqual(page.get_by_role("button", name="Archivieren").count(), 0)

    def test_backup_import_and_settlement_preview(self) -> None:
        with sync_playwright() as playwright:
            page = self._open_page(playwright)
            page.get_by_role("link", name="Einstellungen").click()
            with page.expect_download() as download_info:
                page.get_by_role("button", name="Daten exportieren").click()
            download = download_info.value
            self.assertTrue(download.suggested_filename.startswith("easyprent-export-"))
            page.locator("#import-file-upload").set_input_files(download.path())
            page.get_by_text("Import erfolgreich", exact=False).wait_for()

            page.get_by_role("link", name="Abrechnungen").click()
            form = page.locator(".shell-content form")
            form.get_by_label("Objekt").select_option(label="Wohnung: Freistehende Wohnung")
            form.get_by_label("Von").fill("2025-01-01")
            form.get_by_label("Bis").fill("2025-12-31")
            form.get_by_role("button", name="Berechnen").click()
            page.get_by_text("Kosten 92.30 €", exact=False).wait_for()
            page.get_by_text("Fixture Mieter Drei").first.wait_for()


@unittest.skipUnless(HAVE_PLAYWRIGHT, "playwright is required for browser smoke tests")
class BrowserFirstRunTest(unittest.TestCase):
    def test_first_organization_allows_creating_the_first_property(self) -> None:
        database = self.enterContext(temporary_database())
        self.enterContext(mock.patch.dict(os.environ, {"EASYPRENT_DB_PATH": str(database.path)}))
        server = self.enterContext(running_server("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{server.server_port}"

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_default_timeout(5000)
                page.goto(origin)
                page.get_by_role("link", name="Objektverwaltung").click()
                page.get_by_text("Für die erste Anlage bitte eine Organisation anlegen.").wait_for()
                page.get_by_role("button", name="Organisation anlegen").click()
                organization_form = page.locator(".asset-registry-view form")
                organization_form.get_by_label("Name").fill("Nordverwaltung")
                organization_form.get_by_label("Art").select_option("property_management")
                organization_form.get_by_role("button", name="Speichern").click()

                property_form = page.locator(".asset-registry-view .inline-edit form")
                property_form.locator("#property-organization").wait_for()
                self.assertNotEqual(property_form.locator("#property-organization").input_value(), "")
                inputs = property_form.locator("input")
                inputs.nth(0).fill("Nordhof")
                inputs.nth(1).fill("Nordweg 1")
                inputs.nth(2).fill("10115")
                inputs.nth(3).fill("Berlin")
                property_form.get_by_role("button", name="Speichern").click()
                page.get_by_text("Nordhof", exact=True).wait_for()
                page.get_by_role("button", name="Organisation anlegen").click()
                organization_form = page.locator(".asset-registry-view form")
                organization_form.get_by_label("Name").fill("Südverwaltung")
                organization_form.get_by_role("button", name="Speichern").click()
                property_form = page.locator(".asset-registry-view .inline-edit form")
                property_form.locator("#property-organization").wait_for()
                with database.connect(rows=True) as connection:
                    self.assertEqual(connection.execute("SELECT COUNT(*) FROM properties").fetchone()[0], 1)
                    latest_organization_id = connection.execute(
                        "SELECT id FROM organizations ORDER BY id DESC LIMIT 1"
                    ).fetchone()[0]
                self.assertEqual(property_form.locator("#property-organization").input_value(), str(latest_organization_id))
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
