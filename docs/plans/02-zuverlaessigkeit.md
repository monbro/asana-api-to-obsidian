# Plan 02: Zuverlässigkeit des Exports

Stand: 2026-11-29 · Voraussetzung: Plan 01 (S1–S3) erledigt · Regeln: siehe [README.md](README.md)

## Ziel

Wiederholte Läufe, Abbrüche und Rate-Limits führen nicht mehr zu doppelten Dateien, still fehlenden Daten oder veralteten
Inhalten. Jedes Problem wird durch einen Test mit der Fake-API belegt.

## Ausgangslage

- Ein einzelner, ungestörter Lauf funktioniert. Die 53 vorhandenen Tests (`python3 -m pytest tests/ -q`) prüfen Formatter,
  State, Scanner und Client einzeln. Den Exporter über mehrere Läufe prüft keiner.
- Kein Bestandsvault: State-Format und Dateiaufbau dürfen frei geändert werden (siehe README, Rahmenbedingungen).

## Reihenfolge

| Phase | Aufgaben | Warum |
|---|---|---|
| 1 | R17 (Fake-API), R5, R4, R1, R8 | Fundament: keine stillen Lücken, sauberer Abbruch |
| 2 | R9, R2, R3, R11a | keine Duplikate, weniger API-Aufrufe |
| 3 | R10 zusammen mit Plan 03/N2 | beide legen das Dateiformat fest |
| 4 | R6, R7, R12, R13, R14, R15, R16 | Robustheit, Aufräumen |
| später | R11b | `[BLOCKIERT: Verifikation]` |

Innerhalb einer Phase gilt die Reihenfolge der Tabelle.

---

## Phase 1

### R17 – Fake-Asana-API für Tests

- [x] erledigt

Erledigt: 2026-11-29, Die Fake-API ersetzt `HTTPAdapter.send` (`fake.install(monkeypatch)`) statt die Sessions des Clients; so bleibt `ReadOnlySession` aktiv. `FakeClock` verhindert echtes Warten.

Grundlage für fast alle folgenden Tests.

1. Neue Datei `tests/fakes/fake_asana.py` (plus leere `tests/fakes/__init__.py`).
2. `class FakeAsana`: hält in-memory Workspaces, Projekte, Sektionen, Tasks (mit `modified_at`, `completed`, `projects`,
   `memberships`, `parent`, `num_subtasks`, `attachments`), Subtasks, Stories, Attachments (mit Bytes-Inhalt).
3. Bindung an den Client über einen Ersatz für `requests.Session.request` (z. B. `FakeAsana.install(client)`, das
   `client._session` und `client._download_session` durch Fakes ersetzt). Unterstützt die tatsächlich genutzten Endpunkte:
   `users/me`, `projects`, `projects/{gid}/tasks`, `projects/{gid}/sections`, `tasks/{gid}`, `tasks/{gid}/subtasks`,
   `tasks/{gid}/stories`, `attachments/{gid}` sowie Download-URLs.
4. Paginierung mit `limit`/`offset` wie Asana (`next_page.offset`).
5. Fehlerinjektion pro Endpunkt: `fail_with(status, times=n)`, `raise_timeout(times=n)`, `fail_on_page(endpoint, page)`.
6. Protokoll aller Requests (`fake.requests: List[(method, url)]`) für Zählungen und für den Read-only-Test.
7. Testhelfer `make_exporter(tmp_path, fake, **settings)` in `tests/conftest.py`.
8. Erster Test `tests/test_exporter_flow.py::test_single_run_exports_all_tasks`: 2 Projekte, 5 Tasks, 1 Subtask, 1 Kommentar,
   1 Attachment → erwartete Dateien vorhanden, `set(method for method, _ in fake.requests) <= {"GET", "HEAD"}`.

**Fertig wenn:** der Test grün ist.

### R5 – Fehler propagieren statt Teil-Listen zurückgeben

- [x] erledigt · Abhängig von: R17

