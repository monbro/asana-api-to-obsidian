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
| `report` | Letzten Export-Bericht anzeigen (`--umzug`: nur den Umzugsstand) | – |

```bash
python3 -m src.cli verify --vault ~/Obsidian/Asana
python3 -m src.cli export --vault ~/Obsidian/Asana --dry-run   # nur zeigen, nichts schreiben
python3 -m src.cli export --vault ~/Obsidian/Asana
python3 -m src.cli export --vault ~/Obsidian/Asana --enhance
```

### Optionen von `export`

| Option | Wirkung |
|---|---|
| `--mode mirror\|migrate` | `mirror` (Standard): Kopie von Asana. `migrate`: siehe [Umzug nach Obsidian](#umzug-nach-obsidian) |
| `--dry-run` | Liest aus Asana, schreibt nichts; zeigt den Modus und listet „neu“, „würde aktualisiert“, „würde archiviert“ |
| `--project NAME` | Nur dieses Projekt |
| `--workspace NAME\|GID` | Pflicht, wenn du mehrere Workspaces hast |
| `--include-completed`, `--completed-days N` | Erledigte Tasks aufnehmen (alle bzw. der letzten N Tage) |
| `--include-archived` | Archivierte Projekte nach `_Archive/Projects/` exportieren |
| `--no-completed`, `--no-archived` | Erledigtes bzw. Archiviertes weglassen (im Umzugs-Modus sonst dabei) |
| `--include-history` | Asana-Verlauf als eingeklappten Block |
| `--subtask-depth N` | Eingebettete Unteraufgaben-Ebenen (Standard 2) |
| `--conflict-policy overwrite\|skip\|copy` | Umgang mit lokal bearbeiteten Dateien (Standard `overwrite`, im Umzugs-Modus `skip`) |
| `--apply-archive` | In Asana Entferntes wirklich ins Archiv verschieben |
| `--archive-completed` | Zusätzlich Erledigtes archivieren (mit `--apply-archive`) |
| `--full-resync` | Alle Tasks neu schreiben, Dateien bleiben an ihrem Ort |
| `--rebuild-state` | State aus den Dateien im Vault neu aufbauen |
| `--no-frontmatter` | Kein YAML in Task-Dateien |
| `--requests-per-minute N`, `--max-workers N` | Tempo (Standard 120 und 4) |
| `--config PFAD` | Andere Konfigurationsdatei |
| `--enhance` | Danach den Enhancer ausführen |
| `--debug` | Ausführliches Log |

## Umzug nach Obsidian

Mit `--mode migrate` wird Obsidian das neue Zuhause: Die Dateien gehören dir und sind zum Arbeiten gebaut. Asana wird
auch hier nur gelesen. Alles in den Abschnitten danach beschreibt den Spiegel-Modus, soweit hier nichts anderes steht.

### Ablauf

1. Probelauf in einen **neuen** Ordner. Er zeigt je Projekt, was als Notiz und was als Task eingestuft würde, und
   listet am Ende alle Abschnitte:

   ```bash
   python3 -m src.cli export --vault ~/Obsidian/Zuhause --mode migrate --dry-run
   ```

2. Einstufung bei Bedarf in `<Vault>/.asana2obsidian.toml` anpassen (siehe unten). Zurückgestellte Abschnitte jetzt
   wählen (siehe [Zurückgestellte Abschnitte](#zurückgestellte-abschnitte)): Die Übersichten entstehen beim ersten Lauf.
3. Derselbe Befehl ohne `--dry-run`. Erledigte Tasks und archivierte Projekte kommen mit. Weitere Läufe holen Neues aus
   Asana nach und überschreiben nichts, was du bearbeitet hast.
4. Prüfen, ob alles da ist: `python3 -m src.cli report --vault ~/Obsidian/Zuhause --umzug`. Er nennt fehlende Tasks mit
   Grund, Anhänge (geladen, nur verlinkt, fehlgeschlagen), verbleibende Asana-Links und Dateien, die du bearbeitet hast
   und die in Asana neuer sind. „vollständig“ gilt nur für das, was dieser Lauf geladen hat; Einschränkungen wie
   `--project` stehen daneben.
5. Wenn du Asana nicht mehr benutzt, exportierst du einfach nicht mehr. Einen Abschluss-Befehl gibt es nicht.

### Zurückgestellte Abschnitte

Abschnitte wie „= on Hold“ heißen in jedem Projekt anders, deshalb rät das Tool nicht. Der Probelauf gibt alle Namen als
fertigen Block aus; entferne bei den passenden das `#` und kopiere den Block ans Ende der Konfigurationsdatei:

```toml
[umzug]
hold_sections = [
  # Finding a Job
  "@ToRemember & Hold",  # Vorschlag
  # "Bewerben Leipzig 2024",
]
```

Tasks darin bleiben `status: open`. `Übersicht.base` blendet sie in „Offen je Projekt“, „Offen je Abschnitt“ und „Lange
nicht angefasst“ aus und zeigt sie unter „Zurückgestellt“; im Board stehen die Spalten hinten. Ziehst du eine Karte
heraus, ist der Task sofort wieder normal. Namen, die es nirgends gibt, meldet der Bericht.

Vorhandene `.base`-Dateien ändert das Tool nicht. Nach einer Änderung der Liste löschst du `Übersicht.base` (und bei
Bedarf `Board.base` eines Projekts), der nächste Lauf legt sie neu an, oder du trägst den Namen selbst ein.

Ein Vault gehört zu einem Modus. Ein Lauf im anderen Modus bricht mit Exit-Code 2 ab, ohne etwas zu schreiben.
Hast du den Ordner geleert, beginnt der nächste Lauf von vorn, auch im anderen Modus: Liegt darin keine sichtbare Datei
mehr (versteckte wie `.obsidian` und der State zählen nicht), verwirft das Tool den alten State. Damit
du `--mode migrate` nicht jedes Mal angeben musst, trage `mode = "migrate"` in die Konfigurationsdatei ein.

### Was anders ist

- **Keine geschützten Bereiche:** Die ganze Datei gehört dir. Jede Änderung (auch an `tags`) zählt als Bearbeitung.
  Hat sich der Task in Asana geändert, bleibt die Datei trotzdem unberührt und steht im Bericht. Der neue Stand wird
  dann nicht übernommen; `--conflict-policy copy` legt ihn als zweite Datei daneben.
- **Ohne Asana-Ballast:** keine Statuszeile, kein Details-Block, kein Link „In Asana öffnen“, keine „Eigenen Notizen“.
  `asana_gid` und `asana_url` bleiben im Frontmatter.
- **Ohne Personen:** keine Zuständigen, Follower, Ersteller, Kommentar-Autoren, Personenfelder und kein
  System-Verlauf (`--include-history` hat keine Wirkung); auch in `_Data/` nicht. @-Erwähnungen werden zu Text. Was du
  selbst in Texte geschrieben hast, bleibt. Kommen Personen vor, die nicht zu deinen Konten gehören (`own_accounts`),
  nennt der Bericht ihre Namen.
- **Properties:** je eigenes Feld eine eigene Property (`Aufwand Stunden` → `aufwand_stunden`; bei Namensgleichheit mit
  einer festen Property mit Präfix `feld_`), Asana-Tags als `tags`, dazu `done`, `cover` (erstes Bild), `blocked_by`
  und `blocks` (Abhängigkeiten; je nach Asana-Tarif nicht vorhanden).
- **Wikilinks:** Asana-Links auf exportierte Tasks und Projekte werden zu Wikilinks. Verschiebt das Tool eine Datei,
  passt es die Links in unbearbeiteten Dateien an.
- **`type: note` oder `type: task`:** Eine Notiz hat keinen `status` und fehlt in den To-do-Ansichten. Zuerst zählen
  `note_projects` und `task_projects`; sonst ist eine Notiz ein offener Eintrag ohne Fälligkeit, Start und
  Unteraufgaben mit mindestens `note_min_chars` (300) Zeichen Beschreibung.
- **Unteraufgaben** im Format des Plugins „Tasks“ (`- [ ] Titel 🛫 2026-12-01 📅 2026-12-15`, erledigt mit `✅`).
- **Karten:** `link` (der externe Link, wenn die Beschreibung damit beginnt oder fast nur daraus besteht) und `subtasks`
  (offene/alle direkten Unteraufgaben, z. B. `2/5`). Das Board zeigt `due`, `start`, `link`, `subtasks` und `tags` nur,
  wenn ein offener Task des Projekts sie beim Anlegen hatte.
- **Abschnitte:** Asanas Standard-Abschnitt wird nicht als `section` geschrieben. Diese Tasks stehen in der Spalte
  „None“, dem Eingang des Projekts. Bases zeigt nur Spalten, die in `groupOrder` stehen: Einen Abschnitt, der erst
  später in Asana entsteht, trägst du in `Board.base` selbst ein.
- **Dateinamen:** lesbar statt mit `_` (`beworben: Jobs` → `beworben - Jobs`). Namen über 80 Zeichen werden an einer
  Wortgrenze gekürzt; der volle Name steht als Überschrift und in `aliases`. Gilt nur für neue Dateien.
- **Projektordner:** `Board.base` (Kanban und Tabelle) und eine `README.md` mit Beschreibung, allen Status-Updates,
  den Abschnitten mit der Zahl offener Tasks und dem eingebetteten Board. Im Frontmatter: `projekt_status`
  (`active`; `someday` nach einem Jahr ohne Änderung; `archived`), `offene_tasks`, `abschnitte`. Beide werden nur einmal
  angelegt, die Zahlen sind also der Stand des Exports. Es gibt keine `INDEX.md`.
- **Übersichten:** `Übersicht.base` beginnt mit „Offen je Projekt“ (gruppiert nach Ordner, weil „+ New“ die Property
  `project` leer lässt); `Projekte.base` zeigt die aktiven und alle Projekte.
- **Startseite:** `Start.md` mit „Heute“, „Überfällig“, „Nächste 7 Tage“, aktiven Projekten und zuletzt Geändertem;
  einmal angelegt.
- **Nicht verfügbar:** `enhance`, `--enhance` und `--no-frontmatter`.

### Nach dem Umzug arbeiten

- **Neuer Task:** im Board auf „+ New“. Die Karte erscheint in der Spalte „None“, von dort ziehst du sie weiter.
  Außerhalb des Boards (Dateibaum, „Neue Notiz“) fügst du die Vorlage `_Vorlagen/Task.md` ein (Core-Plugin „Templates“,
  Vorlagenordner `_Vorlagen`). Ohne `type: task` und `status: open` zeigt keine Ansicht die Datei.
- **Erledigen:** `status: completed` setzen, für „Erledigt (30 Tage)“ zusätzlich `done`.
- **Zurückstellen:** die Karte in eine zurückgestellte Spalte ziehen.
- **Verschieben:** Karte ziehen; Obsidian ändert `section`, der Ordner bleibt.
- **Projekt zurückstellen oder abschließen:** `projekt_status` in der `README.md` ändern.

### Obsidian einrichten

- **Kanban:** nativ in Bases ab Obsidian 1.14. Verschiebst du eine Karte, ändert Obsidian `section` in der Datei.
  Erledigte Tasks verschwinden aus dem Board.
- **Kalender:** nicht nativ. Es gibt die Community-Plugins „Calendar Bases“ und „Bases Calendar“. Nach der Installation
  fügst du in `Übersicht.base` eine Ansicht dieses Typs über `due` hinzu. Das Tool legt keine an.
- **Startseite:** Community-Plugin „Homepage“ installieren und auf `Start` zeigen lassen.
- **Smart Connections:** in den Einstellungen die Ordner `_Data`, `_Reports`, `_Backups`, `_Archive` und alle
  `attachments`-Ordner ausschließen.
- **Tasks** (optional): wertet die Daten der Unteraufgaben aus.

Das Tool schreibt nichts unter `.obsidian/`.

### Grenzen

- Ein Task in mehreren Projekten steht nur im Board seines ersten Projekts; in den anderen liegt eine Verweisdatei.
- Wiederholungsregeln von Tasks werden nicht übernommen.
- Nach `--rebuild-state` gilt jede vorhandene Datei als bearbeitet und wird nicht mehr aktualisiert.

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
python3 -m pytest tests/ -q     # 343 Tests, ausschließlich gegen eine Fake-API
```

```
src/
├── cli.py              # Kommandozeile
├── config.py           # Konstanten, ExporterSettings, VaultConfig
├── verify.py           # Prüfungen vor dem Export
├── api/                # client.py (HTTP, read-only), rate_limiter.py
├── export/             # exporter, archiver, writer, run, state, gid_index,
│                       # formatter, frontmatter, zones, lock,
│                       # mode, links, people, classify, overview, hold,
│                       # project_summary, migration_status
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
- Im Spiegel-Modus enthalten Task-Dateien alle Asana-Inhalte inklusive E-Mail-Adressen. Den Vault entsprechend schützen.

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
