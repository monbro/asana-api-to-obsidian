# Plan 04: Umzugs-Modus (Asana → Obsidian als neues Zuhause)

Stand: 2026-11-29. Zielgruppe: KI-Agent, der den Plan umsetzt. Vorher [CLAUDE.md](../../CLAUDE.md) lesen; die harten
Regeln dort gehen diesem Plan immer vor.

## Ziel

Neben dem bestehenden **Spiegel-Modus** (`mirror`, heutiges Verhalten, bleibt unverändert) gibt es einen
**Umzugs-Modus** (`migrate`). Im Umzugs-Modus ist Obsidian das neue Zuhause: Die Dateien gehören dem User, sind
zum Arbeiten in Obsidian gebaut und enthalten möglichst wenig Asana-Ballast. Asana wird weiterhin nur gelesen.

## Rahmen und Entscheidungen des Users

- Der Modus wird per Parameter gewählt: `export --mode mirror|migrate`, Standard `mirror`.
- Der User ist die einzige Person in seinen Projekten. Es gab zwei Asana-Konten, beide gehören ihm. Personen-Notizen,
  Zuständige und Follower bringen also nichts und entfallen im Umzugs-Modus (siehe Phase 3).
- Gewünscht sind: native Kanban-Ansicht von Bases, Kalender, Smart Connections und Homepage.
- Recherche vom 2026-11-29 zu Obsidian:
  - **Kanban ist nativ** seit Obsidian 1.14 (öffentlich seit 2026-10-05) als Bases-Ansicht `type: kanban`. Die Spalten
    kommen aus `groupBy`, Reihenfolge und Sichtbarkeit aus `groupOrder`. Wird eine Karte verschoben, schreibt Obsidian
    den neuen Wert in die Property der Notiz. Gruppiert man nach einer Formel, lassen sich Karten nicht verschieben.
    Checkboxen innerhalb einer Notiz werden keine Karten.
  - **Kalender ist nicht nativ** (laut Roadmap „Planned“). Für Bases gibt es die Community-Plugins „Calendar Bases“
    (edrickleong, Fork von ddtam) und „Bases Calendar“.
  - Native Bases-Ansichten: `table`, `cards`, `list`, `kanban`, `map` (Letztere braucht das Maps-Plugin).
  - `this` in einer Base: In einer eingebetteten Base (`![[Datei.base]]`) ist `this` die einbettende Notiz, in einer
    geöffneten `.base` die Base-Datei selbst. Ob das auch für ```` ```base ````-Codeblöcke gilt, sagt die Doku nicht.
    Deshalb werden eigene `.base`-Dateien eingebettet und keine Codeblöcke verwendet.
  - Für Karten-Optionen (Bild-Property, Spaltenbreite) nennt die Doku **keine** YAML-Schlüssel. Diese Schlüssel nicht
    raten: entweder in der echten App gesetzte Werte aus einer `.base`-Datei ablesen (den User bitten) oder weglassen.
  - Quellen: https://obsidian.md/help/bases/views, https://obsidian.md/help/bases/syntax,
    https://obsidian.md/help/bases/views/kanban, https://obsidian.md/roadmap/

## Arbeitsweise

- Eigener Branch, z. B. `umzugs-modus`. Der aktuelle Branch `review-api-und-datenverlust` ist noch nicht in `main`.
  Vor dem Abzweigen den User fragen, ob von diesem Branch oder von `main` aus gearbeitet werden soll.
- Je Phase gilt: erst ein fehlschlagender Test, dann die Umsetzung, dann `python3 -m pytest tests/ -q` komplett grün.
  Nach jeder Phase dem User berichten. Committen nur, wenn er es verlangt.
- Alle Tests laufen gegen `tests/fakes/fake_asana.py`. Jedes neue Feld und jeder neue Endpunkt wird dort so ergänzt,
  wie die Asana-Doku ihn beschreibt (https://developers.asana.com/reference). Feldnamen vorher in der Doku prüfen.
- Der Spiegel-Modus darf sich nicht ändern. Die vorhandenen Tests sichern das ab und werden nicht angepasst, damit sie
  grün werden. Bricht ein bestehender Test, ist die Umsetzung falsch.
- Unterschiede zwischen den Modi nicht als `if migrate:` über den ganzen Code verstreuen. Sie werden in einem Objekt
  gebündelt (siehe Phase 1), das Formatter, Frontmatter und Exporter bekommen.
- Keine neuen Abhängigkeiten.

## Phase 1: Modus als Parameter und im State

**Umsetzung**

- [src/cli.py](../../src/cli.py): `--mode {mirror,migrate}` an `export`, Standard `mirror`. Zusätzlich als `mode` in
  `.asana2obsidian.toml` ([src/config.py](../../src/config.py), `VaultConfig`). Die CLI geht der Datei vor.
- `ExporterSettings.mode` und ein neues Modul `src/export/mode.py` mit einer kleinen Klasse `ExportProfile`
  (Felder wie `wikilinks`, `people`, `flat_fields`, `status_line`, `details_block`, `zones`, `project_readme_once`, …),
  dazu `ExportProfile.for_mode(name)`. Spätere Phasen lesen nur noch dieses Profil.
- State ([src/export/state.py](../../src/export/state.py)) speichert `mode` beim ersten Lauf. Ein Lauf mit anderem
  Modus bricht mit Exit-Code 2 und klarer Meldung ab (falsches Ziel-Vault). Ausnahme: `--rebuild-state`.
- Standard-Konfliktregel im Umzugs-Modus ist `skip`: Eine lokal geänderte Datei wird nie überschrieben. Was Asana
  inzwischen geändert hat, steht im Bericht. `overwrite` und `copy` bleiben wählbar, wenn der User sie ausdrücklich
  angibt.
- Bericht und `--dry-run` zeigen den Modus an.

**Tests** (neue Datei `tests/test_migrate_mode.py`)

- Ohne `--mode` ist das Ergebnis byte-gleich mit dem bisherigen Export (Snapshot eines kleinen Fake-Workspaces).
- Wird `--mode migrate` im Vault eines `mirror`-Laufs gestartet, ist der Exit-Code 2 und es wird nichts geschrieben.
- Im Umzugs-Modus bleibt eine lokal geänderte Datei bei einem zweiten Lauf mit geändertem Asana-Task unberührt und
  steht im Bericht.

## Phase 2: Ruhigere Task-Dateien

Im Umzugs-Modus ist die Datei ein normales Obsidian-Dokument.

**Umsetzung** ([src/export/formatter.py](../../src/export/formatter.py),
[src/export/frontmatter.py](../../src/export/frontmatter.py), [src/export/zones.py](../../src/export/zones.py))

- Keine Statuszeile mit Emojis unter dem Titel, kein „In Asana öffnen“ im Text. `asana_url` und `asana_gid` bleiben
  im Frontmatter als Herkunft und für die GID-Suche.
- Kein `> [!info]- Details`-Block. `created`, `modified` und `completed_at` stehen im Frontmatter.
- Keine `enhancer`- und `user`-Marker. Die ganze Datei gehört dem User. Lokale Änderungen erkennt das Tool weiter am
  Hash im State. Prüfen, dass `--rebuild-state` und der GID-Index ohne Marker funktionieren.
- Keine Überschrift „Eigene Notizen“.
- Kommentare als `> [!quote] 01.01.2026` ohne Namen (siehe Phase 3).
- Neue Property `done` (Datum) aus `completed_at`, damit Kalender und Bases nach Erledigungsdatum filtern können.
- Bilder als Anhang werden als `![[…]]` eingebettet, andere Dateien als `[[…]]` verlinkt. Prüfen, was
  `_attachment_line` heute macht, und nur im Umzugs-Modus ändern. Den ersten Bild-Anhang zusätzlich als Property
  `cover` (Wikilink) setzen, für die Karten-Ansicht.

**Tests**

- Die Datei im Umzugs-Modus enthält keine Marker, keinen Details-Block und keine Statuszeile, aber `asana_gid`.
- Datei verschieben und umbenennen, dann neu exportieren: Die Datei wird über die GID gefunden, kein Duplikat.
- `--rebuild-state` in einem Umzugs-Vault baut den State vollständig auf.
- `cover` und `done` sind gesetzt, wenn ein Bild-Anhang bzw. ein Erledigungsdatum vorhanden ist.

## Phase 3: Personen weglassen

**Umsetzung**

- Im Umzugs-Modus entfallen `assignee`, Follower, „Erstellt von“ und Kommentar-Autoren.
- Sicherheitsnetz: Das Tool sammelt alle unterschiedlichen Personen (Name und E-Mail) eines Laufs. Sind es mehr als
  die in der Konfiguration erlaubten (`own_accounts = ["…", "…"]` in der TOML, standardmäßig das Konto des Tokens aus
  `users/me`), stehen die fremden Personen im Bericht mit Warnung. Es wird trotzdem nichts über sie geschrieben.
  E-Mail-Adressen erscheinen weder im Log noch im Bericht, nur Namen.
- @-Erwähnungen von Personen im Rich Text (`<a data-asana-type="user" …>`) werden zu reinem Text (Name ohne Link).

**Tests**

- Mit zwei Konten aus `own_accounts` kommt keine Warnung, mit einer dritten Person eine Warnung im Bericht.
- Keine E-Mail-Adresse taucht in einer Vault-Datei, im Bericht oder im Log auf.

## Phase 4: Asana-Links werden Wikilinks

**Umsetzung** ([src/export/html_markdown.py](../../src/export/html_markdown.py),
[src/export/gid_index.py](../../src/export/gid_index.py), [src/export/exporter.py](../../src/export/exporter.py))

- Links auf Tasks und Projekte in Beschreibungen, Kommentaren und Unteraufgaben werden zu Wikilinks, wenn das Ziel im
  Vault liegt. Erkennungsmerkmale: das Attribut `data-asana-gid` (mit `data-asana-type` `task` oder `project`) und
  URL-Formen wie `app.asana.com/0/<projekt>/<task>`, `/0/0/<gid>`, `/0/<projekt>/<task>/f` und das neue Format
  `/1/<workspace>/project/<p>/task/<gid>`. Alle Formen in der Asana-Doku nachschlagen, nicht nur diese.
- Ein Ziel, das erst später im Lauf exportiert wird, ist beim Schreiben noch nicht bekannt. Deshalb nach allen Tasks
  ein Link-Durchgang über die in diesem Lauf geschriebenen Dateien. Danach den Hash im State aktualisieren, sonst gilt
  die Datei beim nächsten Lauf als lokal geändert. Links auf nicht exportierte Tasks bleiben Asana-URLs.
- Wikilinks vault-relativ und mit Alias, wie `ObsidianFormatter.wikilink`.

**Tests**

- Task A verlinkt Task B (B wird später exportiert): A enthält `[[Pfad/B|B]]`.
- Ein Link auf einen nicht exportierten Task bleibt eine Asana-URL.
- Zweiter Lauf ohne Änderungen: Keine Datei gilt als lokal geändert.
- `assert_no_dead_links` aus `tests/conftest.py` ist grün.

## Phase 5: Eigene Felder als eigene Properties, Abhängigkeiten

**Umsetzung**

- Statt der Map `custom_fields` eine Property je Feld, Schlüssel = kleingeschriebener Feldname, Leerzeichen zu `_`,
  Umlaute bleiben. Kollidiert ein Name mit einer festen Property (`status`, `project`, `due`, …), bekommt er das
  Präfix `feld_`.
- Typen: Zahl → Zahl (`number_value`), Datum → Datum (`date_value`, in die opt_fields aufnehmen, Feldnamen in der
  Doku prüfen), Mehrfachauswahl → Liste (`multi_enum_values.name`), Einzelauswahl → Text, Personenfelder → entfallen.
- Abhängigkeiten: `dependencies.gid,dependencies.name,dependents.gid,dependents.name` in `TASK_OPT_FIELDS` nur für
  den Umzugs-Modus aufnehmen. Daraus werden die Properties `blocked_by` und `blocks` als Wikilink-Listen (über den
  Link-Durchgang aus Phase 4). In der Fake-API ergänzen. Ohne Premium-Konto liefert Asana die Felder leer oder gar
  nicht. Beides muss funktionieren.
- `scanner.py` und der Enhancer lesen heute `custom_fields` aus dem Frontmatter. Im Umzugs-Modus statt der Map die
  flachen Properties lesen (Liste der Feldnamen in den State schreiben) oder den Enhancer im Umzugs-Modus abschalten.
  Entscheidung dem User vorlegen, siehe offene Fragen.

**Tests**

- Zahl, Datum, Mehrfachauswahl und Kollision mit `status` werden korrekt abgebildet.
- `blocked_by` zeigt auf die richtige Datei. Fehlen die Felder in der API-Antwort, wird keine Property geschrieben.

## Phase 6: Wissen und To-dos trennen

**Umsetzung**

- Neuer Wert `type: note` neben `task`. Eine Notiz hat kein `status`, keine Checkbox-Optik und erscheint nicht in den
  To-do-Ansichten.
- Klassifizierung in dieser Reihenfolge:
  1. `note_projects` und `task_projects` in der TOML legen ganze Projekte fest.
  2. Sonst Heuristik: kein `due`, kein `start`, keine Unteraufgaben, nicht erledigt und Beschreibung ab 300 Zeichen
     → `note`. Den Schwellwert konfigurierbar machen (`note_min_chars`).
- Der Ordner bleibt das Projekt. Nur die Property unterscheidet die beiden.
- `--dry-run` listet je Projekt, was als Notiz und was als Task eingestuft würde, damit der User die Regeln vorher
  anpassen kann.

**Tests**

- Projektregel geht vor Heuristik. Grenzfälle der Heuristik (299 und 300 Zeichen, mit Fälligkeit, erledigt).

## Phase 7: Projekt-Seiten, Kanban und Übersichten

**Umsetzung** ([src/export/overview.py](../../src/export/overview.py), `_write_project_files` im Exporter)

- Je Projekt eine `Board.base` mit einer Kanban-Ansicht:
  `filters: file.inFolder(this.file.folder)` und `type == "task"`, `groupBy: {property: note.section, direction: ASC}`,
  `groupOrder` = Asana-Abschnitte in Asana-Reihenfolge (`get_project_sections`), dazu `null` für Tasks ohne Abschnitt.
  Eine zweite Ansicht `table` mit derselben Filterung.
- Erledigte Tasks: im Board ausblenden (Filter `status == "open"`). Ob Erledigen über eine eigene Spalte laufen soll,
  ist eine offene Frage. Bis dahin bleibt `status` eine Property, die der User im Table-View ändert.
- `README.md` des Projekts: im Umzugs-Modus **nur einmal anlegen**, nie neu schreiben (sie gehört dem User). Inhalt:
  Beschreibung, alle Status-Updates als Zeitachse (neueste zuerst; heute wird nur das letzte geladen, siehe
  `_load_status`), dann `![[Board.base]]`. `INDEX.md` entfällt im Umzugs-Modus.
- Globale `Übersicht.base` im Umzugs-Modus erweitert: Heute fällig, Überfällig, Nächste 7 Tage, Ohne Datum,
  Erledigt (letzte 30 Tage, über `done`), Notizen (`type == "note"`, Karten-Ansicht), Kürzlich geändert.
  Formeln, z. B. `tage_ueberfaellig`. Die Formel-Syntax gegen https://obsidian.md/help/bases/syntax prüfen.
- Alle `.base`-Dateien wie bisher nur einmal anlegen. Änderungen des Users bleiben.

**Tests**

- `Board.base` ist gültiges YAML mit `type: kanban`, `groupOrder` in Asana-Reihenfolge, Filter auf den Ordner.
- Zweiter Lauf: Die README wird nicht überschrieben, auch wenn sich das Status-Update in Asana geändert hat.
- Status-Updates erscheinen vollständig und sortiert (Fake-API um mehrere Status-Updates mit Paging erweitern).

**Manuelle Prüfung durch den User** (Agent bittet darum, kann es nicht selbst): Board in Obsidian öffnen, Karte
verschieben → `section` in der Datei geändert; eingebettetes Board in der README zeigt nur dieses Projekt.

## Phase 8: Unteraufgaben im Format des Tasks-Plugins

**Umsetzung**

- Unteraufgaben bleiben Checklisten in der Task-Datei. Im Umzugs-Modus im Format des Tasks-Plugins:
  `- [ ] Titel 📅 2026-12-15` (Fälligkeit), `🛫` (Start), `✅ 2026-01-01` (erledigt). Das ist auch ohne Plugin
  lesbar. Format gegen die Doku des Tasks-Plugins prüfen (https://publish.obsidian.md/tasks/).
- Beschreibungen und Kommentare von Unteraufgaben bleiben eingerückt darunter.
- Ein Häkchen gilt im Umzugs-Modus nicht als Konflikt, denn Konfliktregel `skip` lässt die Datei in Ruhe (Phase 1).

**Tests**

- Datumsformat und Emojis stimmen. Erledigte Unteraufgabe hat `[x]` und `✅` mit Datum.

## Phase 9: Kalender, Startseite, Smart Connections

Hier geht es vor allem um Dateien und Anleitung, kaum um Code. Plugin-Einstellungen unter `.obsidian/` werden **nicht**
geschrieben. Das Format ist nicht dokumentiert, und der Ordner gehört dem User.

- **Kalender:** Erst mit dem User klären, welches Plugin er installiert (Calendar Bases oder Bases Calendar; prüfen,
  welches gepflegt wird). Die Ansichts-ID (`type:`) aus dem Quellcode des gewählten Plugins ablesen und eine
  Kalender-Ansicht über `due` in `Übersicht.base` ergänzen. Ist die ID nicht sicher belegt, keine Ansicht erzeugen und
  in der README beschreiben, wie man sie in der App hinzufügt.
- **Startseite:** `Start.md` im Vault-Root, einmal angelegt: eingebettete Ansichten Heute, Überfällig, Nächste 7 Tage
  (`![[Übersicht.base#Heute fällig]]`; ob das Einbetten einzelner Ansichten so geht, in der Doku prüfen), Links auf
  alle Projekt-READMEs, zuletzt geänderte Notizen. In der README steht, wie das Homepage-Plugin auf `Start.md` zeigt.
  Der Enhancer-Teil `personal_dashboard` nutzt Dataview. Im Umzugs-Modus wird stattdessen `Start.md` mit Bases
  angelegt.
- **Smart Connections:** Im Code nichts zu tun. Phase 2 entfernt die Asana-Bausteine, das verbessert die Treffer.
  In der README die Ordner nennen, die in den Einstellungen ausgeschlossen werden sollten: `_Data`, `_Reports`,
  `_Backups`, `_Archive`, `attachments`.

**Tests**

- `Start.md` wird einmal angelegt und danach nicht überschrieben. Alle Links darin zeigen auf vorhandene Dateien.

## Phase 10: Dokumentation und Abschluss

- README (Deutsch): neuer Abschnitt „Umzug nach Obsidian“: Modus wählen, Ablauf, was entfällt, Plugins (Kanban nativ
  ab 1.14, Kalender-Plugin, Homepage, Smart Connections mit Ausschlussordnern, optional Tasks), empfohlene
  Einstellungen. `SUBTASK_FORMAT_EXAMPLE.md` um ein Beispiel im Umzugs-Modus ergänzen.
- Empfohlener Ablauf für den User:
  1. `export --mode migrate --dry-run` in einen neuen Ordner, Einstufung Notiz/Task prüfen.
  2. Echter Lauf. Weitere Läufe holen Neues aus Asana nach, ohne lokal Bearbeitetes zu überschreiben.
  3. Wenn Asana nicht mehr benutzt wird: einfach nicht mehr exportieren. Ein Abschluss-Befehl ist nicht nötig.
- [docs/TODO.md](../TODO.md) aktualisieren: Umzugs-Modus erledigt, offene Fragen übernehmen.
- Ganze Suite grün, `tests/test_read_only_guard.py` unverändert.
- Ein Lauf gegen die echte API (lesend) **nur nach ausdrücklicher Freigabe des Users** in der Sitzung, mit den
  Prüfbefehlen aus `docs/TODO.md` (nur GET, keine toten Links).

## Offene Fragen an den User (vor der jeweiligen Phase stellen)

1. Branch: von `review-api-und-datenverlust` oder von `main` abzweigen? (vor Phase 1)
2. Enhancer im Umzugs-Modus: an die flachen Felder anpassen oder abschalten? (Phase 5)
3. Erledigen im Board: eigene Spalte „Erledigt“ (dann muss `status` zur Spalten-Property werden und `section` wandert
   in eine zweite Ansicht) oder nur über `status`? (Phase 7)
4. Welches Kalender-Plugin? (Phase 9)
5. Heuristik für Notizen: Passt der Schwellwert 300 Zeichen? Nach dem ersten Dry-Run fragen. (Phase 6)

## Nicht im Umfang

- Schreiben nach Asana in irgendeiner Form.
- Personen-Notizen (der User arbeitet allein).
- Wiederholungsregeln von Tasks: Die Asana-API stellt sie nicht verlässlich bereit. Erst prüfen, nicht raten.
- Plugin-Einstellungen unter `.obsidian/`.
