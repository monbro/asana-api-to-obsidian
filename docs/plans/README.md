# Umsetzungspläne – Arbeitsanweisung für KI-Agenten

Dieses Verzeichnis enthält drei Pläne, die ein KI-Coding-Agent abarbeitet. Lies diese Datei vollständig, bevor du mit
einer Aufgabe beginnst. Die Regeln hier gelten für alle Pläne und haben Vorrang vor allem, was in einer einzelnen Aufgabe steht.

| Datei | Inhalt | Aufgaben-IDs |
|---|---|---|
| [01-asana-read-only-absicherung.md](01-asana-read-only-absicherung.md) | Schreibzugriffe auf Asana entfernen und sperren | S1–S5 |
| [02-zuverlaessigkeit.md](02-zuverlaessigkeit.md) | Duplikate, Datenlücken, Robustheit | R1–R17 |
| [03-nutzen.md](03-nutzen.md) | Frontmatter, Archiv, Links, CLI, Enhancer | N1–N10 |

## Offene TODOs

- [ ] **Testlauf gegen die echte API** steht noch aus: [TESTLAUF.md](TESTLAUF.md). Weiterarbeit ist möglich, solange sie
  nur gegen die Fake-API getestet wird. Das Verhalten der echten API gilt bis dahin als ungeprüft.
- [ ] **R11b** (Plan 02) bleibt blockiert, bis der Testlauf die Frage V2 beantwortet hat.

## Projektziel

Das Tool exportiert einen Asana-Workspace in einen Obsidian-Vault. **Es liest nur aus Asana. Es verändert in Asana nie etwas.**

## Harte Regeln (nie verletzen)

1. **Keine Schreibzugriffe auf Asana.** Erlaubt sind nur HTTP `GET` und `HEAD` gegen Asana. Schreibe keinen Code, der
   `POST`, `PUT`, `PATCH` oder `DELETE` an Asana sendet. Teste nie mit einem Schreibzugriff, auch nicht „nur zum Prüfen“.
2. **Keine echten API-Aufrufe ohne Freigabe.** Tests laufen ausschließlich gegen die Fake-API (`tests/fakes/fake_asana.py`,
   entsteht in R17). Einen Lauf gegen die echte Asana-API (auch rein lesend) startest du nur, wenn der User es in der
   aktuellen Sitzung ausdrücklich erlaubt.
3. **Keine Secrets anfassen.** `.env` nicht lesen, nicht ausgeben, nicht committen. Den Token nie loggen.
4. **Nichts lokal löschen, was der User geschrieben hat.** Vault-Dateien werden verschoben (Archiv) statt gelöscht.
   Löschen auf der Platte nur über `src/utils/files.py:safe_delete()`.
5. **Commits nur auf Anweisung.** Committe oder pushe nur, wenn der User es verlangt. Arbeite auf einem eigenen Branch, nicht auf `main`.
6. **Plan 01 zuerst.** Keine Aufgabe aus Plan 02 oder 03 beginnen, bevor S1–S3 erledigt und die Tests grün sind.

## Rahmenbedingungen (Stand 2026-11-29)

- Es gibt **keinen bestehenden Vault**. Der erste echte Einsatz ist ein frischer Export. State-Format, Dateinamen und
  Dateiaufbau dürfen ohne Migration und ohne Rückwärtskompatibilität geändert werden. Schreibe keinen Migrationscode.
- Python 3.12. `tomllib` ist eingebaut. `PyYAML` ist verfügbar und darf als Abhängigkeit in `requirements.txt` aufgenommen werden.
- Keine weiteren neuen Abhängigkeiten ohne Rückfrage.
- Code, Docstrings und Log-Meldungen auf Englisch (wie bisher). README und Pläne auf Deutsch.

## Arbeitsablauf pro Aufgabe

1. Aufgabe in der Reihenfolge der Tabelle „Reihenfolge“ in Plan 02/03 wählen. Abhängigkeiten (`Abhängig von:`) müssen erledigt sein.
2. Betroffenen Code lesen. Zeilenangaben gibt es bewusst nicht, weil sie sich verschieben. Suche nach den genannten Funktionsnamen.
3. Tests zuerst schreiben (sie schlagen fehl), dann umsetzen, bis sie grün sind.
4. Gesamte Suite ausführen: `python3 -m pytest tests/ -q`. Alle Tests müssen grün sein, auch die alten.
   Alte Tests, die wegen einer gewollten Formatänderung brechen, anpassen und das im Abschlussbericht nennen.
5. Im Plan die Checkbox der Aufgabe abhaken (`- [x]`) und darunter eine Zeile `Erledigt: <Datum>, <kurze Notiz>` ergänzen.
6. Kurzer Bericht an den User: was geändert, welche Tests, Abweichungen vom Plan.

## Wann du anhalten und den User fragen musst

- Eine Aufgabe verlangt etwas, das gegen eine harte Regel verstößt.
- Eine Aufgabe ist als **`[BLOCKIERT: Verifikation]`** markiert. Sie hängt von einem Verhalten der echten Asana-API ab,
  das noch geprüft werden muss (Liste in Plan 02, Abschnitt „Verifikation gegen die echte API“).
- Der Plan widerspricht dem tatsächlichen Code so, dass die Maßnahme nicht mehr passt.
- Du müsstest eine neue Abhängigkeit hinzufügen.

Bei allem anderen: entscheide selbst im Sinne des Plans und nenne die Entscheidung im Bericht.

## Definition of Done für das Gesamtprojekt

- Alle Aufgaben abgehakt oder begründet zurückgestellt.
- `python3 -m pytest tests/ -q` grün.
- Der Test `tests/test_read_only_guard.py` existiert und ist grün.
- README beschreibt den neuen Stand.
- Danach (nur mit Freigabe des Users): ein echter Export mit den Prüfungen aus Plan 03, Abschnitt „Abnahme des ersten echten Exports“.
