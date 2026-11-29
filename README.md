# Asana to Obsidian Vault Exporter

Ein umfassendes Python-Skript zum Exportieren eines kompletten Asana-Workspaces (kostenlos) in eine lokale Obsidian-Vault mit vollständiger Metadaten-Erhaltung, Anhängen und inkrementellen Backups.

## Features

✅ **Vollständiger Workspace-Export**
- Exportiert alle Projekte und Tasks
- Respektiert Asana Free Tier API-Rate-Limits
- Inkrementelle Synchronisation (nur geaenderte Tasks werden aktualisiert)
- Konflikt-Handling bei lokalen Aenderungen (overwrite/skip/copy)

✅ **Strukturierte Markdown-Dateien**
- Jeder Task erhält eine eigene `.md`-Datei
- Obsidian-native Format mit vollständigen Metadaten
- Lesbare Metadata-Sektion statt YAML Frontmatter
- Unterstützung für Custom Fields
- Chronologisch sortierte Kommentare (Stories)
- Eingebettete, kollapsierbare Subtasks

✅ **Vault-Enhancements**
- Smart Tagging (#active, #priority, #client, …)
- Relationship Graph (Wikilinks zwischen verwandten Items)
- Zettelkasten Hub für Wissensquellen
- Client Hub mit Profilen & Outcome-Tracking
- Persönliches Dashboard & Such-Tools

✅ **Git-Ready**
- Automatische `.gitignore` für Medienformate
- State-Tracking für reproduzierbare Läufe

## Projektstruktur

```
project-root/
├── asana_obsidian_exporter.py   # Entry point (Export)
├── enhance_vault.py             # Entry point (Enhancement)
├── verify_setup.py              # Verbindungstest
├── requirements.txt
│
├── src/                         # Alle Quellcode-Module
│   ├── config.py                # Konstanten & ExporterSettings
│   ├── api/
│   │   └── client.py            # AsanaApiClient (HTTP-Schicht)
│   ├── export/
│   │   ├── state.py             # ExportState (inkrementelle Backups)
│   │   ├── formatter.py         # MarkdownFormatter (stateless)
│   │   └── exporter.py          # AsanaExporter (Orchestrierung)
│   ├── vault/
│   │   ├── scanner.py           # VaultScanner (gemeinsames Parsing)
│   │   ├── enhancer.py          # VaultEnhancer (alle Kategorien)
│   │   └── cleanup.py           # VaultCleanup (Bereinigung)
│   └── utils/
│       ├── files.py             # sanitize_filename, safe_delete, …
│       └── logging_config.py    # configure_logging()
│
└── tests/
    ├── conftest.py              # Geteilte Fixtures & Hilfsfunktionen
    ├── test_api_client.py
    ├── test_formatter.py
    ├── test_state.py
    └── test_vault_scanner.py
```

## Installation

### 1. Asana Personal Access Token erstellen

1. Melden Sie sich bei [Asana](https://app.asana.com) an
2. Gehen Sie zu **Einstellungen → Sicherheit → Personal Access Token**
3. Klicken Sie auf **Neuen Token generieren**
4. Kopieren Sie den generierten Token (speichern Sie ihn sicher!)

> **Hinweis:** Der Token hat die vollen Rechte deines Asana-Kontos. Der Schutz vor Änderungen liegt im Code (`ReadOnlySession`).

### 2. Python Environment einrichten

```bash
python3 -m venv venv
source venv/bin/activate  # macOS/Linux
pip install -r requirements.txt
```

## Verwendung

### Export

```bash
# Mit Token als Argument
python3 asana_obsidian_exporter.py \
  --token YOUR_ASANA_TOKEN \
  --vault ~/Obsidian/AsanaExport

# Mit .env Datei (empfohlen)
# .env anlegen: ASANA_TOKEN=your_token
python3 asana_obsidian_exporter.py --vault ~/Obsidian/AsanaExport

# Debug-Modus
python3 asana_obsidian_exporter.py --vault ~/Obsidian/AsanaExport --debug

# Konflikt-Handling bei lokalen Aenderungen
python3 asana_obsidian_exporter.py \
  --vault ~/Obsidian/AsanaExport \
  --conflict-policy overwrite  # overwrite | skip | copy
```

### Vault Enhancement

Hinweis: Enhancements laufen **nach** der Synchronisation und veraendern
die lokal exportierten Dateien fuer eine bessere Obsidian-Nutzung.

Wenn kein `--vault`-Parameter gesetzt ist, nutzt `enhance_vault.py` zuerst `OBSIDIAN_VAULT_PATH` aus der `.env` und kompatibel auch `VAULT_PATH`.

```bash
# Alle Kategorien
python3 enhance_vault.py --vault ~/Obsidian/AsanaExport

# Alle client-bezogenen Kategorien auf einmal
python3 enhance_vault.py \
  --vault ~/Obsidian/AsanaExport \
  --client-categories

# Hinweis: Dabei läuft `client_file_reorganization` zuerst, damit die Ordnerstruktur vor den anderen Client-Schritten angepasst wird.

# Einzelne Kategorie
python3 enhance_vault.py \
  --vault ~/Obsidian/AsanaExport \
  --category smart_tagging

```

### Verfügbare Kategorien

#### Obsidian-Integration

- `smart_tagging` - fügt den exportierten Task-Dateien automatisch sinnvolle Tags hinzu, damit du Inhalte in Obsidian schneller filtern und wiederfinden kannst.
- `relationship_graph` - verlinkt ähnliche oder zusammengehörige Tasks, damit ein Netz aus Wikilinks zwischen verwandten Themen entsteht.
- `project_navigation` - verbessert die `INDEX.md`-Dateien großer Projekte, damit du dich in umfangreichen Projekten schneller orientieren kannst.

#### Wissensbasis

- `zettelkasten` - erstellt für `= Resources 4 Me` einen Wissens-Hub, der Ressourcen thematisch bündelt und verknüpft.
- `coaching_methods` - baut aus Methodik-Notizen ein strukturiertes Handbuch mit den wichtigsten Coaching-Methoden.

#### Client-Werkzeuge

- `client_hub` - erzeugt einen zentralen Client-Hub mit Profilseiten und verlinkten Ressourcen pro Klient.
- `client_outcomes` - legt eine Vorlage bzw. Übersicht an, um Fortschritte, Status und Ergebnisse pro Client zu dokumentieren.
- `client_templates` - erstellt wiederverwendbare Vorlagen für neue Client-Projekte, z. B. für Onboarding, Erstgespräch und Follow-ups.
- `client_file_reorganization` - verschiebt allgemeine Dateien aus `Clients/` in passende Kundenordner, wenn sie eindeutig zugeordnet werden können.

#### Produktivität & Entdeckung

- `personal_dashboard` - erzeugt ein persönliches Dashboard mit Überblick über aktive Aufgaben, Prioritäten, Clients und Quick Links.
- `search_discovery` - erstellt Such- und Entdeckungswerkzeuge, um Inhalte über Facetten, Zufall und Suchhilfen schneller zu finden.
```

### Tests ausführen

```bash
python3 -m pytest tests/ -v
```

## Ausgabestruktur

```
AsanaExport/
├── .asana_export_state.json          # Inkrementalbackup-State
├── .gitignore                         # Git-Filter für Medien
├── Projekt 1/
│   ├── README.md                      # Projektübersicht
│   ├── INDEX.md                       # Task-Liste nach Sektionen
│   ├── Task 1 - Titel.md              # Task mit Metadaten + Stories
│   └── attachments/
│       └── dokument.pdf
└── ...
```

## Inkrementelle Backups

Das Skript speichert den Export-State in `.asana_export_state.json`:

- Bereits exportierte Tasks werden übersprungen
- Bereits heruntergeladene Anhänge werden nicht neu heruntergeladen

```bash
# Alle Tasks neu schreiben (Dateien bleiben an ihrem Ort)
python3 asana_obsidian_exporter.py --vault ~/Obsidian/AsanaExport --full-resync

# State aus den Dateien im Vault neu aufbauen (bei beschädigter State-Datei)
python3 asana_obsidian_exporter.py --vault ~/Obsidian/AsanaExport --rebuild-state
```

Die State-Datei bitte nicht löschen. Verschobene oder umbenannte Task-Dateien findet das Tool über die Asana-GID wieder.
Pro Vault läuft immer nur ein Export (`.asana_export.lock`). Logs liegen unter `_Reports/logs/` (die letzten 20).

Bei `--conflict-policy copy` bleibt das Original erhalten; der Asana-Stand landet in
`<Name> (Asana-Konflikt <Datum Zeit>).md`.

## Lokale Aufräum-Aktionen

Aktionen, die Dateien verschieben, ändern oder löschen, sind standardmäßig Probeläufe. Für den Enhancer verschiebt erst
`python3 enhance_vault.py --category client_file_reorganization --apply` wirklich. Jede echte Aktion wird vorher nach
`_Backups/<Zeitstempel>/` gesichert und in `_Reports/vault-aktionen-<Zeitstempel>.md` protokolliert.

## Frontmatter und Abfragen

Jede Task-Datei beginnt mit YAML-Frontmatter: `asana_gid`, `asana_url`, `type`, `status` (`open`/`completed`), `project`,
`section`, `assignee`, `due`, `start`, `created`, `modified`, `completed_at`, `asana_tags`, `custom_fields`, `tags`, `related`.
Mit `--no-frontmatter` entfällt es in den Task-Dateien.

Beispiele für das Obsidian-Plugin Dataview:

```text
TABLE due, assignee FROM "" WHERE type = "task" AND status = "open" AND due <= date(today) + dur(7 days) SORT due
```

```text
TABLE project, section FROM "" WHERE type = "task" AND status = "open" AND assignee = null
```

### Eigene Notizen

Am Ende jeder Task-Datei steht der Abschnitt „Eigene Notizen“. Was zwischen `<!-- user:start -->` und `<!-- user:end -->`
steht, bleibt bei jedem Export erhalten. Der Enhancer schreibt nur zwischen die `enhancer`-Marker und in die Felder
`tags` und `related`. Alle anderen Änderungen gelten als lokale Bearbeitung (`--conflict-policy`).

## API-Rate-Limiting

- **Globales Limit**: 120 Requests/Minute über alle Threads, höchstens 4 gleichzeitig (`--requests-per-minute`)
- **Retries**: bis zu 6 Versuche bei 429, 5xx, Timeouts und Verbindungsfehlern (`Retry-After` wird beachtet)
- **Exit-Codes**: 0 = ok, 1 = teilweise fehlgeschlagen, 2 = abgebrochen, 130 = unterbrochen; Details in `.asana_export_summary.json`
- **Pagination**: Batch-Abruf mit max. 100 Items pro Request
- **Timeout-Handling**: 30s Timeout pro Request

## Architektur-Hinweise

| Schicht | Klasse | Verantwortlichkeit |
|---------|--------|-------------------|
| HTTP | `AsanaApiClient` | Rate-Limiting, Pagination, Fehlerbehandlung |
| State | `ExportState` | Persistenz inkrementeller Backup-State |
| Format | `MarkdownFormatter` | Stateless: Input-Dict → Markdown-String |
| Export | `AsanaExporter` | Orchestrierung aller Schichten |
| Scan | `VaultScanner` | Gemeinsames Vault-Parsing |
| Enhance | `VaultEnhancer` | Post-Export-Anreicherung |
| Cleanup | `VaultCleanup` | Bereinigung (dry_run=True Standard) |

**Dependency-Reihenfolge** (keine zirkulären Importe):
`utils` ← `config` ← `api` ← `export` ← `vault`

## Fehlerbehebung

### "Failed to authenticate"
- Token überprüfen: `echo $ASANA_TOKEN`
- Token-Gültigkeit auf asana.com prüfen

### "No projects found"
- Asana-Account hat keine Projekte
- Token hat keine Projektlese-Berechtigung

### API Timeouts
- `--requests-per-minute` verringern
- Internetverbindung prüfen

## Sicherheitshinweise

- Das Tool greift auf Asana ausschließlich lesend zu. Schreibende Anfragen werden im Code blockiert (`ReadOnlySession`).
- Speichern Sie Tokens nicht im Git-Repository
- Verwenden Sie `.env` (in `.gitignore` enthalten)
- `VaultCleanup`-Methoden löschen standardmäßig nichts (`dry_run=True`)

## Changelog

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
