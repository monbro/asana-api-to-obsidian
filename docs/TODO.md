# Offene Punkte

Die ursprünglichen Pläne 01–03 sind umgesetzt (bis Commit `7880023` unter `docs/plans/` in der Git-Historie).

## Testlauf gegen die echte API

Am 2026-11-29 mit einem Projekt (70 Tasks) bestanden: nur lesende Requests, zweiter Lauf ohne Änderungen und ohne
Detail-Abrufe, keine toten Links, neue Kommentare und Änderungen an Unteraufgaben werden erkannt (damit ist R11b,
eine zusätzliche Prüfung dafür, nicht nötig).

Noch offen:

- [ ] **Stichprobe von 10 Tasks** gegen Asana: Titel, Status, Fälligkeit, Abschnitt, eigene Felder, Unteraufgaben,
      Kommentare (auch an Unteraufgaben), Anhänge (auch Google Drive u. ä.).
- [ ] **Lauf ohne `--project`** in einen neuen Ordner. Prüfen: „My Tasks“ ohne Projekt, Tasks in mehreren Projekten,
      Projekte mit mehr als 100 Tasks, erledigte Tasks (`--include-completed`).

```bash
python3 -m src.cli export --vault ~/asana-test-voll --include-completed --debug
```

Prüfen, dass nur gelesen wurde (erste Zeile zählt Treffer, zweite darf nichts ausgeben) und keine Links ins Leere
zeigen. Der Link-Check meldet auch bei einem falschen Pfad nichts, deshalb steht `is_dir` davor.

```bash
V=~/asana-test-voll
grep -h -c '"GET ' $V/_Reports/logs/export-*.log
grep -E '"(POST|PUT|PATCH|DELETE) ' $V/_Reports/logs/export-*.log
python3 -c "from pathlib import Path; from tests.conftest import assert_no_dead_links as c; v=Path.home()/'asana-test-voll'; assert v.is_dir(); c(v); print('OK')"
```

Logs und Berichte können Task-Namen, Kundennamen und signierte Download-Links enthalten: vor dem Weitergeben schwärzen.

Bis dahin den Export nicht als einzige Sicherung verwenden.

## Umzugs-Modus

Umgesetzt nach [plans/04-umzug.md](plans/04-umzug.md) (Branch `umzugs-modus`) und
[plans/05-umzug-ausbau.md](plans/05-umzug-ausbau.md) (Branch `umzug-ausbau`), bisher nur gegen die Fake-API getestet.

In Obsidian prüfen:

- [ ] `Board.base` öffnen und eine Karte verschieben: `section` in der Datei ändert sich.
- [ ] Das in der Projekt-`README.md` eingebettete Board zeigt nur dieses Projekt.
- [ ] `Übersicht.base`: „Ohne Datum“, „Überfällig“ samt Formel `tage_ueberfaellig` und „Erledigt (30 Tage)“ zeigen
      Treffer ohne Fehlermeldung. Die Doku beschreibt `isEmpty()` auf fehlenden Properties nicht.
- [ ] Die eingebetteten Ansichten in `Start.md` erscheinen, auch „Aktive Projekte“.
- [ ] „Lange nicht angefasst“ zeigt Treffer ohne Fehlermeldung (Datum wird aus dem Text `modified` gelesen).
- [ ] Mit `hold_sections`: „Zurückgestellt“ zeigt sie, „Offen je Projekt“ nicht.
- [ ] „Offen je Projekt“ zeigt die Gruppen nach Ordner, auch eine über „+ New“ angelegte Karte.

Gegen die echte API prüfen (nur mit Freigabe):

- [ ] Voller Umzugs-Lauf ohne `--project` in einen leeren Ordner, danach `report --umzug`.
- [ ] Liefert `projects/{gid}/tasks` erledigte Tasks ohne `completed_since`? Die Doku sagt es nur für „My Tasks“.
- [ ] Wie heißt der Standard-Abschnitt wirklich? Die Doku nennt ihn nicht (behandelt: „(no section)“,
      „Untitled section“, leer).

- [ ] Lauf mit `--mode migrate`: Werden `dependencies`, `date_value` und `multi_enum_values` akzeptiert und geliefert,
      auch ohne Premium-Konto?
- [ ] Ändert eine neue Abhängigkeit `modified_at` beider Tasks? Sonst bleiben `blocked_by`/`blocks` bis `--full-resync` alt.
- [ ] URL-Form `app.asana.com/1/<workspace>/project/<p>/task/<t>`: in der Doku nicht beschrieben, an echten Links prüfen.

Offene Entscheidungen (vorläufig so umgesetzt):

- [ ] Enhancer: im Umzugs-Modus abgeschaltet. Alternative: an die flachen Properties anpassen.
- [ ] Erledigen im Board: nur über `status`. Alternative: eigene Spalte „Erledigt“.
- [ ] Kalender-Plugin wählen; dann Ansicht über `due` in `Übersicht.base` ergänzen (Ansichts-ID aus dessen Quellcode).
- [ ] Passt der Schwellwert von 300 Zeichen für Notizen? Nach dem ersten Dry-Run entscheiden.

## Sonstiges

- [ ] Code-Review für CLI, Vault-Scanner, `verify` und Rate-Limiter (am 2026-11-29 unterbrochen).
- [ ] Branch nach `main` übernehmen.