Erledigt: 2026-11-29, `AsanaApiError`; Teil-Listen werden nie zurückgegeben. Abweichung bei Attachments: der Task wird geschrieben, im State fehlt aber `asana_modified_at`, sodass der nächste Lauf ihn erneut exportiert; der Fehler steht in `failures`.

**Problem:** `AsanaApiClient._get_paginated()` bricht bei `None` ab und gibt die bisher gesammelten Einträge zurück.
`get_projects()` liefert bei Fehler `[]`, was als „No projects found“ gemeldet wird. Projekte mit Teildaten gelten als erfolgreich.

**Umsetzen:**
1. In `src/api/client.py`: `class AsanaApiError(RuntimeError)` mit Feldern `endpoint`, `status` (optional).
2. `_api_request()` wirft `AsanaApiError`, wenn nach allen Retries (R4) kein Erfolg vorliegt. Kein `return None` mehr bei Fehlern.
   Den Modul-Docstring („callers never need to handle exceptions“) entsprechend ändern.
3. Ausnahme: `get_task_details()` gibt bei HTTP 404 `None` zurück (Task gelöscht, wird in Plan 03/N1 gebraucht). Alles andere wirft.
4. `_get_paginated()` lässt Fehler durch.
5. `AsanaExporter`:
   - `export_workspace()`: Fehler bei `get_user_info()` oder `get_projects()` → Lauf abbrechen, Rückgabe „fatal“ (siehe R8).
   - `export_project()`: Fehler beim Laden der Task-Liste oder Sektionen → Projekt als fehlgeschlagen zählen, **`INDEX.md` und
     `README.md` des Projekts nicht schreiben**, weitermachen mit dem nächsten Projekt.
   - `export_task()`: Fehler → Task als fehlgeschlagen zählen (mit GID und Fehlertext, siehe R8), State für diesen Task nicht ändern.

**Tests** (`tests/test_exporter_flow.py`):
- `test_pagination_failure_marks_project_failed`: Fehler auf Seite 2 von `projects/{gid}/tasks` → Projekt in `failures`, bestehende `INDEX.md` unverändert.
- `test_project_list_failure_aborts_run`.
- `test_task_detail_404_returns_none`.

### R4 – Globales Rate-Limiting und Retries

- [x] erledigt · Abhängig von: R5

Erledigt: 2026-11-29, `src/api/rate_limiter.py`, `_send_with_retry()`. Nur 401 von Asana bricht den Lauf ab; 403 betrifft eine einzelne Ressource (nachgebessert in der Plan-03-Runde, Abweichung von Punkt 5). Download-URLs werden nicht geloggt (Signaturen).

**Problem:** `_api_request()` schläft vor jedem Request 0,2 s, aber jeder Worker-Thread für sich (Default 8 Worker → bis ~40 req/s).
Nach 5 × HTTP 429 wird aufgegeben. 5xx, Timeouts und Verbindungsfehler werden gar nicht wiederholt.

**Umsetzen:**
1. Neues Modul `src/api/rate_limiter.py`, `class RateLimiter`: thread-sicherer Token-Bucket, `acquire()` blockiert, bis ein Token frei ist.
   Methode `pause(seconds)` sperrt den Bucket für alle Threads (für `Retry-After`). Zusätzlich `threading.BoundedSemaphore` für
   gleichzeitige Requests.
2. Neue Konstanten in `src/config.py`: `RATE_LIMIT_REQUESTS_PER_MINUTE = 120`, `MAX_CONCURRENT_REQUESTS = 4`,
   `RETRY_MAX_ATTEMPTS = 6`, `RETRY_BACKOFF_BASE = 1.5`, `RETRY_BACKOFF_MAX = 60.0`. `RATE_LIMIT_DELAY` entfernen.
   Die vorhandenen `RATE_LIMIT_*`-Konstanten durch die neuen ersetzen.
3. Ein Client hält genau einen `RateLimiter`. Alle Request-Pfade (`_api_request`, `_download_with_retry`, `_head_with_retry`) nutzen ihn.
   Die drei duplizierten Retry-Schleifen zu einer Funktion `_send_with_retry(session, method, url, **kwargs)` zusammenführen.
