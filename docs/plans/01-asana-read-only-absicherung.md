# Plan 01: Asana nur lesen – Schreibzugriffe entfernen und sperren

Stand: 2026-11-29 · Priorität: **höchste, vor Plan 02 und 03** · Regeln: siehe [README.md](README.md)

## Ziel

Nach diesem Plan kann der Code keine Anfrage an Asana mehr senden, die etwas verändert. Das gilt auch für versehentlich
neu geschriebenen Code: Tests schlagen dann fehl.

Nicht Teil dieses Plans: lokale Vault-Operationen (Dateien verschieben/löschen). Sie stehen in Plan 02 unter R14.

## Ist-Zustand

| Stelle | Verhalten |
|---|---|
| `src/api/client.py` → `AsanaApiClient.delete_task()` | sendet `DELETE tasks/{gid}` |
| `src/api/client.py` → `AsanaApiClient.remove_task_from_project()` | sendet `POST tasks/{gid}/removeProject` |
| `src/api/client.py` → `AsanaApiClient._api_request()` | akzeptiert jede `method` und einen JSON-Body (`data`) |
| `src/vault/cleanup.py` → `VaultCleanup.delete_tasks_from_asana()` | ruft `delete_task` in einer Schleife; einziger Schutz: `dry_run=True` als Default |
| `src/vault/cleanup.py` → `VaultCleanup.remove_tasks_from_project()` | ruft `remove_task_from_project`; einziger Schutz: `dry_run` |
| Docstrings von `VaultCleanup` und Modul `cleanup.py` | erwähnen die Asana-Löschfunktionen |
| `src/api/client.py` → `download_attachment()` / `_download_with_retry()` | sendet den Bearer-Token auch an Hosts außerhalb von Asana |

Kein Entry-Point ruft die Schreibfunktionen heute auf. Sie sind nur über eigenen Python-Code erreichbar.

## Aufgaben (in dieser Reihenfolge)

### S3 – Wächter-Tests zuerst
- [x] erledigt

Erledigt: 2026-11-29, `tests/test_read_only_guard.py` angelegt. `test_token_not_in_logs` war schon vor S1 grün. Der Quelltext-Scan nimmt auch `client.py` nicht aus (strenger als geplant, die Überschreibungen treffen die Regex nicht) und sucht zusätzlich nach `.request("POST"` u. ä.

Lege `tests/test_read_only_guard.py` an. Die Tests schlagen zunächst fehl. Das ist erwartet.

1. `test_api_request_blocks_write_methods`: Für `POST`, `PUT`, `PATCH`, `DELETE` wirft `AsanaApiClient("x")._api_request("tasks/1", method=m)`
   eine `AsanaWriteBlockedError`. Die Session wird dabei nicht aufgerufen (mit `unittest.mock` auf `requests.Session.request` prüfen).
2. `test_session_blocks_write_methods`: `client._session.post(...)`, `.put(...)`, `.patch(...)`, `.delete(...)` und
   `client._session.request("DELETE", ...)` werfen `AsanaWriteBlockedError`, ohne Netzwerkzugriff.
3. `test_write_methods_removed`: `AsanaApiClient` hat keine Attribute `delete_task` und `remove_task_from_project`;
   `VaultCleanup` hat keine Attribute `delete_tasks_from_asana` und `remove_tasks_from_project`.
4. `test_no_write_calls_in_source`: Durchsucht alle `*.py` unter `src/` sowie die Skripte im Projektwurzelverzeichnis per Regex nach
   `method\s*=\s*["'](POST|PUT|PATCH|DELETE)["']` und `\.(post|put|patch|delete)\(`. Erlaubt ist nur die Datei, die
   `ReadOnlySession` definiert (dort stehen die blockierenden Überschreibungen). Jeder andere Treffer → Fehler mit Dateiname.
5. `test_token_not_in_logs`: Client mit Token `"1/secret-token"` erzeugen, einen Request gegen eine gemockte Session mit 401
   auslösen, `caplog` prüfen: Der Token-String kommt nicht vor.

**Fertig wenn:** Datei existiert, Tests laufen und schlagen aus den erwarteten Gründen fehl.

### S1 – Read-only-Sperre im HTTP-Client
- [x] erledigt · Abhängig von: S3

Erledigt: 2026-11-29, `ReadOnlySession` blockiert zusätzlich `send()`, damit vorbereitete Requests die Sperre nicht umgehen.

1. In `src/api/client.py`:
   - `class AsanaWriteBlockedError(RuntimeError)` definieren.
   - Konstante `ALLOWED_HTTP_METHODS = frozenset({"GET", "HEAD"})`.
   - `class ReadOnlySession(requests.Session)`: überschreibt `request()`. Ist `method.upper()` nicht erlaubt, wird
     `AsanaWriteBlockedError` geworfen, bevor irgendetwas gesendet wird. `post`, `put`, `patch`, `delete` laufen in
     `requests` über `request()` und sind damit abgedeckt. Zusätzlich explizit überschreiben, damit Test S3.4 die
     einzige erlaubte Fundstelle eindeutig zuordnen kann.
   - `AsanaApiClient.__init__` verwendet `ReadOnlySession()` statt `requests.Session()`.
2. `_api_request()`:
   - Parameter `data` entfernen; `json=` wird nicht mehr übergeben.
   - Als erste Anweisung prüfen: Methode nicht in `ALLOWED_HTTP_METHODS` → `AsanaWriteBlockedError`. Nicht abfangen, nicht `None` zurückgeben.
3. `verify_setup.py` nutzt `requests.get` direkt. Das bleibt erlaubt (nur GET). Nichts ändern.

