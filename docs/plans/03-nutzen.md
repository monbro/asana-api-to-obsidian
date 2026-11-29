# Plan 03: Nutzen des Exports in Obsidian

Stand: 2026-11-29 · Voraussetzung: Plan 01 erledigt; Abhängigkeiten zu Plan 02 stehen bei jeder Aufgabe · Regeln: siehe [README.md](README.md)

## Ziel

Der Vault bildet den Stand in Asana richtig ab (auch Löschungen und Erledigtes), lässt sich in Obsidian abfragen
(Frontmatter für Dataview/Bases), hat keine toten Links und ist bequem zu bedienen.

## Entscheidungen des Users (2026-11-29, verbindlich)

| Thema | Entscheidung |
|---|---|
| Asana verändern | Nie. Nur lesen (Plan 01). |
| YAML-Frontmatter | Ja, als Standard. Die lesbare Metadaten-Sektion im Text bleibt zusätzlich. Abschaltbar mit `--no-frontmatter`. |
| In Asana gelöschte Tasks | Lokal ins Archiv verschieben, nie löschen. |
| Bestehender Vault | Keiner. Frischer Export, keine Migration. |
| Konfigurierbarkeit für fremde Vaults | Vorerst persönliche Nutzung, daher spät (N9). |

## Reihenfolge

| Phase | Plan 03 | Plan 02 in derselben Phase |
|---|---|---|
| 1 | N5 | R17, R5, R4, R1, R8 |
| 2 | N3 | R9, R2, R3, R11a |
| 3 | **N2** (gemeinsam mit R10) | R10 |
| 4 | N1, N4 | R6, R7, R12–R16 |
| 5 | N6, N7, N8 | – |
| 6 | N9, N10 | – |

Plan 02 hat innerhalb einer Phase Vorrang.

---

## Phase 1

### N5 – Lauf-Bericht im Vault

- [x] erledigt · Abhängig von: Plan 02/R8

Erledigt: 2026-11-29, `format_export_report()`, History mit 10 Dateien; `SKIP_DIRS` enthält zusätzlich die Enhancer-Ordner.

1. Nach jedem Lauf `<vault>/_Reports/Export-Report.md` schreiben (überschreiben). Inhalt: Zeitpunkt, Dauer, Ergebnis
   (`OK`/`PARTIAL`/…), Zähler (neu, aktualisiert, unverändert, übersprungen, archiviert, Referenzen, Attachments),
   API-Zähler (Requests, Retries, 429), Tabelle der Fehler (Task als Wikilink, falls Datei existiert, plus Asana-Link),
   Tabelle der Konfliktkopien (Links).
2. Zusätzlich `<vault>/_Reports/history/Export-Report-<YYYYMMDD-HHMMSS>.md`. Nur die letzten 10 behalten.
3. Formatierung als neue Methode `MarkdownFormatter.format_export_report(summary: dict) -> str`. Eingabe ist dasselbe Dict wie
   `.asana_export_summary.json`.
4. In `src/config.py` `SKIP_DIRS = frozenset({"_Reports", "_Archive", "_Backups"})` einführen. `VaultScanner.scan_vault()` und
   `scan_vault_by_project()` überspringen diese Ordner (zusätzlich zu Ordnern, die mit `.` beginnen).
   Nicht pauschal alle Ordner mit `_` überspringen: Asana-Projekte wie „_ Next“ werden zu Projektordnern, die mit `_` beginnen.

**Tests:** Formatter-Test mit Beispiel-Summary. Flow-Test: Report existiert nach Lauf, History enthält höchstens 10 Dateien.
Scanner-Test: `_Reports` wird übersprungen, ein Projektordner `_ Next` nicht.

---

## Phase 2

### N3 – Korrekte Links

- [x] erledigt · Abhängig von: Plan 02/R2, R3

Erledigt: 2026-11-29, Vault-relative Links in Export, Enhancer und Cleanup; `assert_no_dead_links`. Referenzen und Indizes entstehen erst nach allen Tasks.