4. Retry bei: 429, 500, 502, 503, 504, `requests.Timeout`, `requests.ConnectionError`. Wartezeit: `Retry-After`, falls vorhanden
   (und bei 429 `limiter.pause()`), sonst exponentiell mit ±20 % Jitter, gedeckelt.
5. Kein Retry bei anderen 4xx. 401 und 403 → `AsanaAuthError(AsanaApiError)`. Der Exporter bricht dann den ganzen Lauf ab.
6. `--max-workers`-Default in `asana_obsidian_exporter.py` und `ExporterSettings.max_workers` auf 4 setzen.
7. Neues CLI-Flag `--requests-per-minute` (Default aus config) und Feld in `ExporterSettings`.
8. Zähler für Requests, Retries und 429 im Client. Der Exporter schreibt sie in die Summary (R8).

**Tests** (`tests/test_rate_limiter.py`, `tests/test_exporter_flow.py`):
- Limiter mit gefakter Uhr: 300 `acquire()` bei 120/min → Dauer ≥ 2,5 min (Uhr per Injektion, kein echtes Warten).
- `test_export_survives_429_bursts`: Fake liefert jedem dritten Request 429 mit `Retry-After: 1` → Export vollständig.
- `test_export_survives_503_and_timeouts`.
- `test_401_aborts_run`.

Zeitabhängige Tests dürfen nicht real schlafen: `time.sleep`/`time.monotonic` im Limiter injizierbar machen.

### R1 – State regelmäßig und atomar speichern

- [x] erledigt · Abhängig von: R17

Erledigt: 2026-11-29, Atomares Speichern mit `.bak`, interner Lock, `save_if_due()` im Haupt-Thread nach jedem Task.

**Problem:** `ExportState.save()` wird nur in `AsanaExporter._finalize_export()` aufgerufen und schreibt direkt in die Zieldatei.
`ExportState.load()` ersetzt eine kaputte Datei still durch einen leeren State. Nach Abbruch oder kaputtem State erzeugt der
nächste Lauf über `_default_task_path()` → `ensure_unique_path()` Duplikate (`Name_1.md`).

**Umsetzen:**
1. `save()`: nach `<state>.tmp` schreiben, `f.flush()`, `os.fsync()`, vorhandene Datei nach `<state>.bak` kopieren, dann `os.replace(tmp, state)`.
   Fehler beim Speichern werfen (nicht nur loggen).
2. Internes `threading.Lock` in `ExportState`. Alle öffentlichen Methoden nutzen es. `AsanaExporter._state_lock` entfällt.
3. Zwischenspeichern: `ExportState.save_if_due(every_n=25, every_seconds=60)` nach jedem fertigen Task aufrufen, plus `save()` nach jedem Projekt.
4. `AsanaExporter.export_workspace()`: `try/finally` um den Projekt-Loop, im `finally` `state.save()`. `KeyboardInterrupt` wird
   gefangen, offene Futures werden abgebrochen (`executor.shutdown(cancel_futures=True)`), dann `save()`, Rückgabe „interrupted“ (R8).
5. `load()`: JSON-Fehler → `.bak` laden und warnen. Ist auch das kaputt → `StateCorruptError` werfen. Der Entry-Point meldet:
   „State-Datei beschädigt. Mit --rebuild-state neu aufbauen.“ (`--rebuild-state` kommt in R2.)
6. Ein fehlender State ist normal (erster Lauf) und kein Fehler.

**Tests:**
- `test_interrupted_run_then_rerun_creates_no_duplicates`: Fake wirft nach 3 von 10 Tasks `KeyboardInterrupt`, dann zweiter
  Lauf ohne Fehler → genau 10 Task-Dateien, keine mit `_1` im Namen.
- `test_corrupt_state_falls_back_to_backup`, `test_corrupt_state_and_backup_raises`.
- `test_save_is_atomic` (Schreibfehler während `json.dump` simulieren → alte Datei unverändert).

### R8 – Exit-Codes und Fehlerbericht

- [x] erledigt · Abhängig von: R5, R1

