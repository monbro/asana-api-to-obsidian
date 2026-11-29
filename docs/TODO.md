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

## Sonstiges

- [ ] Code-Review für CLI, Vault-Scanner, `verify` und Rate-Limiter (am 2026-11-29 unterbrochen).
- [ ] Branch nach `main` übernehmen.