**Problem:**
- `MarkdownFormatter.format_project_index()` verlinkt `[[sanitize_filename(task_name)]]` statt des tatsächlichen Dateinamens.
  Bei `_1`-Suffixen oder gleichnamigen Tasks in verschiedenen Projekten zeigt der Link falsch oder ins Leere.
- `format_reference_file()` verlinkt `[[../Ordner/Datei|…]]`. Obsidian löst `../` in Wikilinks nicht auf.
- Related-Items im Enhancer (`VaultEnhancer._add_relationship_links()`) verlinken nur den Dateinamen, was bei gleichen Namen mehrdeutig ist.

**Umsetzen:**
1. Alle Wikilinks auf Dateien im Vault verwenden den vault-relativen Pfad ohne `.md`: `[[Projekt/Datei|Anzeigename]]`.
2. `format_project_index()` bekommt zusätzlich `paths: Dict[str, str]` (GID → vault-relativer Pfad) und verlinkt darüber.
   Tasks ohne Datei (z. B. Export fehlgeschlagen) erscheinen als Text mit Asana-Link statt als Wikilink.
3. `format_reference_file()` bekommt den vault-relativen Pfad der Haupt-Datei übergeben.
4. Enhancer-Links ebenso über den vault-relativen Pfad (`task["path"].relative_to(vault_path)`).
5. Testhelfer `assert_no_dead_links(vault_path)` in `tests/conftest.py`: findet alle `[[…]]` und `![[…]]`, löst sie
   vault-relativ auf (`.md` ergänzen, falls keine Endung) und meldet Ziele, die nicht existieren.

**Tests:** `assert_no_dead_links` nach dem Flow-Test aus Plan 02/R17 und nach einem Lauf mit gleichnamigen Tasks und einem Multi-Projekt-Task.

---

## Phase 3

### N2 – YAML-Frontmatter

- [x] erledigt · Abhängig von: Plan 02/R2 · gemeinsam mit Plan 02/R10 umsetzen

Erledigt: 2026-11-29, `src/export/frontmatter.py`. `--no-frontmatter` gilt nur für Task-Dateien; Referenzen und `README.md` behalten Frontmatter (Referenzen brauchen es zur Erkennung). Hinweis für N7: `_find_related_items()` findet bei echten Exporten praktisch nichts. README-Abschnitt ergänzt.

**Problem:** Status, Fälligkeit, Assignee, Sektion und Custom Fields stehen nur als Markdown-Tabellen und -Listen im Text.
`VaultScanner._parse_task()` liest sie per Regex zurück. In Obsidian lassen sie sich nicht abfragen.

**Umsetzen:**
1. `PyYAML>=6.0` in `requirements.txt` aufnehmen.
2. Neues Modul `src/export/frontmatter.py`:
   - `build_task_frontmatter(task: dict, project_name: str, section: Optional[str]) -> dict`
   - `render_frontmatter(data: dict) -> str`: `yaml.safe_dump(data, allow_unicode=True, sort_keys=False)` zwischen `---`-Zeilen.
   - `parse_frontmatter(text: str) -> Tuple[dict, str]`: gibt Daten und Rest-Text zurück. Kein Frontmatter → `({}, text)`.
3. Felder für Tasks (genau diese Reihenfolge, leere Werte als `null`):

   | Feld | Quelle | Typ |
   |---|---|---|
   | `asana_gid` | `gid` | String (immer als String, nie als Zahl) |
   | `asana_url` | `permalink_url` | String |
   | `type` | `"task"` / `"reference"` / `"project"` | String |
   | `status` | `completed` → `"completed"`, sonst `"open"`; Archiv → `"removed"` (N1) | String |
   | `project` | Projektname | String |
   | `section` | `memberships[0].section.name` | String |
   | `assignee` | `assignee.name` | String |
   | `due` | `due_on` oder Datumsteil von `due_at` | Datum `YYYY-MM-DD` |
   | `start` | `start_on` | Datum |
   | `created` | `created_at` | ISO-Zeitstempel |
   | `modified` | `modified_at` | ISO-Zeitstempel |
   | `completed_at` | `completed_at` | ISO-Zeitstempel |
   | `asana_tags` | `tags[].name` | Liste |
   | `custom_fields` | `custom_fields[]` → `{name: display_value}` | Map |
   | `tags` | vom Enhancer gepflegt; Exporter schreibt anfangs `["asana"]` | Liste |
   | `related` | vom Enhancer gepflegt; Exporter schreibt `[]` | Liste |