Erledigt: 2026-11-29, `ExportResult` mit Exit-Codes, `failures` und `api` in der Summary. Eine Task-Liste mit gelöschtem Task (404) zählt als Fehler.

**Problem:** `export_workspace()` gibt `True` zurück, auch wenn Tasks oder Projekte fehlgeschlagen sind. Die Summary enthält nur Zahlen.

**Umsetzen:**
1. `export_workspace()` gibt einen `ExportResult`-Enum zurück: `OK`, `PARTIAL`, `FATAL`, `INTERRUPTED`.
2. Entry-Point mappt auf Exit-Codes: `OK`→0, `PARTIAL`→1, `FATAL`→2, `INTERRUPTED`→130.
3. Fehler werden in einer Liste gesammelt: `{"gid", "name", "project", "stage", "error"}` (`stage` z. B. `"task_details"`, `"attachment"`).
4. `.asana_export_summary.json` bekommt `result`, `failures`, `api` (Requests, Retries, 429 aus R4).
5. Letzte Log-Zeile: Ergebnis plus Anzahl Fehler.

**Tests:** je ein Test pro Ergebnis-Typ inklusive Exit-Code über `main()` (mit `pytest.raises(SystemExit)`).

---

## Phase 2

### R9 – Thread-Sicherheit bei Dateinamen und Sessions

- [x] erledigt · Abhängig von: R1

Erledigt: 2026-11-29, `PathAllocator` (reserviert zusätzlich `INDEX.md`/`README.md`, damit gleichnamige Tasks nicht überschrieben werden), Sessions pro Thread, State nur noch über Methoden.

**Problem:** `ensure_unique_path()` prüft und vergibt nicht atomar. Zwei gleichnamige Tasks, die parallel exportiert werden,
bekommen denselben Pfad, und einer überschreibt den anderen. `requests.Session` wird von allen Worker-Threads geteilt.
`downloaded_attachments` wird unter `_attachment_lock` geschrieben, aber unter `_state_lock` gelesen.

**Umsetzen:**
1. `class PathAllocator` in `src/utils/files.py`: Set reservierter Pfade + Lock. `allocate(path) -> Path` liefert einen Pfad,
   der weder existiert noch reserviert ist, und reserviert ihn. Der Exporter nutzt für jede neu vergebene Datei
   (Tasks, Referenzen, Attachments, Konfliktkopien) einen gemeinsamen Allocator.
2. Sessions pro Thread: `threading.local()` im Client, je Thread eine `ReadOnlySession` (aus Plan 01) für Asana und eine für Downloads.
   Der `RateLimiter` (R4) bleibt gemeinsam.
3. `ExportState`: Properties `exported_tasks` und `downloaded_attachments` entfernen. Zugriff nur über Methoden.
   `download_attachment()` bekommt statt des Dicts den `ExportState` bzw. Callbacks.

**Test:** `test_parallel_same_name_tasks_get_distinct_files`: 20 Tasks gleichen Namens, `max_workers=8` → 20 verschiedene Dateien,
jede enthält die passende GID.

### R2 – Vault-relative Pfade und Wiederfinden über die GID

- [x] erledigt · Abhängig von: R9

Erledigt: 2026-11-29, Relative Pfade, `GidIndex`, `--rebuild-state`. Der Index wird auch ohne State-Eintrag befragt. Dateien mit mehreren Asana-IDs (zusammengeführt) und Konfliktkopien werden nicht zugeordnet.

**Problem:** `export_task()` speichert `str(file_path)` absolut. `_resolve_task_path()` gibt `None` zurück, sobald die Datei
nicht mehr dort liegt (Vault verschoben, Datei vom User verschoben, oder durch `VaultEnhancer.reorganize_client_files()`).
Dann entsteht eine neue Datei, und die verschobene wird nie mehr aktualisiert.

