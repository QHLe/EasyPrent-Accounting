# EasyPrent Accounting

EasyPrent Accounting ist ein webbasiertes MVP zur Verwaltung von Mietimmobilien.
Die erste Version deckt vier Kernbereiche ab:

- Verwaltung von Immobilien, Gebäuden und Einheiten
- Verwaltung von Mietern und Mietverträgen
- Nebenkostenabrechnung auf Basis konfigurierbarer Verteilerschlüssel
- Abschreibungsberechnung als vorbereiteter steuerlicher Baustein mit linearer AfA

## Installation und Start

Für einen lokalen Start aus dem Checkout mit Python 3.11+ und installierten
Python-Abhängigkeiten:

```bash
python3 -m easyprent_accounting.cli start
```

Danach ist die Anwendung unter `http://localhost:8020` erreichbar. Für den
Produktionsbetrieb baut `install.sh` den Vite-Produktionsstand in ein
Python-Wheel und richtet einen systemd-Dienst mit Uvicorn ein:

```bash
./install.sh --dry-run
./install.sh
```

Der Checkout muss einem nicht privilegierten Unix-Benutzer gehören.
`--dry-run` prüft Wheel-Bau, Pfade, Laufzeitrechte, systemd-Unit und
Datenbankschema ohne Paket- oder Dienstinstallation. Bei einem Legacy-Schema
führt er eine vollständige Migrationsprobe durch und schreibt JSON-Bericht
sowie verifizierte Sicherung. Vor `./install.sh` muss der explizite
[Migrations-Cutover](docs/migration-and-restore.md) abgeschlossen sein.
Node.js/npm sind zum Bauen nötig, nicht für den installierten Dienst.
Weitere Voraussetzungen und Update-Schritte stehen in der
[Wartungsanleitung](docs/maintenance.md).

Ein bestehender systemd-Dienst wird mit diesen Befehlen verwaltet:

```bash
systemctl status easyprent-accounting.service
systemctl restart easyprent-accounting.service
journalctl -u easyprent-accounting.service -n 100 --no-pager
```

Für einen direkt gestarteten CLI-Server stehen `start`, `stop` und
`restart` zur Verfügung. Nicht parallel zum systemd-Dienst starten.
`easyprent-accounting migrate --dry-run`, `migrate --cutover` und
`restore --backup` sind die öffentlichen Datenbankbefehle; die
[Migrationsanleitung](docs/migration-and-restore.md) beschreibt Bericht,
Sicherung, Cutover und Wiederherstellung.

## API und Frontend

FastAPI erzeugt den API-Vertrag unter `/openapi.json` und die interaktive
Dokumentation unter `/docs`. Der Health-Endpunkt ist
`GET /api/v1/health`. Fachliche Endpunkte unter `/api/v1/` decken
Anlagen, Mieter, Zähler, Kosten, Abrechnungen, Dokumente, Einstellungen,
Abschreibung und Dashboard ab. Die React-Anwendung wird unter `/` aus dem
Python-Paket ausgeliefert. [Architektur](Structure.md) und
[Wartung](docs/maintenance.md) beschreiben die Modulgrenzen und
Typgenerierung.

## MCP-Server