4. Beim Re-Export übernimmt der Exporter `tags` und `related` aus der vorhandenen Datei (wie die Zonen in R10).
   Diese beiden Felder gehen nicht in den Content-Hash ein.
5. `MarkdownFormatter.format_task_markdown()` stellt das Frontmatter an den Anfang. `format_reference_file()` und
   `format_project_readme()` nutzen dasselbe Modul (`type: reference` bzw. `type: project`).
6. `--no-frontmatter` (CLI) und `ExporterSettings.frontmatter: bool = True`.
7. `VaultScanner._parse_task()` liest Werte zuerst aus dem Frontmatter und fällt nur ohne Frontmatter auf die Regex zurück.
8. `VaultEnhancer._add_tags_to_file()` schreibt Tags ins Frontmatter-Feld `tags` (ohne `#`), nicht mehr in den Text.
9. Plan 02/R2: `GidIndex` liest `asana_gid` aus dem Frontmatter.
10. README: Abschnitt „Frontmatter und Abfragen“ mit zwei Beispiel-Abfragen für Dataview, z. B.:
    ```text
    TABLE due, assignee FROM "" WHERE type = "task" AND status = "open" AND due <= date(today) + dur(7 days) SORT due
    ```

**Tests:**
- Task-Namen und Custom-Field-Werte mit `:`, `#`, `"`, `'`, `---`, Zeilenumbruch, Emoji, Umlauten → `parse_frontmatter(render_frontmatter(x)) == x`.
- `asana_gid` bleibt String, auch wenn sie nur aus Ziffern besteht.
- Scanner liest Frontmatter-Werte. Alte Scanner-Tests anpassen, falls nötig.
- Re-Export behält `tags` und `related`.

---

## Phase 4

### N1 – Gelöschte, verschobene und erledigte Tasks abbilden

- [x] erledigt · Abhängig von: Plan 02/R5, R2, R3, R7, R14, N2

Erledigt: 2026-11-29, `src/export/archiver.py`. Zusätzlich: Workspace wird im State gemerkt (sonst sähe alles gelöscht aus); archivierte Projekte wandern als ganzer Ordner mit angepassten Links und kommen bei Reaktivierung zurück.

**Problem:** Der Exporter fügt nur hinzu und aktualisiert. Ein in Asana gelöschter oder verschobener Task bleibt lokal unverändert
stehen und wirkt aktuell.

**Umsetzen:**
1. Nur für Projekte, deren Task-Liste in diesem Lauf **vollständig** geladen wurde (Plan 02/R5). Fehlgeschlagene Projekte nie auswerten.
2. Kandidaten = GIDs im State, deren Projekt ausgewertet wurde, die aber in keiner geladenen Task-Liste vorkommen.
3. Pro Kandidat `get_task_details(gid)`:
   - `None` (404) → gelöscht: Datei nach `<vault>/_Archive/Removed in Asana/<Projektordner>/<Dateiname>` verschieben,
     Frontmatter `status: removed`, `removed_detected_at: <YYYY-MM-DD>`. State-Eintrag behalten mit `archived: true`.
   - Task existiert in anderem, exportiertem Projekt → wird dort ohnehin exportiert (über R2 wird die vorhandene Datei gefunden
     und an den richtigen Projektordner verschoben). Verschiebung im Report vermerken.
   - Task existiert, aber in keinem exportierten Projekt (z. B. Projekt archiviert oder Task aus allen Projekten entfernt) →
     wie gelöscht behandeln, aber Ordner `_Archive/Not in exported projects/` und `status` unverändert lassen.
4. Erledigte Tasks: Ist `completed` und das neue CLI-Flag `--archive-completed` gesetzt, Datei nach `_Archive/Completed/<Projektordner>/`
   verschieben. Ohne Flag bleibt sie im Projekt (Status steht im Frontmatter).