**Umsetzen:**
1. State speichert Pfade relativ zum Vault (POSIX-Schreibweise). Beim Lesen `vault_path / rel`.
2. `class GidIndex` in `src/export/gid_index.py`: baut bei Bedarf einmal pro Lauf eine Map `gid → Path`, indem alle `*.md`
   im Vault gelesen werden (ohne `.obsidian/`, `_Backups/`). Erkennung über Frontmatter `asana_gid` (ab Plan 03/N2) und
   übergangsweise über die vorhandene Zeile `- **Asana ID**: \`<gid>\`` aus `MarkdownFormatter._format_technical_section()`.
3. `_resolve_task_path()`: State-Pfad existiert → nehmen. Sonst `GidIndex` fragen. Treffer → Datei dort aktualisieren und State korrigieren.
4. Keine Änderung am Enhancer nötig: Verschiebungen werden über den Index gefunden.
5. CLI-Flag `--rebuild-state`: State komplett aus dem `GidIndex` neu aufbauen (Hash und `asana_modified_at` leer, sodass alle Tasks
   beim nächsten Lauf neu geschrieben werden, aber an ihren vorhandenen Orten).

**Tests:**
- `test_moved_file_is_updated_in_place`: Export, Datei in Unterordner verschieben, Remote-Änderung, Export → Datei am neuen Ort aktualisiert, keine neue Datei.
- `test_rebuild_state_from_vault`.
- `test_state_paths_are_relative`.

### R3 – Referenzdateien nicht bei jedem Lauf duplizieren

- [x] erledigt · Abhängig von: R2

Erledigt: 2026-11-29, `reference_files` im State; Frontmatter mit `asana_gid`, `asana_project_gid`, `type: reference` (YAML-Modul folgt mit N2). Archivierung (Punkt 4) kommt mit N1.

**Problem:** `_create_reference_file()` vergibt den Pfad mit `ensure_unique_path()` und speichert nichts im State. Ein Task,
der in mehreren Projekten liegt, bekommt im zweiten Projekt bei jedem Lauf eine weitere Datei.

**Umsetzen:**
1. State-Bereich `reference_files`: Schlüssel `"<task_gid>:<project_gid>"` → relativer Pfad.
2. Vorhandenen Eintrag überschreiben statt neu anlegen. Neue Pfade über `PathAllocator`.
3. Die Referenzdatei bekommt ebenfalls Frontmatter mit `asana_gid` und `type: reference` (Format aus Plan 03/N2), damit der
   `GidIndex` Referenzen von Haupt-Dateien unterscheiden kann.
4. Taucht ein Task in einem Projekt nicht mehr auf, wird dessen Referenz nach Plan 03/N1 archiviert.

**Test:** `test_reference_file_stable_across_runs`: 3 Läufe → genau eine Referenzdatei pro Zweitprojekt.

### R11a – Unverändert-Prüfung vor dem Detail-Abruf

- [x] erledigt · Abhängig von: R2

Erledigt: 2026-11-29, Prüfung gegen die Task-Liste vor dem Detail-Abruf, `--full-resync`. Fehlende Dateien werden jetzt neu angelegt.

**Problem:** `export_task()` ruft erst `get_task_details()` auf und prüft danach `_should_update_remote()`. `modified_at` ist aber
schon in der Task-Liste enthalten (`TASK_OPT_FIELDS` in `get_project_tasks()`). Jeder unveränderte Task kostet einen unnötigen Aufruf.

**Umsetzen:**
1. In `export_task()` zuerst `state record` + `task["modified_at"]` aus der Liste vergleichen. Unverändert **und** Datei auffindbar
   (State-Pfad oder `GidIndex`) → überspringen, ohne `get_task_details()`.
2. CLI-Flag `--full-resync`: ignoriert die Prüfung und schreibt alle Tasks neu (State bleibt erhalten, Pfade bleiben gleich).

**Test:** `test_second_run_without_changes_only_lists`: zweiter Lauf ohne Änderungen → im Request-Protokoll keine Aufrufe von
`tasks/{gid}`, `tasks/{gid}/stories`, `tasks/{gid}/subtasks`.

---

## Phase 3

### R10 – Bereiche für Enhancer und eigene Notizen

