# TODO: Erster Testlauf gegen die echte Asana-API

**Status: teilweise durchgeführt** (2026-11-29), siehe „Ergebnis“ unten

Bisher lief das Tool ausschließlich gegen die Fake-API. Grüne Tests belegen deshalb nicht, dass sich die echte API so
verhält wie angenommen. Bis dieser Lauf durch ist, gilt der Export als **ungeprüft**: nicht als einzige Sicherung
verwenden, nicht per launchd automatisieren.

Der Lauf liest nur aus Asana. Ein KI-Agent startet ihn nur mit ausdrücklicher Freigabe (harte Regel 2).

## Vorbereitung

Ein kleines Projekt wählen, das Anhänge, Unteraufgaben (auch verschachtelt) und Kommentare enthält.
In einen neuen, leeren Ordner exportieren.

```bash
pip install -r requirements.txt
python3 -m src.cli verify
```

## Ablauf

- [ ] **Erster Export**

  ```bash
  python3 -m src.cli export --vault ~/asana-test --project "<Projektname>" --debug
  ```

- [ ] **Nur lesende Requests.** Die erste Zeile muss Treffer liefern (Gegenprobe), die zweite darf nichts ausgeben.

  ```bash
  grep -c '"GET ' ~/asana-test/_Reports/logs/export-*.log
  grep -E '"(POST|PUT|PATCH|DELETE) ' ~/asana-test/_Reports/logs/export-*.log
  ```

- [ ] **Zweiter Export direkt danach** (gleicher Befehl): 0 neue Dateien, keine `_1`-Duplikate, keine Detail-Abrufe
      für unveränderte Tasks (klärt zugleich V4).
- [ ] **Keine toten Links** (im Projektverzeichnis ausführen):

  ```bash
  python3 -c "from pathlib import Path; from tests.conftest import assert_no_dead_links; assert_no_dead_links(Path.home() / 'asana-test'); print('OK')"
  ```

- [ ] **Frontmatter:** Jede Task-Datei hat gültiges Frontmatter mit `asana_gid`.
- [ ] **Stichprobe von 10 Tasks** gegen Asana: Titel, Status, Fälligkeit, Kommentare, Subtasks, Anhänge.
      Besonders auf **Anhänge** achten (der Abrufweg wurde zuletzt korrigiert und ist nur gegen die Fake-API geprüft).
- [ ] **Annahmen aus der Doku-Prüfung** (in der Asana-Doku nicht eindeutig belegt):
      erledigte Tasks kommen in der Projektliste mit (`--include-completed`), „My Tasks“ ohne Projekt wird exportiert,
      eigene Felder zeigen Werte, Google-Drive-/Dropbox-Anhänge erscheinen als Link, Kommentare an Unteraufgaben sind da,
      Projekte mit mehr als 100 Tasks sind vollständig.
- [ ] **V2 klären:** Selbst in der Asana-Oberfläche an einem Test-Task einen Kommentar ergänzen und an einem anderen
      eine Unteraufgabe ändern, dann erneut exportieren. Kommen beide Änderungen im Vault an?
      Falls nein, wird R11b nötig. Mit `--full-resync` lassen sie sich bis dahin nachholen.
- [ ] **Ergebnisse eintragen:** unten, in der Tabelle in Plan 02 („Verifikation gegen die echte API“) und in
      Plan 03 („Abnahme des ersten echten Exports“).

V1 (Rate-Limit des Kontos) steht in der Asana-Dokumentation zum eigenen Tarif; im Debug-Log zeigen 429-Antworten, ob die
Voreinstellung zu hoch ist. V3 ist erledigt, sobald die Anhänge vollständig heruntergeladen wurden.

**Beim Weitergeben von Logs oder Berichten:** Sie können Task-Namen, Kundennamen und signierte Download-Links
enthalten. Vorher schwärzen.

## Ergebnis

2026-11-29, durch den User, ein Projekt mit 70 Tasks, Stand vor der Umstellung auf das kompakte Dateiformat:

| Prüfung | Ergebnis |
|---|---|
| Nur lesende Requests (Debug-Log) | bestanden |
| Zweiter Lauf | bestanden: 70 unverändert, 0 neu, keine Detail-Abrufe (V4) |
| Geänderter Task wird erkannt | bestanden (Art der Änderung nicht notiert) |
| Keine toten Links | bestanden |
| Stichprobe gegen Asana | offen |
| V2 (Kommentar, Unteraufgabe) | offen |
| Lauf ohne `--project` (inkl. „My Tasks“) | offen |

Der Link-Check meldet auch bei einem nicht vorhandenen Ordner „OK“: vorher prüfen, dass der Pfad stimmt.
Mit `--project` werden „My Tasks“ nicht exportiert.
