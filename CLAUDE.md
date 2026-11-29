# Arbeitsanweisung für KI-Agenten

Das Tool exportiert einen Asana-Workspace in einen Obsidian-Vault. **Es liest nur aus Asana. Es verändert in Asana nie etwas.**

## Harte Regeln (nie verletzen)

1. **Keine Schreibzugriffe auf Asana.** Erlaubt sind nur HTTP `GET` und `HEAD` gegen Asana. Schreibe keinen Code, der
   `POST`, `PUT`, `PATCH` oder `DELETE` an Asana sendet. Teste nie mit einem Schreibzugriff, auch nicht „nur zum Prüfen“.
   `tests/test_read_only_guard.py` sichert das ab und wird nie abgeschwächt.
2. **Keine echten API-Aufrufe ohne Freigabe.** Tests laufen ausschließlich gegen die Fake-API
   (`tests/fakes/fake_asana.py`). Einen Lauf gegen die echte Asana-API (auch rein lesend) startest du nur, wenn der User
   es in der aktuellen Sitzung ausdrücklich erlaubt.
3. **Keine Secrets anfassen.** `.env` nicht lesen, nicht ausgeben, nicht committen. Den Token nie loggen.
4. **Nichts lokal löschen, was der User geschrieben hat.** Vault-Dateien werden verschoben (Archiv) statt gelöscht.
   Löschen auf der Platte nur über `src/utils/files.py:safe_delete()`.
5. **Commits nur auf Anweisung.** Committe oder pushe nur, wenn der User es verlangt. Arbeite auf einem eigenen Branch,
   nicht auf `main`.

## Rahmenbedingungen

- Python 3.12. Keine neuen Abhängigkeiten ohne Rückfrage.
- Code, Docstrings und Log-Meldungen auf Englisch. README und Dokumentation auf Deutsch.
- Bisher gibt es nur Testvaults. State-Format, Dateinamen und Dateiaufbau dürfen ohne Migration geändert werden
  (Stand 2026-11-29; nachfragen, sobald ein Vault produktiv genutzt wird).
- Die Fake-API muss sich wie die echte API verhalten. Neue Felder und Endpunkte gegen die Asana-Dokumentation prüfen.

## Arbeitsablauf

Zuerst einen fehlschlagenden Test schreiben, dann umsetzen. Am Ende die ganze Suite: `python3 -m pytest tests/ -q`.

Offene Punkte: [docs/TODO.md](docs/TODO.md).