- [x] erledigt · Abhängig von: R2 · gemeinsam mit Plan 03/N2 umsetzen

Erledigt: 2026-11-29, `src/export/zones.py`, `content_hash()`. Es zählt die jeweils letzte Marker-Stelle, damit zitierte Marker aus Asana nichts stören. Referenzdateien behalten ebenfalls Zonen und `tags`/`related`.

**Problem:** `VaultEnhancer.implement_smart_tagging()` und `implement_relationship_graph()` schreiben in die Task-Dateien.
Dadurch weicht der Content-Hash ab, und `_is_local_modified()` behandelt jede angereicherte Datei als lokal bearbeitet:
Bei `overwrite` gehen Enhancements verloren, bei `skip` wird die Datei nie mehr aktualisiert, bei `copy` entsteht jedes Mal
eine Konfliktkopie. Außerdem überschreibt der Exporter `INDEX.md`, nachdem `improve_project_navigation()` sie angereichert hat.

**Umsetzen:**
1. Feste Marker in jeder Task-Datei, vom Formatter am Ende erzeugt:
   ```markdown
   <!-- enhancer:start -->
   <!-- enhancer:end -->

   ## Eigene Notizen
   <!-- user:start -->
   <!-- user:end -->
   ```
2. Neues Modul `src/export/zones.py`: `extract_zones(text) -> Dict[str, str]`, `apply_zones(new_text, zones) -> str`,
   `strip_zones(text) -> str`. Der Inhalt zwischen den Markern bleibt erhalten, die Marker selbst schreibt immer der Formatter.
3. Content-Hash (`_compute_content_hash`, `_is_local_modified`) wird über `strip_zones(text)` **ohne** die Frontmatter-Felder
   berechnet, die der Enhancer pflegt (`tags`, `related`). Hash also über Text-String statt über Datei-Bytes:
   neue Funktion `content_hash(text)` in `src/utils/files.py`.
4. Beim Schreiben eines Tasks: alte Datei lesen, Zonen extrahieren, in den neuen Text einsetzen, dann schreiben.
5. Enhancer schreibt nur noch in die Enhancer-Zone und in die Frontmatter-Felder `tags` und `related`. Der bisherige Text-Abschnitt
   „🔗 Related Items“ wandert in die Enhancer-Zone.
6. `INDEX.md`: Der Exporter schreibt sie mit einer Enhancer-Zone am Ende. `improve_project_navigation()` schreibt nur dort hinein.
7. Die Konflikt-Policy bezieht sich danach nur noch auf Änderungen außerhalb der Zonen.

**Tests:**
- `test_enhance_then_export_keeps_zones`: Export → Enhancer → Remote-Änderung → Export: Remote-Änderung sichtbar, Enhancer-Zone
  und User-Zone unverändert, keine Konfliktkopie, `tasks_skipped_conflict == 0`.
- `test_user_note_survives_reexport`.
- `test_edit_outside_zones_is_conflict`.

---

## Phase 4

### R6 – Attachments robust herunterladen

- [x] erledigt · Abhängig von: R4, R9, Plan 01/S5

Erledigt: 2026-11-29, Download nach `.part`, Größenprüfung, vault-relative Embeds, Lock pro Attachment. Nach `--rebuild-state` werden Anhänge erneut geladen; identische vorhandene Dateien werden wiederverwendet (nachgebessert in der Plan-03-Runde).

**Problem:** `download_attachment()` schreibt direkt in die Zieldatei (bei Abbruch bleibt eine Teil-Datei, der nächste Versuch legt
`_1` an). `AsanaExporter._resolve_attachment()` hält `_attachment_lock` während des ganzen Downloads (alle Downloads laufen seriell).
Die Deduplizierung prüft nur den State, nicht ob die Datei existiert. Der gespeicherte Pfad `attachments/x` ist relativ zum Projekt
des ersten Downloads, Embeds in anderen Projekten zeigen ins Leere.

