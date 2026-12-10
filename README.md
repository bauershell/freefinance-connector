# FreeFinance-Connector für Brainfarm

Der private Connector läuft auf dem Mac und verbindet Codex über MCP mit FreeFinance. Der Original-Checkout liegt unter `/Users/manuel/Workspace/Brainfarm/freefinance-connector`. Buchungstexte, interne Vermerke und Prüfunterlagen für Brainfarm werden auf Deutsch geführt.

## Produktiver Mandant und Parallelbetrieb

Für einen neuen Zugang im Original-Checkout `./.venv/bin/freefinance-setup --production-read-only` starten. Mandantennummer sowie die OAuth-Zugangsdaten des technischen Benutzers in die dafür vorgesehenen Terminalfelder eingeben. Die Einrichtung prüft die österreichische Produktivumgebung und zeigt Namen und Nummer des Mandanten zur Bestätigung an. Anschließend den lokalen MCP-Server neu verbinden und die Umgebung mit `freefinance_status` kontrollieren.

Für den freigegebenen Parallelbetrieb 2026 dient `./.venv/bin/freefinance-setup --enable-2026-parallel`. Die Einrichtung verwendet die vorhandenen Zugangsdaten und prüft den Mandanten erneut. Produktive Eingangsrechnungen werden bei doppelter Buchhaltung sofort gebucht. Der Connector prüft das Beleg-, Rechnungs- bzw. Zahlungsjahr. Jahresübergreifende Sachverhalte sind einzeln abzustimmen.

Für Brainfarm ist 2026 das Reporting von EXAMINA maßgeblich. Geldbewegungen anhand von Konto- und Kartenauszügen feststellen. Teilzahlungen, Gutschriften, Buchungen über Periodengrenzen und sonstige Differenzen im Jahresclearing für die Steuerberatung festhalten. Die Übernahme zum 1. Jänner 2027 setzt die Abstimmung mit EXAMINAs endgültigen Schlussbeständen voraus.

## Originalbelege im FreeFinance-Doku-Archiv

1. Die SHA-256-Prüfsumme des Drive-Originals ermitteln und prüfen, ob dieselbe Datei bereits im Doku-Archiv des Brainfarm-Mandanten liegt. Ein neues Original unverändert direkt ins Archiv hochladen. Einen gemeinsamen Nachweis wie einen Kontoauszug einmal ablegen und für alle zugehörigen Buchungen verwenden.
2. Den zugehörigen Eingangsbeleg, Ausgangsbeleg oder die eigenständige Journalbuchung anhand der FreeFinance-ID auswählen. Bereits vorhandene Verknüpfungen rücklesen und fehlende ergänzen. Bei nachträglicher Ablage die bestehende Buchung verwenden.
3. Den Anhang aus der jeweiligen Buchung öffnen und prüfen, ob er lesbar ist und zum Geschäftsvorfall gehört. Bei Konto- und Kartenauszügen die einzelne Bewegung anhand von Datum, Betrag und Referenz abgleichen. Die SHA-256-Prüfsumme der archivierten Datei mit der des Drive-Originals vergleichen.
4. Drive-Quelle, SHA-256-Prüfsumme, Beleg- oder Journal-ID, Archivdatei-ID, Verknüpfungs-ID und Prüfergebnis in der Archivprüfung festhalten. Bei einem fehlgeschlagenen Upload oder einem fehlenden, falschen oder unlesbaren Anhang die betroffene Zuordnung mit dem konkreten Fehler bis zur erfolgreichen Nachprüfung offen führen.