EasyPrent Accounting stellt einen [Model Context Protocol](https://modelcontextprotocol.io/)-Server
über das offizielle Python-MCP-SDK (`mcp>=2`, `MCPServer`) bereit. Er unterstützt sowohl
**Stdio** als auch **Streamable HTTP** und deckt alle fachlichen Lese- und
Schreiboperationen ab (Bestands-, Mieter-, Zähler-, Kosten-, Jahreskosten-,
Abschreibungs-, Abrechnungslauf-, Zahlungs-, Dokument- und Einstellungsdaten
inkl. Archivieren/Wiederherstellen). Destruktive Löschoperationen (`delete_*`)
und der Backup-Import sind über MCP bewusst nicht freigegeben.

### Aktivitätsverlauf (Datenbank-Log)

Alle schreibenden Datenbank-Aktionen (über Browser/API und MCP) werden mit
Zeitstempel in der Tabelle `activity_logs` (Schema v6) protokolliert.
Abruf im Browser unter **Verlauf**, per HTTP über `GET /api/v1/activity-log`
(optional `?limit=-5` für die letzten 5 Einträge; ohne Parameter alle) sowie
über das MCP-Tool `get_activity_log` (Parameter `limit: -5` bzw. leer für alle)
und die MCP-Ressource `easyprent://activity-log`.

### Streamable HTTP (integriert in FastAPI, JSON-only ohne SSE)

Wenn der Webserver läuft (`http://localhost:8020` bzw. der systemd-Dienst), ist
der MCP-Endpunkt automatisch unter `http://localhost:8020/mcp` erreichbar
(z. B. für n8n oder Remote-MCP-Clients). Antworten werden ausschließlich als
`application/json` ausgeliefert; SSE-Streams (`GET /mcp` bzw. `text/event-stream`)
sind deaktiviert (`405 Method Not Allowed`).

Unter **Einstellungen → MCP-Server (API-Key)** lässt sich optional ein
API-Key generieren (wird als SHA-256-Hash gespeichert und nur einmalig im
Klartext angezeigt). Sobald ein Key hinterlegt ist, erfordern alle HTTP-Anfragen
an `/mcp` den Header `Authorization: Bearer <API-Key>` oder `X-API-Key: <API-Key>`.
Über dieselbe Einstellung kann der Key jederzeit rotiert oder widerrufen werden.

### Stdio-CLI (lokale MCP-Clients)

Für lokale Clients (z. B. Claude Desktop, Cursor, Antigravity oder Codex) startet
der CLI-Befehl den MCP-Server direkt auf der lokalen SQLite-Datenbank ohne
laufenden HTTP-Server:

```bash
easyprent-accounting mcp
# oder direkt aus dem Checkout:
.venv/bin/python -m easyprent_accounting.cli mcp --database /pfad/zur/easyprent_accounting.db
```

Beispielkonfiguration (`mcpServers`):

```json
{
  "mcpServers": {
    "easyprent-accounting": {
      "command": "/pfad/zum/repo/.venv/bin/python",
      "args": ["-m", "easyprent_accounting.cli", "mcp"],
      "env": {
        "EASYPRENT_DB_PATH": "/pfad/zum/repo/easyprent_accounting.db"
      }
    }
  }
}
```

Optional lässt sich der MCP-Server auch eigenständig per Streamable HTTP starten:

```bash
easyprent-accounting mcp --transport streamable-http --host 127.0.0.1 --port 8021
```

### Wiederverwendung im Management-Suite-Host (`/mcp`)

Für den gemeinsamen Betrieb im `Management_Suite`-Host stellt
`easyprent_accounting.mcp_server` den Helper `register_mcp_tools(...)` bereit:

```python
from mcp.server.mcpserver import MCPServer
from easyprent_accounting.mcp_server import register_mcp_tools

register_mcp_tools(
    host_mcp_server,
    config,
    gnucash_reader=ledger_reader,
    paperless=archive_adapter,
    include_resources=True,
    tool_name_prefix="realestate_",
)
```

Über `RealEstateSuiteModule.register_mcp_tools(mcp, ctx, *, include_resources=True, tool_name_prefix="")`
lassen sich alle fachlichen EasyPrent-Tools direkt aus dem `SuiteContext`
(`ctx.module_db_path("realestate")`, `LedgerPort` via `SuiteLedgerReader` und
`ArchivePort` via `SuiteArchiveAdapter`) auf dem gemeinsamen `/mcp`-Server des
Suite-Hosts registrieren.

## Kosten erfassen

Unter **Kostenverwaltung → Kosten → Kosten erfassen** wird zuerst der
**Kostentyp** ausgewählt:

- **Umlagefähige Kosten**: Erfassung mit Kostenart, Empfänger,
  Verteilerschlüssel und Abrechnungsart für die Nebenkostenabrechnung.
- **Nicht umlagefähige Kosten**: Zielobjekt, Bezeichnung, Rechnungsdatum und
  Betrag eingeben. Das Rechnungsdatum wird zugleich als Buchungsdatum
  gespeichert und bestimmt das Buchungsjahr in den Jahreskosten.
- **AfA-Kosten**: Ein eigener Abschreibungsposten wird mit Zielobjekt,
  Objektname, Anschaffungskosten, abschreibbarem Anteil, Inbetriebnahme und
  **Nutzungsdauer in Jahren** angelegt. Die Dauer ist eine Pflichtangabe ohne
  vorbelegten Wert. Die lineare Abschreibung beginnt im Monat der Inbetriebnahme.

Neue Kosten aller drei Typen werden ausschließlich über **Kosten erfassen**
angelegt. **Jahreskosten** und **Abschreibungen** zeigen die vorhandenen
Positionen und Jahreswerte; bestehende Kostenbuchungen lassen sich in den
Jahreskosten weiterhin bearbeiten.

Nach dem Speichern führen Links zu **Jahreskosten** beziehungsweise
**Abschreibungen**. Ein AfA-Posten über 6.000 EUR mit fünf Jahren Nutzungsdauer
und Inbetriebnahme am 15. Juni 2026 ergibt 700 EUR für 2026, je 1.200 EUR für
2027 bis 2030 und 500 EUR für 2031. Die Anschaffung wird nicht zusätzlich als
Kostenbuchung angelegt.

## Jahreskosten nach Buchungsjahr

Unter **Kostenverwaltung → Jahreskosten** werden erfasste Rechnungen mit
Buchungsdatum, Bezeichnung, EUR-Gesamtbetrag und Zuordnung zu einer Anlage,
einem Gebäude, einer Wohnung oder einem Zimmer angezeigt.
Jede Buchung ist vollständig umlagefähig oder vollständig nicht umlagefähig;
eine Teilaufteilung ist im ersten Schritt nicht vorgesehen. Die Übersicht zeigt
umlagefähige Kosten, nicht umlagefähige Kosten und Abschreibungen getrennt für
das ausgewählte Buchungsjahr.
Jahresübergreifende Leistungszeiträume ändern die Zuordnung zum Buchungsjahr nicht.

Die Objektauswahl umfasst alle vier Ebenen. Eine Übersicht summiert direkt
zugeordnete Kosten und die Kosten ihrer Unterobjekte. Eine Wohnungsübersicht
enthält damit beispielsweise auch Zimmerkosten; gemeinsame Anlagen- oder
Gebäudekosten werden nicht automatisch auf die Wohnung verteilt.

Vorhandene einmalige NK-Kosten mit Buchungsdatum zählen als vollständig
umlagefähige Rechnungen. Kostenregeln allein gelten nicht als Buchungen.
Die NK-Abrechnung verwendet weiterhin ihre bisherigen Kosteneinträge; eine neue
Kostenbuchung erzeugt keinen zusätzlichen NK-Posten.

Kostenbuchungen können einer vorhandenen **NK-Kostenposition** zugeordnet
werden. Die Zuordnung lässt sich über „Buchung bearbeiten“ ergänzen oder ändern.
Mehrere Monatsrechnungen können dieselbe Kostenregel referenzieren. Eine bereits
vorhandene einmalige Rechnung wird zusammen mit ihrer zugeordneten Buchung in
der Jahresübersicht nur einmal gezählt; die NK-Berechnung bleibt erhalten.

Einmalige Altkosten ohne Buchungsdatum stehen in einer eigenen Liste
**„Buchungsdatum fehlt“** für das gewählte Objekt und seine Unterobjekte.
Über „Datum ergänzen“ wird das tatsächliche Datum nachgetragen. Erst danach
zählt die Rechnung im entsprechenden Buchungsjahr. Der bisherige
Leistungszeitraum bleibt erhalten; Kostenregeln stehen nicht in dieser Liste.

Unter **Abschreibungen** stehen die bereits erfassten Abschreibungsobjekte und
ihr Jahresplan. Die Jahreskostenübersicht übernimmt deren automatisch berechnete
lineare, monatsgenaue Jahreswerte einschließlich der Unterobjekte. Beispielsweise ergeben
6.000 EUR Abschreibungsbasis über zehn Jahre in einem vollen Jahr 600 EUR AfA.
Die Anschaffungssumme wird nicht zusätzlich als Jahreskostenposten angelegt.

Die Datenbank wird von einem bekannten versionierten Schema transaktional auf
Schema 4 erweitert. Portable Sicherungen im Format 5 enthalten Buchungen,
NK-Zuordnungen und die direkten Ziele der Abschreibungsobjekte. Ältere
Sicherungen bleiben importierbar. Die Anforderungen stehen in
[PRD #2](https://github.com/QHLe/EasyPrent-Accounting/issues/2) und
[SPECIFICATIONS.md](SPECIFICATIONS.md).

## ODS-Vorlage für Nebenkostenabrechnungen

Die bearbeitbare Master-Vorlage liegt unter
`templates/utility_settlement.ods`. Gestaltung, Spaltenbreiten und
zusammengeführte Zellen können dort mit LibreOffice angepasst werden. Die
Platzhalter in doppelten geschweiften Klammern müssen erhalten bleiben. Die
Zeile mit `{{KOSTENART}}` formatiert Kostenarten beziehungsweise deren
Summenzeilen; die direkt folgende Zeile mit `{{POSITION}}` formatiert
eingerückte Unterpositionen. Zu dieser Zeile gehören außerdem die Marker
`{{POSITION_JAHRESKOSTEN}}`, `{{POSITION_MIETERANTEIL}}` und
`{{POSITION_VERBRAUCH}}`. Gibt es zu einer Kostenart mehrere Positionen oder
weicht der Positionsname von der Kostenart ab, erzeugt der Export die
Unterteilung automatisch. Die Gesamtsumme berücksichtigt nur die
Kostenarten-Summenzeilen und zählt Unterpositionen daher nicht doppelt.
Jahreskosten und Mieteranteile werden linksbündig ausgegeben.

Die Umlageschlüssel-Tabelle verwendet eine eigene Prototypzeile mit den
Markern `{{UMLAGE_NR}}`, `{{UMLAGE_ART}}`, `{{UMLAGE_ZEITRAUM}}`,
`{{UMLAGE_TAGE}}`, `{{UMLAGE_GESAMT}}` und `{{UMLAGE_ANTEIL}}`. In den
Kostenzeilen verweisen `{{UMLAGE_REF}}` beziehungsweise
`{{POSITION_UMLAGE_REF}}` auf die automatisch nummerierten Schlüssel. Auch
diese Marker müssen bei Layoutänderungen erhalten bleiben.

Der angezeigte Abrechnungszeitraum wird auf die tatsächliche Überschneidung
mit dem Mietvertrag begrenzt. Unterjährige und verbrauchsabhängige Kosten
werden mit den für diesen Zeitraum ermittelten Kosten- und Verbrauchswerten
berechnet; es erfolgt keine pauschale Aufteilung durch zwölf. Bei einer
vollständig gepflegten abweichenden Mieteranschrift verwendet die Abrechnung
diese Adresse, andernfalls die Anschrift der Wohnung.

Die im Mietvertrag gespeicherte Nebenkostenvorauszahlung ist nur eine
vertragliche Soll-Angabe und kein Nachweis tatsächlich geleisteter Zahlungen.
Sie wird daher nicht automatisch verrechnet und es wird kein Guthaben oder
keine Nachzahlung berechnet. Der Vorauszahlungs- und Saldoabschnitt bleibt im
ODS als leere, editierbare Struktur erhalten, damit er manuell ergänzt und
später um eine Zahlungsverwaltung erweitert werden kann.

Nach dem Austausch durch eine noch unvorbereitete ODS-Datei werden die Marker
einmalig eingefügt und die Installationskopie aktualisiert:

```bash
.venv/bin/python scripts/prepare_settlement_template.py /pfad/zur/vorlage.ods
```

Der Server verwendet in einem verifizierten Checkout automatisch die
Master-Vorlage. Außerhalb eines Checkouts wird ausschließlich die im
Python-Paket enthaltene Vorlage verwendet; eine zufällig gleichnamige Datei im
Arbeitsverzeichnis wird ignoriert. Alternativ kann über
`EASYPRENT_SETTLEMENT_TEMPLATE` ein anderer Vorlagenpfad angegeben werden.
Absenderdaten können optional über `EASYPRENT_SENDER_NAME`,
`EASYPRENT_SENDER_STREET` und `EASYPRENT_SENDER_CITY` gesetzt werden. Ohne
eigene Absenderkonfiguration wird nur der gespeicherte Organisationsname
eingetragen, da das Datenmodell derzeit keine Organisationsanschrift enthält.

## Annahmen im MVP

- Mehrbenutzerfähigkeit wird fachlich über Organisationen, Nutzer und Rollen vorbereitet.
- Authentifizierung ist noch nicht implementiert.
- Die Abschreibungslogik ist als fachlicher Startpunkt modelliert und rechnet aktuell linear und monatsgenau.

## Qualitätsprüfungen

Lokal läuft derselbe Befehl wie in CI:

```bash
python3 scripts/quality.py
```

Der Qualitätslauf benötigt Python, Node.js und npm; er installiert die
Node-Abhängigkeiten reproduzierbar mit `npm ci --ignore-scripts`, prüft
TypeScript, Vitest und den Vite-Build, gleicht generierte API-Typen ab und
führt die Python-Tests aus. Der installierte Server benötigt Node.js nicht.

Für die vorhandenen Browserprüfungen muss bei installiertem Playwright einmalig
Chromium bereitgestellt werden: `python3 -m playwright install chromium --only-shell`.