**Umsetzen:**
1. Zielordner pro Attachment: `<vault>/<Projektordner des Haupt-Tasks>/attachments/`. Im State vault-relativ speichern.
2. Download nach `<ziel>.part`, nach Erfolg `os.replace`. Bei Fehler `.part` entfernen (über `safe_delete(..., dry_run=False)`).
3. Lock nur für die Pfadvergabe (`PathAllocator`), nicht für den Download.
4. Deduplizierung: Eintrag im State **und** Datei existiert → wiederverwenden; sonst neu laden.
5. Wenn die API eine `size` liefert und die geladene Größe abweicht → als Fehler werten (R8), Datei verwerfen.
6. Formatter bettet mit vault-relativem Pfad ein: `![[<Projekt>/attachments/<datei>]]`.

**Tests:** Abbruch mitten im Download → keine Teil-Datei, Re-Run lädt einmal. Gleiches Attachment in zwei Projekten → beide Embeds
zeigen auf eine existierende Datei. Gelöschte lokale Datei wird neu geladen.

### R7 – Erledigte Tasks aktualisieren

- [x] erledigt · Abhängig von: R11a

Erledigt: 2026-11-29, Der Erledigt-Filter gilt nur für Tasks ohne State-Eintrag.

**Problem:** `export_task()` überspringt erledigte Tasks (ohne `--include-completed`) **vor** dem Blick in den State.
Ein schon exportierter Task, der danach in Asana erledigt wird, bleibt lokal für immer „offen“.

**Umsetzen:** Der Erledigt-Filter (`_should_include_completed`) gilt nur für Tasks ohne State-Eintrag. Tasks mit State-Eintrag
werden immer normal aktualisiert und zeigen so den neuen Status. Das Verschieben ins Archiv regelt Plan 03/N1.

**Test:** `test_completed_after_export_is_updated`.

### R12 – Konfliktkopie verwaist das Original nicht

- [x] erledigt · Abhängig von: R10

Erledigt: 2026-11-29, State bleibt beim Original, `asana_modified_at` wird fortgeschrieben (sonst entstünde bei jedem Lauf eine neue Kopie).

**Problem:** Bei `--conflict-policy copy` wird der State auf die Konfliktkopie umgestellt. Das Original wird danach nie mehr
aktualisiert, und beim nächsten Remote-Update entsteht wieder eine Kopie.

**Umsetzen:** State-Eintrag bleibt beim Original. Hash im State bleibt der des letzten Exports. Konfliktkopien werden unter
`conflicts` im State und in der Summary aufgeführt. Name: `<stem> (Asana-Konflikt <YYYY-MM-DD HHMM>).md`.

**Test:** `test_copy_policy_keeps_original_tracked`.

### R13 – `.gitignore` und Doku korrigieren

- [x] erledigt

Erledigt: 2026-11-29, `.gitignore`-Block und README angepasst.

**Problem:** `AsanaExporter._create_gitignore()` ignoriert `.gitignore` selbst und die State-Datei („regenerated on each run“,
was falsch ist). Das README empfiehlt, den State für einen vollständigen Neu-Export zu löschen, was Duplikate erzeugt.

**Umsetzen:**
1. Aus dem Block entfernen: die Zeile `.gitignore` und die Zeile `.asana_export_state.json` samt Kommentar.
   Neu ignorieren: `*.part`, `.asana_export.lock`, `_Reports/logs/`.
2. README-Abschnitt „Inkrementelle Backups“: `rm .asana_export_state.json` ersetzen durch `--full-resync` (R11a) und `--rebuild-state` (R2).

### R14 – Lokale Datei-Operationen absichern

- [x] erledigt

Erledigt: 2026-11-29, `src/vault/safety.py` (`VaultActions`). Auch `restructure_client_files` sichert; Verschieben und Zusammenführen überschreiben nie. `backup_dir`-Parameter entfernt. `VaultScanner` überspringt `_Reports`, `_Archive`, `_Backups` (aus Plan 03 vorgezogen).

**Problem:** `VaultEnhancer.reorganize_client_files()` verschiebt ohne Dry-Run und ohne Backup. `VaultCleanup.reorganize_by_section()`
löscht mit `dry_run=False` intern; ohne `backup_dir` gibt es keine Sicherung.