**Fertig wenn:** S3.1, S3.2 und S3.5 grün.

### S2 – Schreibfunktionen entfernen
- [x] erledigt · Abhängig von: S1

Erledigt: 2026-11-29, Schreibfunktionen entfernt, `write_asana_cleanup_proposal()` ergänzt. Offen: `VaultScanner` überspringt `_Reports/` noch nicht (kommt mit `SKIP_DIRS` in Plan 03).

1. `AsanaApiClient.delete_task()` und `AsanaApiClient.remove_task_from_project()` löschen, ebenso den Abschnittskommentar
   „Destructive / write endpoints“. Die Git-Historie bewahrt den Code. Keinen Stub hinterlassen.
2. `VaultCleanup.delete_tasks_from_asana()` und `VaultCleanup.remove_tasks_from_project()` löschen.
3. Neu in `VaultCleanup`: `write_asana_cleanup_proposal(task_ids: List[str], reason: str) -> Path`. Schreibt nur lokal
   `<vault>/_Reports/asana-cleanup-vorschlag-<YYYYMMDD-HHMMSS>.md`, eine Tabelle mit GID, Name (falls im State bekannt),
   Asana-Link `https://app.asana.com/0/0/<gid>` und Grund. Der User erledigt das Aufräumen dann selbst in der Asana-Oberfläche.
   Test dazu in `tests/test_read_only_guard.py` oder einer neuen Testdatei.
4. Docstrings anpassen: Modul-Docstring von `cleanup.py` und Klassen-Docstring `VaultCleanup` dürfen keine Asana-Lösch-
   oder Verschiebefunktionen mehr erwähnen. Der Abschnitt „Responsibilities“ in `AsanaApiClient` verliert den Punkt „Destructive API actions“.
5. `README.md`, Abschnitt „Sicherheitshinweise“: als ersten Punkt ergänzen: „Das Tool greift auf Asana ausschließlich lesend zu.
   Schreibende Anfragen werden im Code blockiert (`ReadOnlySession`).“

**Fertig wenn:** S3.3 und S3.4 grün; `grep -rn "delete_task\|remove_task" src/` liefert keine Treffer.

### S5 – Token nicht an fremde Hosts senden
- [x] erledigt · Abhängig von: S1

Erledigt: 2026-11-29, Der Token geht nur an `https://app.asana.com` (zusätzlich zum Host wird HTTPS verlangt).

1. Im Client eine zweite `ReadOnlySession` ohne `Authorization`-Header: `self._download_session`.
2. Hilfsfunktion `_session_for(url)`: Host ist `app.asana.com` (exakt) → `self._session`, sonst `self._download_session`.
3. `_download_with_retry()` und `_head_with_retry()` verwenden `_session_for(url)`.
4. Test: Download-URL `https://example-bucket.s3.amazonaws.com/file.pdf` → der gemockte Request enthält keinen
   `Authorization`-Header. URL auf `app.asana.com` → Header vorhanden.

**Fertig wenn:** Test grün. Plan 02/R6 setzt darauf auf.

### S4 – Hinweise zu Token-Rechten
- [x] erledigt · Abhängig von: S2

Erledigt: 2026-11-29, Recherche: Für PATs ist keine Einschränkung auf Leserechte dokumentiert, Scopes gibt es für OAuth-Apps. README-Hinweis ergänzt. Quellen: https://developers.asana.com/docs/personal-access-token und https://developers.asana.com/docs/oauth-scopes (beide äußern sich nicht ausdrücklich zu PAT-Scopes); Drittquelle ohne PAT-Scope-Auswahl: https://archestra.ai/docs/knowledge/connectors/asana

1. Prüfe per Websuche (nicht per API-Aufruf), ob Asana für Personal Access Tokens Lese-Scopes anbietet.
2. Ergebnis in `README.md` unter „Installation → Asana Personal Access Token erstellen“ eintragen:
   - Scopes verfügbar → Anleitung für einen Token nur mit Leserechten.
   - Nicht verfügbar → Hinweis: „Der Token hat die vollen Rechte deines Asana-Kontos. Der Schutz vor Änderungen liegt im Code (`ReadOnlySession`).“
3. Quelle und Datum der Recherche in den Abschluss-Notizen dieser Aufgabe vermerken.
4. Niemals einen Schreibversuch machen, um die Rechte eines Tokens zu testen.

**Fertig wenn:** README-Abschnitt aktualisiert, Quelle notiert.

## Abschluss von Plan 01

- [x] `python3 -m pytest tests/ -q` vollständig grün.
- [x] Bericht an den User mit Liste der entfernten Funktionen.

## Nicht Teil dieses Plans (nur auf ausdrückliche Anweisung des Users)

Schreibzugriffe auf Asana dürfen nicht wieder eingebaut werden. Wenn der User das später ausdrücklich verlangt, gelten
mindestens diese Vorgaben, und der Agent legt dafür zuerst einen eigenen Plan zur Freigabe vor:

1. Eigenes Skript außerhalb von `src/export` und `src/vault`, nicht im Export- oder Enhance-Pfad.
2. Freischaltung nur mit CLI-Flag **und** Umgebungsvariable **und** interaktiver Bestätigung (Anzahl betroffener Tasks eintippen).
3. Vorher automatisch eine Sicherung der betroffenen Tasks (JSON + Markdown) nach `_Backups/<timestamp>/`.
4. Obergrenze pro Lauf (z. B. 10 Tasks), Dry-Run zuerst verpflichtend.
5. Umkehrbare Aktionen bevorzugen (z. B. abschließen statt löschen).
6. Audit-Log jeder Aktion.