Für neue Eingangsrechnungen kann der kombinierte MCP-Aufruf das PDF hochladen und mit der Rechnung verknüpfen. Dazu den Archiv-Stammordner mit `dms_root` lesen, den Zielordner mit `dms_folders` prüfen und dessen ID bei der Einrichtung mit `--enable-2026-parallel --dms-folder ID` hinterlegen. Bei HTTP 403 auf den Stammordner das Archivmodul und die Benutzerrechte prüfen. Größere PDFs als 2.000.000 Byte und andere von FreeFinance unterstützte Originalformate direkt über die Oberfläche des Doku-Archivs hochladen. [FreeFinance-Doku-Archiv](https://www.freefinance.at/funktionen/doku-archiv.html) · [REST-API und Dateizuordnungen](https://freefinance-dev.github.io/)

## Funktionen und Belegprüfung

Die Werkzeuge liefern Konfigurationsstatus, Referenzdaten, Belegsuche und lokale Vorgangshistorie. Sie bereiten Lieferanten, Dokumente, Eingangsrechnungen und bereits erfolgte Zahlungen vor und prüfen ausgeführte Vorgänge durch Rücklesen. Das Paket verwendet das MCP Python SDK (`mcp<2`) und die mitgelieferte FreeFinance-V2-Spezifikation. Der Connector selbst benötigt keinen OpenAI-API-Schlüssel. Für Ausgangsrechnungen, Kontoauszüge und den EA-Abgleich stehen daneben die bisherigen Arbeitsabläufe in Gmail, Drive und Sheets zur Verfügung.

Für eine Eingangsrechnung Lieferant, Rechnungsnummer, Datum, Währung, Beträge, Rechnungspositionen und die nachgewiesene Zuordnung der Konten und Steuerschlüssel prüfen. Bei Fremdwährung den historischen Umrechnungskurs belegen. Der Connector validiert die Daten gegen das mitgelieferte OpenAPI-Schema. Die lokale PDF-Grenze beträgt 2.000.000 Byte. Die DMS-Kopie erhält wegen der Eindeutigkeit des Dateinamens einen aus der Prüfsumme abgeleiteten Zusatz. Der ursprüngliche Name bleibt in der Beschreibung erhalten.

Zahlungsvorgänge erfassen eine bereits nachgewiesene Zahlung. Eine Banküberweisung wird dadurch nicht ausgelöst. Für Abschreibungen offener Posten, verrechnete Guthaben und geteilte Zahlungen ist die konkrete Zuordnung zu prüfen. Die Belegreferenz und die eindeutige Bankbewegung schützen vor doppelter Erfassung.

## Zugangsdaten und Vorgangshistorie

Die OAuth-Daten bleiben im macOS-Schlüsselbund. Für die Produktivumgebung verwendet der Connector den Dienst `Brainfarm.FreeFinance.production` mit der Mandantennummer als Kontokennung. Für die Demo lautet der Dienst `Brainfarm.FreeFinance.demo` und das Konto `technical-user`. Zugriffstoken bleiben im Prozessspeicher. Beim ersten Zugriff kann macOS eine Freigabe anfordern.

In `local/config.json` stehen technische Einstellungen wie Mandant, Umgebung, Pfade, Archivziel und Schreibmodus. Mandantennummer und OAuth-Client-ID sind getrennte Kennungen. Zugangsdaten, lokale Datenbank und Belege gehören nicht ins Repository. `local/`, `.venv/` und die installationsabhängige `mcp.json` sind von der Versionsverwaltung ausgenommen.

Die SQLite-Historie reserviert vor einem Schreibzugriff den eindeutigen Vorgang. Ein gespeichertes Ergebnis lässt sich erneut prüfen. Geht nach einer Übermittlung die Antwort verloren, zuerst den Mandanten und die lokale Historie prüfen. Den Vorgang nicht durch Löschen der Historie oder erneutes Anlegen der Rechnung erzwingen. Eine vorhandene Antwort ermöglicht eine Wiederaufnahme durch reines Rücklesen.

## Installation, Tests und Demo

Auf einem neuen Mac eine virtuelle Umgebung mit Python ab Version 3.11 anlegen und darin `python -m pip install -e .` ausführen. Nach einem Umzug des Checkouts oder einer neuen virtuellen Umgebung mit `python scripts/configure_plugin.py` die lokale `mcp.json` erzeugen. Den Server in Codex als lokalen stdio-Prozess einrichten. Code- und Konfigurationsänderungen werden nach Neustart bzw. erneutem Verbinden wirksam. Die installierte Arbeitsanweisung unter `~/.codex/skills/brainfarm-bookkeeping/` ist eine separate Kopie. Ein Git-Push aktualisiert weder den lokalen Prozess noch diese Kopie.

Für Tests im Checkout `./.venv/bin/python -m unittest discover -s tests -v` ausführen. Abgedeckt sind unter anderem parallele Schreibversuche, Duplikaterkennung, Wiederanlauf nach Zeitüberschreitung, Serveranbindung über stdio, Pfadprüfung, geänderte Dateien, Größenlimit, Schemaprüfung, Datumsgrenzen, Fremdwährungsnachweise und Zahlungsbeträge. Der Connector kontrolliert vor der Anmeldung den OAuth-Aussteller und folgt keinen Weiterleitungen.

Für eine separate Demo im Demokonto einen technischen Benutzer einrichten. Im Checkout `./.venv/bin/freefinance-setup` ausführen, anschließend den Server neu verbinden und den Status prüfen. Den vorhandenen DMS-Ordner ermitteln und bei Bedarf den Demomodus mit `--enable-demo-writes` aktivieren. Ein Test-PDF in den konfigurierten Eingang kopieren, Referenzdaten lesen, Vorschlag prüfen und Ergebnis rücklesen. Die lokale produktive Buchhaltung von Brainfarm läuft unabhängig von dieser Demo.

Der Quellcode wird unter `src/` und `skills/` gepflegt. Ein späterer gehosteter Dienst braucht eigene Terminsteuerung, Berechtigungen, Zugangsdatenverwaltung und eine dauerhafte Vorgangshistorie. Lokale Codex-Verbindungen stehen einem solchen Dienst nicht automatisch zur Verfügung.

## Technische Quellen

- [FreeFinance-Entwicklerzugang](https://www.freefinance.com/developer/)
- [Offizielle FreeFinance-Spezifikation, mitgelieferter Stand vom 23. Oktober 2026](https://freefinance-dev.github.io/openapi.json)
- [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/v1/)
- [Codex-Plugins](https://developers.openai.com/plugins/build/plugins)