5. Archivierte Asana-Projekte (`archived: true`, sie erscheinen nicht in `get_projects()`): Ist ein Projektordner im Vault nur mit
   archivierten Tasks belegt, ganzen Ordner nach `_Archive/Projects/` verschieben.
6. Alle Verschiebungen über die abgesicherten Funktionen aus Plan 02/R14 (Backup, Protokoll).
7. Standard ist Dry-Run: Kandidaten erscheinen im Report (N5) unter „Würde archiviert“. Verschoben wird erst mit `--apply-archive`.
8. Referenzdateien (Plan 02/R3), deren Task nicht mehr im jeweiligen Projekt liegt, werden ebenfalls archiviert.

**Tests:**
- `test_deleted_task_reported_in_dry_run` (nichts verschoben).
- `test_deleted_task_archived_with_apply`.
- `test_failed_project_is_not_evaluated` (Paginierungsfehler → nichts archiviert).
- `test_moved_task_follows_project`.
- `test_archive_completed_flag`.

### N4 – Einheitliche Kommandozeile

- [x] erledigt · Abhängig von: Plan 02/R8, R11a, R2

Erledigt: 2026-11-29, `src/cli.py`, dünne Wrapper, `VaultWriter` für `--dry-run`. `verify` nutzt den Read-only-Client; die alte Token-Formatprüfung (lehnte echte Tokens ab) ist entfernt.

1. Neues Modul `src/cli.py` mit `argparse`-Unterbefehlen, aufrufbar mit `python3 -m src.cli <befehl>`:
   - `export` – alle bisherigen Optionen von `asana_obsidian_exporter.py` plus `--dry-run`, `--full-resync`, `--rebuild-state`,
     `--apply-archive`, `--archive-completed`, `--no-frontmatter`, `--requests-per-minute`, `--enhance`.
   - `enhance` – Optionen von `enhance_vault.py` plus `--dry-run`/`--apply` (Plan 02/R14).
   - `verify` – ruft die Prüfungen aus `verify_setup.py` auf.
   - `report` – gibt den letzten `_Reports/Export-Report.md` im Terminal aus.
2. `asana_obsidian_exporter.py`, `enhance_vault.py`, `verify_setup.py` bleiben als dünne Wrapper, die `src.cli.main()` mit dem
   passenden Unterbefehl aufrufen. Keine eigene Logik mehr darin.
3. `export --dry-run`: läuft komplett, liest von Asana, schreibt aber **keine** Datei im Vault (auch keinen State, kein `.gitignore`,
   keinen Report). Ausgabe im Terminal: Listen „neu“, „würde aktualisiert“, „würde archiviert“. Umsetzung über ein `writer`-Objekt
   im Exporter, das in diesem Modus nur protokolliert.
4. `export --enhance`: nach erfolgreichem Export (`OK` oder `PARTIAL`) `VaultEnhancer.run_all()` ausführen.
5. Fortschritt ohne neue Abhängigkeit: pro Projekt eine Log-Zeile „Projekt x/y: <Name>“ und alle 25 Tasks „Tasks n/m“.
6. README: Beispiel für einen regelmäßigen Lauf mit `launchd` (plist-Vorlage unter `docs/launchd/`), Log-Pfad, Hinweis auf das Lockfile (R16).

**Tests:** `test_dry_run_writes_nothing` (Verzeichnisinhalt und mtimes vor und nach dem Lauf identisch). CLI-Parsing-Tests pro Unterbefehl.
Wrapper-Skripte rufen `src.cli.main` auf (Mock).

---

## Phase 5

### N6 – Mehr Daten aus Asana (nur lesend)

- [x] erledigt · Abhängig von: N4

Erledigt: 2026-11-29, Alle sechs Punkte. Endpunkte gegen die Asana-Doku geprüft; nicht verfügbare Status-Updates (402/403/404) zählen nicht als Fehler. Projektbeschreibung kommt aus `notes` (vorher fälschlich `description`).

1. **Workspace-Auswahl:** `AsanaApiClient.get_workspace_id()` nimmt heute den ersten Workspace. Neu: `--workspace <Name oder GID>`.
   Hat der User mehrere Workspaces und keine Angabe → Liste ausgeben und mit Exit 2 abbrechen. Bei genau einem → diesen nehmen.
