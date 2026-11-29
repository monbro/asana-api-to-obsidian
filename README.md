# Asana to Obsidian Vault Exporter

> **Nur lesend:** Das Tool verändert in Asana nie etwas. Erlaubt sind ausschließlich `GET` und `HEAD`; jede schreibende
> Anfrage wird im Code blockiert (`ReadOnlySession`).

Exportiert einen Asana-Workspace in einen Obsidian-Vault: eine Markdown-Datei pro Task mit Frontmatter, Kommentaren,
Unteraufgaben und Anhängen, wiederholbar und inkrementell.

## Installation

Benötigt Python 3.11 oder neuer.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Asana Personal Access Token erstellen

1. Bei [Asana](https://app.asana.com) anmelden
2. **Einstellungen → Sicherheit → Personal Access Token** (Developer Console)
3. **Neuen Token generieren** und sicher speichern
4. In `.env` eintragen (siehe `.env.example`): `ASANA_TOKEN=…`

> **Hinweis:** Der Token hat die vollen Rechte deines Asana-Kontos. Der Schutz vor Änderungen liegt im Code (`ReadOnlySession`).

## Verwendung

Alles läuft über `python3 -m src.cli <befehl>`. `--vault` kann entfallen, wenn `OBSIDIAN_VAULT_PATH` gesetzt ist.

| Befehl | Zweck | Kurzform |
|---|---|---|
| `verify` | Einrichtung und API-Zugriff prüfen | `python3 verify_setup.py` |
| `export` | Aus Asana exportieren | `python3 asana_obsidian_exporter.py` |
| `enhance` | Vault anreichern | `python3 enhance_vault.py` |
| `report` | Letzten Export-Bericht anzeigen | – |

```bash
python3 -m src.cli verify --vault ~/Obsidian/Asana
python3 -m src.cli export --vault ~/Obsidian/Asana --dry-run   # nur zeigen, nichts schreiben
python3 -m src.cli export --vault ~/Obsidian/Asana
python3 -m src.cli export --vault ~/Obsidian/Asana --enhance
```

### Optionen von `export`

| Option | Wirkung |
|---|---|
| `--dry-run` | Liest aus Asana, schreibt nichts; listet „neu“, „würde aktualisiert“, „würde archiviert“ |
| `--project NAME` | Nur dieses Projekt |
| `--workspace NAME\|GID` | Pflicht, wenn du mehrere Workspaces hast |
| `--include-completed`, `--completed-days N` | Erledigte Tasks aufnehmen (alle bzw. der letzten N Tage) |
| `--include-archived` | Archivierte Projekte nach `_Archive/Projects/` exportieren |
| `--include-history` | Asana-Verlauf als eingeklappten Block |
| `--subtask-depth N` | Eingebettete Unteraufgaben-Ebenen (Standard 2) |
| `--conflict-policy overwrite\|skip\|copy` | Umgang mit lokal bearbeiteten Dateien (Standard `overwrite`) |
| `--apply-archive` | In Asana Entferntes wirklich ins Archiv verschieben |
| `--archive-completed` | Zusätzlich Erledigtes archivieren (mit `--apply-archive`) |
| `--full-resync` | Alle Tasks neu schreiben, Dateien bleiben an ihrem Ort |
| `--rebuild-state` | State aus den Dateien im Vault neu aufbauen |
| `--no-frontmatter` | Kein YAML in Task-Dateien |
| `--requests-per-minute N`, `--max-workers N` | Tempo (Standard 120 und 4) |
| `--config PFAD` | Andere Konfigurationsdatei |
| `--enhance` | Danach den Enhancer ausführen |
| `--debug` | Ausführliches Log |

## Was im Vault landet

```
Vault/
├── Projekt/
│   ├── README.md                 # Beschreibung, Owner, letztes Status-Update
│   ├── INDEX.md                  # offene Tasks nach Sektionen
│   ├── Task.md
│   └── attachments/
├── _My Tasks/                    # eigene Tasks ohne Projekt
├── _Archive/                     # Entferntes, Erledigtes, archivierte Projekte
├── _Backups/                     # Sicherungen vor Verschieben und Überschreiben
├── _Data/                        # vollständige Asana-Daten je Task (JSON)
├── Übersicht.base                # Tabellen für Obsidians „Bases“
├── _Reports/                     # Export-Report.md, history/, logs/, Aktionsprotokolle
├── .asana_export_state.json      # State (nicht löschen)
├── .asana_export_summary.json
└── .gitignore
```

Ein Task liegt als Datei in seinem ersten exportierten Projekt. In den weiteren Projekten steht eine kleine Referenzdatei
mit Link dorthin. Alle Wikilinks sind vault-relativ.

### Frontmatter und Abfragen

Felder: `asana_gid`, `asana_url`, `type` (`task`/`reference`/`project`/`hub`), `status` (`open`/`completed`/`removed`),
`project`, `section`, `assignee`, `due`, `start`, `created`, `modified`, `completed_at`, `asana_tags`, `custom_fields`,
`tags`, `related`. Felder ohne Wert werden weggelassen.

`Übersicht.base` zeigt offene Tasks je Projekt, Überfälliges, die nächsten 7 Tage und Erledigtes. Dafür muss in
Obsidian unter „Core plugins“ **Bases** aktiv sein. Die Datei wird nur einmal angelegt; deine Änderungen bleiben.
Um sie neu erzeugen zu lassen, lösche sie.

Für ein ruhigeres Bild in Obsidian: „Show inline title“ ausschalten (der Titel steht schon in der Datei) und
„Properties in document“ auf „Hidden“ stellen.

Beispiele für das Plugin Dataview:

```text
TABLE due, assignee FROM "" WHERE type = "task" AND status = "open" AND due <= date(today) + dur(7 days) SORT due
```

```text
TABLE project, section FROM "" WHERE type = "task" AND status = "open" AND assignee = null
```

### Eigene Notizen und lokale Änderungen

Am Ende jeder Task-Datei steht „Eigene Notizen“. Was zwischen `<!-- user:start -->` und `<!-- user:end -->` steht, bleibt
bei jedem Export erhalten. Der Enhancer schreibt nur zwischen die `enhancer`-Marker und in `tags` und `related`.

Alle anderen Änderungen gelten als lokale Bearbeitung: `overwrite` ersetzt sie (die vorherige Fassung wird nach
`_Backups/` kopiert und im Bericht genannt), `skip` lässt die Datei in Ruhe, `copy`
behält das Original und schreibt den Asana-Stand nach `<Name> (Asana-Konflikt <Datum Zeit>).md`.

Verschobene oder umbenannte Task-Dateien findet das Tool über die Asana-GID wieder.

Die `README.md` eines Projektordners erzeugt das Tool bei jedem Lauf neu. Eigene Notizen dort gehen verloren.

Anhänge, die in Asana hochgeladen wurden, werden heruntergeladen. Anhänge aus Google Drive, Dropbox und anderen
Diensten erscheinen nur als Link.

Aufbau einer Datei: [SUBTASK_FORMAT_EXAMPLE.md](SUBTASK_FORMAT_EXAMPLE.md).

## Archiv-Logik

Lokal wird nichts gelöscht, was du geschrieben hast. Ohne `--apply-archive` stehen die Kandidaten nur im Bericht.

| In Asana | Ziel |
|---|---|
| Task gelöscht | `_Archive/Removed in Asana/<Projekt>/`, `status: removed` |
| Task aus allen exportierten Projekten entfernt | `_Archive/Not in exported projects/<Projekt>/` |
| Task nicht mehr in einem Zweitprojekt | Referenzdatei nach `_Archive/Removed in Asana/<Projekt>/` |
| Task erledigt (mit `--archive-completed`) | `_Archive/Completed/<Projekt>/` |
| Projekt archiviert oder gelöscht | Ordner nach `_Archive/Projects/` |

Wechselt ein Task das Projekt, wandert seine Datei mit (außer du hast sie selbst woanders einsortiert). Taucht ein
archivierter Task oder ein Projekt wieder auf, kommt es zurück. Projekte, deren Task-Liste nicht vollständig geladen
werden konnte, werden nie ausgewertet.

## Bericht, Fehler und Exit-Codes

Nach jedem Lauf: `_Reports/Export-Report.md` (die letzten 10 unter `history/`) mit Zählern, Fehlern, Konfliktkopien und
Archiv-Aktionen. Fehlgeschlagene Tasks werden beim nächsten Lauf erneut versucht.

| Exit-Code | Bedeutung |
|---|---|
| 0 | ok |
| 1 | teilweise fehlgeschlagen |
| 2 | abgebrochen (z. B. Token ungültig, Konfiguration, anderer Lauf aktiv) |
| 130 | unterbrochen (State ist gespeichert) |

API-Verhalten: höchstens 120 Requests/Minute und 4 gleichzeitig, bis zu 6 Versuche bei 429, 5xx, Timeouts und
Verbindungsfehlern. Pro neuem oder geändertem Task fallen mehrere Requests an (Details, Unteraufgaben, Kommentare,
Anhänge, Kommentare und Anhänge zusätzlich je Unteraufgabe); ein erster Export großer Workspaces dauert entsprechend lange.

## Vault anreichern

```bash
python3 -m src.cli enhance --vault ~/Obsidian/Asana --dry-run    # zeigt Diffs, schreibt nichts
python3 -m src.cli enhance --vault ~/Obsidian/Asana
python3 -m src.cli enhance --vault ~/Obsidian/Asana --category smart_tagging
python3 -m src.cli enhance --vault ~/Obsidian/Asana --client-categories --apply
```

Zwei Läufe hintereinander ergeben dieselben Dateien. Vorlagen und der Outcomes-Tracker werden nur einmal angelegt und
danach nicht mehr überschrieben.

### Verfügbare Kategorien

#### Obsidian-Integration

- `smart_tagging` - fügt den exportierten Task-Dateien automatisch sinnvolle Tags hinzu, damit du Inhalte in Obsidian schneller filtern und wiederfinden kannst.
- `relationship_graph` - verlinkt ähnliche oder zusammengehörige Tasks, damit ein Netz aus Wikilinks zwischen verwandten Themen entsteht.
- `project_navigation` - verbessert die `INDEX.md`-Dateien großer Projekte, damit du dich in umfangreichen Projekten schneller orientieren kannst.

#### Wissensbasis

- `zettelkasten` - erstellt für das Ressourcen-Projekt einen Wissens-Hub, der Ressourcen thematisch bündelt und verknüpft.
- `coaching_methods` - baut aus Methodik-Notizen ein strukturiertes Handbuch mit den wichtigsten Coaching-Methoden.

#### Client-Werkzeuge

- `client_hub` - erzeugt einen zentralen Client-Hub mit Profilseiten und verlinkten Ressourcen pro Klient.
- `client_outcomes` - legt eine Vorlage bzw. Übersicht an, um Fortschritte, Status und Ergebnisse pro Client zu dokumentieren.
- `client_templates` - erstellt wiederverwendbare Vorlagen für neue Client-Projekte, z. B. für Onboarding, Erstgespräch und Follow-ups.
- `client_file_reorganization` - verschiebt allgemeine Dateien aus dem Client-Projekt in passende Kundenordner. Nur mit `--category` oder `--client-categories`; wirklich verschoben wird erst mit `--apply`.

#### Produktivität & Entdeckung

- `personal_dashboard` - erzeugt ein persönliches Dashboard mit Überblick über aktive Aufgaben, Clients, Quick Links und Dataview-Abfragen für Fälliges.
- `search_discovery` - erstellt Such- und Entdeckungswerkzeuge, um Inhalte über Facetten, Zufall und Suchhilfen schneller zu finden.
```

## Konfigurationsdatei

Optional `<Vault>/.asana2obsidian.toml` (oder `--config`). Sie legt fest, welche Projekte als aktiv, Client-, Methoden-,
Lern- und Ressourcen-Projekte gelten, dazu die Schwellwerte für verwandte Einträge. Vorlage mit allen Standardwerten:
[docs/asana2obsidian.example.toml](docs/asana2obsidian.example.toml).

## Regelmäßige Läufe (macOS)

1. [docs/launchd/de.example.asana2obsidian.plist](docs/launchd/de.example.asana2obsidian.plist) nach
   `~/Library/LaunchAgents/` kopieren und die Pfade anpassen.
2. `launchctl load ~/Library/LaunchAgents/de.example.asana2obsidian.plist`

Logs liegen unter `<Vault>/_Reports/logs/` (die letzten 20). Die Datei `.asana_export.lock` verhindert, dass zwei Exporte
gleichzeitig laufen; ein verwaistes Lock wird automatisch übernommen.

## Entwicklung

```bash
python3 -m pytest tests/ -q     # 229 Tests, ausschließlich gegen eine Fake-API
```

```
src/
├── cli.py              # Kommandozeile
├── config.py           # Konstanten, ExporterSettings, VaultConfig
├── verify.py           # Prüfungen vor dem Export
├── api/                # client.py (HTTP, read-only), rate_limiter.py
├── export/             # exporter, archiver, writer, run, state, gid_index,
│                       # formatter, frontmatter, zones, lock
├── vault/              # scanner, enhancer, cleanup, safety
└── utils/              # files, logging_config
tests/                  # inkl. fakes/fake_asana.py
```

Regeln für KI-Agenten: [CLAUDE.md](CLAUDE.md). Offene Punkte: [docs/TODO.md](docs/TODO.md).

## Fehlerbehebung

- **401 / „Invalid token“**: Token prüfen (`python3 -m src.cli verify`).
- **„Choose one workspace“**: `--workspace` angeben; die Liste steht in der Meldung.
- **„This vault belongs to workspace …“**: Pro Workspace einen eigenen Vault verwenden.
- **„State-Datei beschädigt“**: `--rebuild-state`.
- **Viele 429 oder Timeouts**: `--requests-per-minute` verringern.

## Sicherheitshinweise

- Das Tool greift auf Asana ausschließlich lesend zu. Schreibende Anfragen werden im Code blockiert (`ReadOnlySession`).
- Token nicht ins Git-Repository; `.env` steht in `.gitignore`.
- Der Token wird nur an `https://app.asana.com` gesendet, nicht an Datei-Speicher.
- Verschiebende und löschende Aktionen sind standardmäßig Probeläufe und sichern vorher nach `_Backups/`.
- Task-Dateien enthalten alle Asana-Inhalte inklusive E-Mail-Adressen. Den Vault entsprechend schützen.

## Changelog

### v3.0.0 (2026-11-29)
- Asana ausschließlich lesend; Schreibfunktionen entfernt
- Zuverlässiger Export: Retries, atomarer State, keine Duplikate, keine still fehlenden Daten
- YAML-Frontmatter, geschützte Notiz-Bereiche, korrekte vault-relative Links
- Archiv für Gelöschtes und Verschobenes, Lauf-Bericht, Probelauf
- Einheitliche Kommandozeile, Konfigurationsdatei
- Mehr Daten: eigene Tasks ohne Projekt, archivierte Projekte, Status-Updates, Verlauf
- Enhancer wiederholbar, mit besserer Ähnlichkeit

### v2.0.0 (2026-03)
- Vollständige Refaktorierung in `src/`-Package-Struktur
- Duplikat-Scanner-Logik in `VaultScanner` konsolidiert
- 10 Cleanup-Skripte in `VaultCleanup` zusammengeführt
- Beide Enhancement-Skripte zu `VaultEnhancer` vereint
- `MarkdownFormatter` vollständig stateless (testbar ohne Mocks)
- Alle destruktiven Operationen mit `dry_run=True` Standard
- `safe_delete()` als einzige Funktion mit `unlink()`-Aufruf
- 47 Unit-Tests hinzugefügt

### v1.0.0 (2026-02-20)
- Initial Release
- Vollständiger Workspace-Export
- Inkrementelle Backups
- Anhang-Download
- Custom Fields Support
- Stories/Comments Integration