**Umsetzen:**
1. Alle Methoden in `VaultEnhancer` und `VaultCleanup`, die Dateien verschieben oder löschen, bekommen `dry_run: bool = True`.
2. Vor jeder echten Verschiebung oder Löschung: Kopie nach `<vault>/_Backups/<YYYYMMDD-HHMMSS>/<relativer Pfad>`.
   `backup_dir` wird intern gesetzt und ist nicht mehr optional.
3. Jede Aktion wird in `<vault>/_Reports/vault-aktionen-<timestamp>.md` protokolliert.
4. `enhance_vault.py` bekommt `--apply`. Ohne `--apply` laufen verschiebende Kategorien (`client_file_reorganization`) nur als Dry-Run.

**Tests:** Dry-Run ändert nichts (mtime-Vergleich). Echter Lauf legt Backup an.

### R15 – Veraltetes Beispielskript entfernen

- [x] erledigt

Erledigt: 2026-11-29, `advanced_examples.py` gelöscht.

`advanced_examples.py` nutzt eine API, die es nicht mehr gibt (`AsanaExporter(token, path)`, `exporter.get_projects()`,
`exporter._save_state()`, `exporter.state["exported_tasks"]`). Datei löschen. Im README eventuelle Verweise entfernen.

### R16 – Lauf-Sperre und Log-Datei

- [x] erledigt · Abhängig von: R1

Erledigt: 2026-11-29, `src/export/lock.py`, Log pro Lauf. Unter Windows wird ein vorhandenes Lock immer als aktiv behandelt.

1. Lockfile `<vault>/.asana_export.lock` mit PID und Startzeit. Existiert es und der Prozess lebt (`os.kill(pid, 0)`) → Abbruch
   mit Meldung, Exit 2. Verwaistes Lockfile (Prozess tot) → übernehmen, mit Warnung. Im `finally` entfernen.
2. Log zusätzlich in `<vault>/_Reports/logs/export-<YYYYMMDD-HHMMSS>.log`. Nur die letzten 20 Logs behalten.
   `configure_logging()` in `src/utils/logging_config.py` um einen optionalen Datei-Handler erweitern.

**Tests:** zweiter Lauf bei aktivem Lock bricht ab; verwaistes Lock wird übernommen.

---

## Zurückgestellt

### R11b – Änderungen an Subtasks und Kommentaren erkennen

- [ ] `[BLOCKIERT: Verifikation]` · Abhängig von: R11a und Verifikation V2

Erst umsetzen, wenn V2 geklärt ist. Ändert eine Subtask-Änderung oder ein neuer Kommentar das `modified_at` des Parent-Tasks nicht,
bleiben eingebettete Subtasks und Kommentare veraltet. Dann: CLI-Flag `--deep-check`, das pro Task zusätzlich die Subtask-Liste mit
`opt_fields=modified_at` abruft und `max(modified_at)` im State speichert und vergleicht.

---

## Verifikation gegen die echte API

Diese Punkte lassen sich mit der Fake-API nicht klären. Prüfung nur rein lesend und **nur nach ausdrücklicher Freigabe durch den
User**. Ergebnisse hier eintragen (Datum, Ergebnis, wie geprüft).

| ID | Frage | Betrifft | Ergebnis |
|---|---|---|---|
| V1 | Wie hoch ist das Rate-Limit des Kontos (Requests/Minute) und das Limit gleichzeitiger Requests? | R4-Defaults | offen |
| V2 | Ändern neue Kommentare und Subtask-Änderungen das `modified_at` des Parent-Tasks? | R11b | offen |
| V3 | Lehnen Attachment-Download-Hosts Requests mit `Authorization`-Header ab? | Plan 01/S5 (wird ohnehin umgesetzt) | offen |
| V4 | Ist `modified_at` in `projects/{gid}/tasks` identisch mit dem Wert aus `tasks/{gid}`? | R11a | offen |

Bis V1 geklärt ist, gelten die konservativen Defaults aus R4.