2. **Archivierte Projekte:** `--include-archived` lädt auch `archived=true`. Sie landen in `_Archive/Projects/<Projekt>/`
   (Abstimmung mit N1: Diese Projekte gelten dann als exportiert).
3. **Tasks ohne Projekt:** Über `users/me/user_task_list` (Workspace-Parameter) und `user_task_lists/{gid}/tasks` die eigenen
   Aufgaben laden. Tasks ohne Projektzuordnung in `_My Tasks/` exportieren. Tasks mit Projekt dort ignorieren (werden im Projekt exportiert).
   `_My Tasks` kommt **nicht** in `SKIP_DIRS`, der Scanner soll diese Tasks sehen.
4. **Subtask-Tiefe:** `SUBTASK_FETCH_DEPTH` als CLI-Option `--subtask-depth` (Default 2). Hat ein Subtask auf der letzten Ebene
   `num_subtasks > 0`, schreibt der Formatter einen Hinweis „Weitere Unteraufgaben in Asana“ mit Link.
5. **System-Stories:** `AsanaApiClient.get_task_stories()` filtert auf `comment` und `attachment_added`. Neu: Option `--include-history`
   übernimmt alle übrigen Stories als eingeklappten Block `<details><summary>Verlauf</summary>…</details>` unter den Kommentaren.
6. **Projekt-Infos:** `format_project_readme()` ergänzen um Owner, Notizen (`notes`), aktuelles Status-Update (`project_statuses`
   bzw. `status_updates`, Endpunkt per Asana-Doku prüfen) – alles per GET.

**Tests:** je Punkt mindestens ein Fake-API-Test. Fake-API bei Bedarf um die Endpunkte erweitern.

### N7 – Bessere Ergebnisse im Enhancer

- [x] erledigt · Abhängig von: N2, Plan 02/R10

Erledigt: 2026-11-29, Wie geplant. Kontext-Erkennung prüft zusätzlich den Projektnamen.

1. **Zeitabhängige Tags entfernen:** `#priority` und `#overdue` aus `VaultScanner._generate_tags()` streichen (sie sind am Folgetag falsch).
   Das Dashboard (`VaultEnhancer.create_personal_dashboard()` / `_build_dashboard()`) bekommt stattdessen Dataview-Abfragen auf `due`
   und `status` aus dem Frontmatter.
2. **Ähnlichkeit neu berechnen** in `VaultEnhancer._find_related_items()`:
   - Heute: `len(kw & other_kw) / (len(kw) + len(other_kw))` (höchstens 0,5), beim Gegenüber nur der Titel.
   - Neu: Jaccard-Index `|A ∩ B| / |A ∪ B|` über Titel + Beschreibung beider Seiten (ohne Kommentare und Metadaten-Abschnitte).
   - Stoppwörter Deutsch + Englisch (Liste im Modul), Wörter mit mindestens 4 Zeichen, Kleinschreibung.
   - Schwellwert `RELATED_MIN_SIMILARITY = 0.15` und `RELATED_MAX_ITEMS = 5` in `src/config.py`.
   - Keywords pro Task einmal vorab berechnen (nicht in der Doppelschleife).
3. **Related-Items aktualisieren:** Ergebnis bei jedem Lauf neu in die Enhancer-Zone und ins Frontmatter-Feld `related` schreiben,
   statt zu überspringen, wenn der Abschnitt existiert.
4. **Kontext-Erkennung eingrenzen:** `VaultScanner._detect_context()` prüft nur Titel, Projektname und Custom-Field-Werte,
   nicht den ganzen Text samt Kommentaren.

**Tests:** Ähnlichkeit für konstruierte Beispiele (identisch → 1,0; disjunkt → 0). Zweiter Enhancer-Lauf ersetzt `related`.
Dashboard enthält keine statischen `#overdue`-Tags.

### N8 – Enhancer wiederholbar und sicher

- [x] erledigt · Abhängig von: Plan 02/R14, N7

Erledigt: 2026-11-29, Idempotent und mit Dry-Run. Vorlagen und Outcomes-Tracker werden nur einmal angelegt; keine Ordner mehr für nicht vorhandene Projekte.

1. `enhance --dry-run` zeigt pro Datei, was sich ändern würde (unified diff, gekürzt auf 20 Zeilen pro Datei).
2. Idempotenz: Zwei Läufe hintereinander ergeben byte-identische Dateien. Dafür alle erzeugten Listen sortieren und keine
   Zeitstempel in den Inhalt schreiben, außer in ein einzelnes Feld `enhanced_at` im Frontmatter von Hub-Dateien.

**Tests:** `test_enhancer_idempotent` (Hash aller Dateien nach Lauf 1 == nach Lauf 2). `test_enhancer_dry_run_writes_nothing`.

---

## Phase 6

### N9 – Konfigurationsdatei statt fester Namen

- [x] erledigt · Abhängig von: N7

Erledigt: 2026-11-29, `VaultConfig` in `src/config.py`; zusätzlicher Schlüssel `client_resources`. Unbekannte Schlüssel sind ein Fehler.

**Problem:** Persönliche Projektnamen stehen im Code: in `src/vault/scanner.py` (`_NEXT_PROJECTS`, `_CLIENT_PROJECTS`,
`_METHOD_PROJECTS`, `_LEARNING_PROJECTS`), `"Clients"` und `"= Resources 4 Me"` in `src/vault/enhancer.py`, `"Clients"` und
`_ANLEITUNG_WHITELIST` in `src/vault/cleanup.py`.

**Umsetzen:**
1. Datei `<vault>/.asana2obsidian.toml` (optional, Pfad überschreibbar mit `--config`), gelesen mit `tomllib`.
2. Abschnitte: `[projects]` mit Listen `active`, `clients`, `methods`, `learning`, `resources`; `[enhancer]` mit
   `related_min_similarity`, `related_max_items`; `[cleanup]` mit `guide_whitelist`.
3. Dataclass `VaultConfig` in `src/config.py` mit den heutigen Werten als Defaults. Ohne Datei verhält sich alles wie bisher.
4. Scanner, Enhancer und Cleanup bekommen `VaultConfig` im Konstruktor statt Modul-Konstanten.
5. Beispieldatei `docs/asana2obsidian.example.toml`.

**Tests:** Ohne Datei = Defaults. Mit Datei werden Werte übernommen. Ungültige Datei → klare Fehlermeldung.

### N10 – README aktualisieren

- [x] erledigt · Abhängig von: allen anderen Aufgaben

Erledigt: 2026-11-29, README neu geschrieben, `SUBTASK_FORMAT_EXAMPLE.md` aktualisiert.

README auf den neuen Stand bringen: Hinweis „nur lesend“ ganz oben, Unterbefehle, Frontmatter-Felder und Beispiel-Abfragen,
Archiv-Logik, Report, Konfigurationsdatei, regelmäßige Läufe, aktualisierte Projektstruktur und Testanzahl. Changelog-Eintrag
`v3.0.0` mit den wichtigsten Änderungen. `SUBTASK_FORMAT_EXAMPLE.md` an das neue Dateiformat anpassen.

---

## Abnahme des ersten echten Exports

**Status: offen (TODO).** Anleitung zum Durchführen: [TESTLAUF.md](TESTLAUF.md).

Nur nach ausdrücklicher Freigabe durch den User, gegen den echten Workspace, in einen neuen, leeren Vault-Ordner:

1. Export mit Request-Protokoll (Debug-Log): nur `GET`/`HEAD` an Asana.
2. Zweiter Lauf direkt danach: 0 neue Dateien, 0 Dateien mit `_1`-Suffix, keine Detail-Abrufe (R11a).
3. `assert_no_dead_links` über den Vault (als kleines Skript oder per `pytest`-Helfer): 0 tote Links.
4. Jede Task-Datei hat gültiges Frontmatter mit `asana_gid`.
5. Der User prüft eine Stichprobe von 10 Tasks gegen Asana: Titel, Status, Fälligkeit, Kommentare, Subtasks, Anhänge.

Ergebnis hier mit Datum eintragen.
