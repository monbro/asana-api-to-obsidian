# Plan 05: Umzug ausbauen

Stand: 2026-11-30 (Antworten des Users eingearbeitet). Zielgruppe: KI-Agent, der den Plan umsetzt, und der User,
der die offenen Fragen entscheidet. Vorher [CLAUDE.md](../../CLAUDE.md) und [04-umzug.md](04-umzug.md) lesen. Die
harten Regeln in CLAUDE.md gehen vor.

**Umgesetzt am 2026-11-30** (Branch `umzug-ausbau`): Phasen 1, 2, 3, 5, 6, 7, 8. Phase 4 bleibt zurückgestellt.
Offene Prüfungen stehen in [TODO.md](../TODO.md). In der App bestätigt: „None“ steht links, `Projekte.base` ist
anklickbar. „+ New“ lässt `project` leer, deshalb gruppieren „Offen je Projekt“ und „Zurückgestellt“ nach
`file.folder` (Phase 8). Abweichungen vom Text unten:

- Phase 7: Das Tool sendet kein `completed_since`; Asana liefert ohne den Parameter auch Erledigtes, gefiltert wird
  lokal. Getestet ist deshalb, dass erledigte Tasks ankommen.
- Phase 5: `someday` richtet sich nach der jüngsten Änderung von Projekt **oder** Tasks, damit Projekte mit alter
  Projektbeschreibung und neuen Tasks nicht als ruhend gelten.

## Ausgangslage

Der Umzugs-Modus (Plan 04) wurde mit dem Projekt „Finding a Job“ (55 Einträge, 11 Abschnitte) in Obsidian
ausprobiert. Board und `Start.md` funktionieren. Beobachtet:

1. **Karten sind wenig aussagekräftig.** Jede Karte zeigt `due` und `start` mit „—“. Im Projekt hat kein Task ein
   Datum (der User nutzt Fälligkeiten nur in wenigen Projekten).
2. **`Übersicht.base` wirkt leer.** Die erste Ansicht ist „Heute fällig“, ohne Datum also 0 Treffer.
3. **Asanas Standard-Abschnitt** heißt „(no section)“ und wird eine eigene Spalte. Daneben gibt es Obsidians Spalte
   „None“ für Dateien ohne `section`. Das sind zwei Spalten für dasselbe. „None“ steht ganz rechts, weil
   `board_base()` den Leereintrag ans Ende von `groupOrder` setzt.
4. **Abschnitte sind Arbeitsstände, keine Zustände.** Der User hat die Abschnitte in jedem Projekt selbst und
   uneinheitlich benannt. Laut User:
   - **Erledigt** heißt in Asana „abgehakt“ (`completed`). Diese Tasks fehlen im Testlauf, weil er ohne
     `--include-completed` lief. „Done (beworben)“ ist ein Arbeitsstand („beworben“), kein Erledigt.
   - **Archiviert** hat der User als Abschnitt nicht verwendet. Archivierte Asana-Projekte gibt es weiterhin.
   - **Zurückgestellt** heißt in manchen Projekten ein Abschnitt wie „= on Hold“ oder „@ToRemember & Hold“. Die
     Namen sind uneinheitlich.
5. **Dateinamen:** `?`, `:` und `/` werden zu `_` („Liste bewerben_“, „beworben_ Jobs - TERTIA“). Auf den Karten
   steht der Dateiname.
6. **Viele Einträge sind im Kern ein Link** (Stellenanzeige, Plattform). Der Link steht nur im Text.
7. **Echte Asana-Links** haben die Form `app.asana.com/1/<workspace>/project/<p>/task/<t>`. Das bestätigt
   die Annahme aus Plan 04. Links auf Tasks anderer Projekte bleiben bis zum vollen Lauf Asana-URLs.
8. Obsidian schreibt `Board.base` beim Öffnen selbst um: `note.section` → `section`, `null` → leerer Eintrag.
   Das ist harmlos. Aber geänderte `.base`-Dateien lassen sich nicht mehr am Inhalt als „unverändert“ erkennen.
9. **„+ New“ im Board funktioniert.** Eine dort angelegte Karte erscheint sofort in der Spalte „None“, egal in welcher
   Spalte man klickt. Sie besteht also den Filter (`type == "task"`, `status == "open"`). Bases übernimmt
   offenbar Werte aus Gleichheits-Filtern, aber nicht die Spalte. Folge: Die Gleichheits-Filter müssen bleiben.

## Entscheidung: Ordner je Abschnitt

Die Idee des Users: Im Projektordner liegt je Abschnitt ein Unterordner, die Task-Dateien liegen darin. Der Dateibaum
zeigt dann dieselbe Gliederung wie das Board. Der User ist unsicher, ob das die Dinge verkompliziert.

**Empfehlung: zurückstellen (Phase 4 wird vorerst nicht umgesetzt).** Gründe:

- Die Abschnitte des Users sind Arbeitsstände. Karten wandern zwischen Spalten. Obsidian ändert dabei die Property
  `section`, verschiebt aber die Datei nicht. Nach dem ersten Verschieben im Board stimmen Ordner und Spalte nicht
  mehr überein. Das Tool darf die Datei dann nicht nachziehen, denn sie gehört dem User.
- Neue Karten über „+ New“ landen ohne Abschnitt im Projektordner (Beobachtung 9), also nicht im passenden
  Unterordner.
- Den Überblick nach Abschnitt liefern schon das Board und die Abschnittsliste in der Projekt-`README.md` (Phase 5).
  Die Tabellenansicht im Board lässt sich nach `section` sortieren.

Wieder aufgreifen, wenn ein Projekt eindeutig Themen statt Arbeitsstände als Abschnitte hat (Wissenssammlung,
Methoden) und der User dort im Dateibaum sucht. Die Spezifikation steht unten in Phase 4.

## Entscheidung: Kartenbild

Kein Kartenbild. Asana-Tasks haben kein Titelbild, und die meisten Anhänge sind Dokumente. Der User kann in der App
selbst eine Bild-Property für die Karten wählen. Das Tool setzt dafür nichts.

## Arbeitsweise

Wie Plan 04: eigener Branch (vom Stand `umzugs-modus` aus), je Phase erst ein fehlschlagender Test, dann die
Umsetzung, dann `python3 -m pytest tests/ -q` komplett grün. Der Spiegel-Modus bleibt byte-gleich
(`tests/mirror_snapshot.py`). Unterschiede laufen über `ExportProfile`. Nach jeder Phase dem User berichten.

## Phase 1: Board und Übersicht passen sich den Daten an

**Umsetzung** ([src/export/overview.py](../../src/export/overview.py))

- Karten-Properties des Boards (`order`) aus den Daten des Projekts beim Anlegen ableiten: `due` und `start` nur,
  wenn mindestens ein Task im Projekt sie hat. Dazu `link` und `subtasks` (Phase 2) und `tags`, wenn vorhanden.
- Asanas Standard-Abschnitt („(no section)“, „Untitled section“; Namen in der Asana-Doku prüfen, zusätzlich: der
  Abschnitt ohne Namen) nicht als `section` schreiben. Diese Tasks landen in der Spalte „None“. Dort landen auch
  neue Karten aus „+ New“. „None“ ist damit der Eingang des Projekts.
- `groupOrder`: Leereintrag an den **Anfang** statt ans Ende, damit der Eingang links steht. Ob Bases das beachtet,
  prüft der User in der App (siehe unten). Wenn nicht, bleibt „None“ rechts. Das ist kein Fehler.
- Die Gleichheits-Filter `type == "task"` und `status == "open"` im Board bleiben unverändert. Von ihnen hängt ab,
  dass „+ New“ eine sichtbare Karte erzeugt (Beobachtung 9).
- `Übersicht.base`: erste Ansicht „Offen je Projekt“, gruppiert nach `project`, danach die Datums-Ansichten. Neue
  Ansicht „Offen je Abschnitt“ (gruppiert nach `section`) und „Lange nicht angefasst“ (`modified` älter als 1 Jahr,
  offen). Das hilft beim Aufräumen alter Projekte ohne Daten.
- `Start.md`: Die Datums-Ansichten bleiben. Zusätzlich „Kürzlich geändert“ und eine Projektliste als Base über
  `type == "project"` statt fester Links, damit später hinzugekommene Projekte erscheinen (siehe Phase 5).

**Tests**

- Projekt ohne Datum: `Board.base` enthält kein `due`/`start` in `order`. Mit einem Datum: beide enthalten.
- Task im Abschnitt „(no section)“ hat keine Property `section`. `groupOrder` enthält „(no section)“ nicht und
  beginnt mit dem Leereintrag.
- Board-Filter enthält weiterhin `type == "task"` und `status == "open"` als Gleichheit.
- Erste Ansicht in `Übersicht.base` ist „Offen je Projekt“.

**Manuell (User):** Neues `Board.base` öffnen. Steht „None“ jetzt links?

## Phase 2: Mehr Inhalt auf die Karte

Bases zeigt auf Karten nur Properties, keinen Text aus der Datei. Was auf der Karte stehen soll, muss also in den
Frontmatter.

**Umsetzung** ([src/export/frontmatter.py](../../src/export/frontmatter.py))

- `link`: der erste externe Link (nicht `app.asana.com`) aus der Beschreibung, wenn die Beschreibung im Wesentlichen
  aus Links besteht oder mit einem Link beginnt. Regel mit Beispielen aus dem Testvault festlegen. Auf der Karte ist
  der Link klickbar.
- `subtasks`: offene/alle Unteraufgaben als Text `2/5`, nur wenn es welche gibt.
- Kein `summary` (erste Zeile der Beschreibung im Frontmatter). Der User will den Text nicht doppelt in der Datei.
  Ohne `link` und `subtasks` zeigt die Karte nur den Namen.

**Tests**

- Beschreibung „https://example.org/job\n\nmaybe?“ → `link: https://example.org/job`.
- Beschreibung ohne Link: kein `link`. Asana-Links zählen nicht.
- `subtasks: 1/3` bei drei Unteraufgaben, eine davon offen.

## Phase 3: Zurückgestellte Abschnitte

Neu gefasst nach den Antworten des User. Es gibt keine Abschnitte für „erledigt“ oder „archiviert“. Erledigt ist der
Asana-Status `completed`, und der kommt im Umzug mit (Phase 7). Bleibt „zurückgestellt“, und das ist **kein neuer
Status**:

- `status` bleibt Asanas Wahrheit (`open`/`completed`). Ein dritter Wert würde Board-Filter und „+ New“ stören
  (Beobachtung 9).
- Zurückgestellt ist eine Eigenschaft des **Abschnitts**. Die Bases erkennen sie an `section`, nicht an einer
  Property in der Task-Datei. Verschiebt der User eine Karte aus „= on Hold“ heraus, ist sie sofort wieder normal
  offen. Eine beim Export gesetzte Property wäre dann veraltet.

**Umsetzung**

- Die Abschnittsnamen sind je Projekt ganz unterschiedlich (Antwort des User). Eine Erkennung über Suchwörter
  träfe nur einen Teil. Deshalb wählt der User die Abschnitte selbst aus, das Tool rät nicht:

  ```toml
  [umzug]
  hold_sections = ["= on Hold", "@ToRemember & Hold", "Parkplatz"]
  ```

  Standard: leer. Dann gibt es keine zurückgestellten Abschnitte, und die Ansicht „Zurückgestellt“ entfällt.
- Hilfe beim Ausfüllen: `--dry-run` gibt am Ende alle Abschnittsnamen aller Projekte als fertigen TOML-Block aus,
  je Projekt als Kommentar gruppiert, jeder Name auskommentiert. Der User entfernt bei den passenden Namen das `#`
  und kopiert den Block in seine TOML. Namen mit `hold`, `später`, `irgendwann`, `someday` oder `remember` stehen
  oben im Projekt und tragen den Hinweis `# Vorschlag`, sind aber ebenfalls auskommentiert.

  ```toml
  [umzug]
  hold_sections = [
    # Finding a Job
    # "@ToRemember & Hold",  # Vorschlag
    # "Bewerben Leipzig 2024",
    # "Done (beworben)",
  ]
  ```

- Ein Name in `hold_sections`, der in keinem Projekt vorkommt, steht im Bericht als Warnung (Tippfehler).
- Die Namen aus `hold_sections` gehen als Liste in die Filter der Bases, z. B.
  `!["= on Hold", "@ToRemember & Hold"].contains(section)`. Listen-Syntax und `contains` in der Bases-Doku prüfen.
  Die Liste entsteht beim Anlegen der `.base`-Dateien. Danach gehören sie dem User, später hinzugekommene
  Abschnitte trägt er selbst nach.
- `Übersicht.base`: „Offen je Projekt“, „Offen je Abschnitt“ und „Lange nicht angefasst“ schließen zurückgestellte
  Abschnitte aus. Neue Ansicht „Zurückgestellt“ zeigt nur sie, gruppiert nach `project`.
- Board: zurückgestellte Abschnitte bleiben eigene Spalten, ans Ende von `groupOrder`.

**Tests**

- Ohne `hold_sections`: keine Ausschluss-Filter, keine Ansicht „Zurückgestellt“, „= on Hold“ ist eine normale
  Spalte.
- Mit `hold_sections = ["= on Hold"]`: Task dort hat `status: open` und keine zusätzliche Property.
- Dry-Run gibt einen TOML-Block mit allen Abschnitten aus, alle auskommentiert, „@ToRemember & Hold“ mit
  `# Vorschlag`. Der Block ist gültiges TOML (mit `tomllib` parsen).
- Unbekannter Name in `hold_sections` erscheint als Warnung im Bericht.
- „Offen je Projekt“ enthält den Ausschluss-Filter mit „= on Hold“. „Zurückgestellt“ enthält ihn positiv.
- Board: „= on Hold“ steht in `groupOrder` hinter den anderen Abschnitten.
- Dry-Run nennt den Abschnitt.

## Phase 4: Unterordner je Abschnitt (zurückgestellt)

Nicht umsetzen, siehe „Entscheidung: Ordner je Abschnitt“. Spezifikation für später:

- TOML: `section_folders = ["Methoden Koffer", …]` (Projektnamen). Standard: leer. Kein `"all"`, weil die meisten
  Projekte Arbeitsstände als Abschnitte haben.
- Nur beim **Anlegen** einer Datei: Zielordner `<Projekt>/<Abschnitt>/`
  ([src/export/exporter.py](../../src/export/exporter.py), `_default_path`). Bestehende Dateien werden nie
  verschoben. Der Bericht nennt Dateien, deren Abschnitt sich seitdem geändert hat.
- Kein Unterordner für den Standard-Abschnitt und für Tasks ohne Abschnitt.
- `attachments/` bleibt auf Projektebene. Anhänge werden von mehreren Tasks geteilt.
- Ordnernamen über `sanitize_filename`. Zwei Abschnitte mit gleichem bereinigtem Namen bekommen `_1`.
- Prüfen: GID-Index, Archiv (`_Archive/<Grund>/<Projekt>/`, ohne Abschnitt), Referenzdateien, Link-Durchgang und
  `assert_no_dead_links` mit der tieferen Ebene. Der Board-Filter `file.inFolder(this.file.folder)` schließt
  Unterordner ein.

## Phase 5: Projekt-Seiten als Einstieg

**Umsetzung**

- README-Frontmatter: `type: project`, dazu `projekt_status: active|someday|archived`. Standard: `archived`
  für archivierte Asana-Projekte, `someday` für Projekte ohne Änderung seit mehr als einem Jahr, sonst `active`.
  Bei `project` ohne `modified` stattdessen die jüngste Task-Änderung verwenden.
- Weitere Properties: `offene_tasks` (Anzahl beim Export), `abschnitte` (Anzahl). Nur beim Anlegen, danach gehört die
  Datei dem User.
- Neue `Projekte.base` im Vault-Root: Karten-Ansicht aktiver Projekte, Tabelle aller Projekte. `Start.md` bettet
  „Aktive Projekte“ daraus ein, statt fester Links.
- README-Text: Liste der Abschnitte in Asanas Reihenfolge mit Anzahl offener Tasks, zurückgestellte markiert. Das
  ersetzt den Überblick, den Unterordner im Dateibaum geben würden.

**Tests**

- Archiviertes Projekt → `projekt_status: archived`. Projekt mit letzter Änderung vor zwei Jahren → `someday`.
- README enthält die Abschnittsliste mit Anzahlen, „= on Hold“ markiert.
- `Start.md` enthält `![[Projekte.base#Aktive Projekte]]`, keine toten Links.

## Phase 6: Lesbare Dateinamen

**Umsetzung** ([src/utils/files.py](../../src/utils/files.py), nur im Umzugs-Modus)

- Ersetzungen statt `_`: `?` und `!` am Ende entfallen, `:` → ` -`, `/` und `\` → `-`, `|` → `-`, `"` → `'`,
  `<>` → `()`. Mehrfache Leerzeichen und `_` am Ende entfernen. `#^[]` bleiben ausgeschlossen (Wikilinks).
- Sehr lange Namen (Webseiten-Titel wie „Hostessjobs_ Messehostessen für Leipzig (m_w_d) – 23,00 € …“) auf
  80 Zeichen an einer Wortgrenze kürzen. Der volle Name steht als `# Titel` in der Datei und als `aliases`, damit die
  Suche und das Verlinken ihn finden.
- Nur für neu angelegte Dateien. Bestehende werden nicht umbenannt.

**Tests**

- „Liste bewerben?“ → `Liste bewerben.md`. „beworben: Jobs“ → `beworben - Jobs.md`.
- Langer Name → höchstens 80 Zeichen, `aliases` enthält den vollen Namen. Kollisionen bekommen `_1`.

## Phase 7: Vollständigkeit des Umzugs prüfen

Damit der User Asana guten Gewissens abschalten kann.

**Umsetzung**

- Im Umzugs-Modus sind `--include-completed` und `--include-archived` Standard (abschaltbar mit
  `--no-completed`/`--no-archived`; vom User am 2026-11-30 bestätigt). Für einen Umzug soll nichts fehlen. Erledigte (abgehakte) Tasks liegen mit
  `status: completed` im Projektordner, nicht im Archiv. Das Board zeigt sie nicht, „Erledigt“ in `Übersicht.base`
  schon.
- Neuer Abschnitt im Bericht „Umzugsstand“:
  - Tasks in Asana (geladen) gegen Dateien im Vault. Fehlende einzeln mit Grund (Fehler, übersprungen, gefiltert).
  - Anhänge: heruntergeladen, nur verlinkt (Google Drive u. a., die bleiben extern), fehlgeschlagen.
  - Verbleibende Asana-Links im Vault (`app.asana.com` außerhalb von `asana_url`), je Datei. Nach dem Abschalten
    von Asana sind das tote Links.
  - Lokal bearbeitete Dateien, deren Asana-Stand neuer ist (aus Plan 04).
- `python3 -m src.cli report --vault … --umzug`: zeigt nur diesen Abschnitt.

**Tests**

- Umzugs-Modus ohne Schalter lädt erledigte Tasks (Fake-API-Aufruf enthält `completed_since` passend).
- Ein fehlgeschlagener Task erscheint unter „fehlt“. Ein Link auf ein nicht exportiertes Projekt erscheint unter
  „verbleibende Asana-Links“.
- Ohne Fehler: „vollständig“.

**Gegen die echte API** (nur mit Freigabe des Users): ein voller Lauf ohne `--project` in einen leeren Ordner,
danach `report --umzug`.

## Phase 8: Neue Einträge in Obsidian

Nach dem Umzug legt der User neue Tasks in Obsidian an. „+ New“ im Board funktioniert bereits (Beobachtung 9). Die
neue Karte steht im Eingang „None“ und lässt sich von dort in eine Spalte ziehen.

**Umsetzung**

- Vorlage `_Vorlagen/Task.md` (Core-Plugin „Templates“) mit `type: task`, `status: open`, `project`, einmalig
  anlegen. Sie ist für Dateien, die nicht über das Board entstehen (Dateibaum, Befehl „Neue Notiz“). Ohne
  `type` und `status` zeigt das Board diese nicht an.
- README-Abschnitt „Nach dem Umzug arbeiten“: neuer Task über „+ New“ oder die Vorlage, erledigen
  (`status: completed`), zurückstellen (in die Hold-Spalte ziehen), verschieben.

**Tests**

- Vorlage existiert im Umzugs-Modus, enthält `type: task` und `status: open`, wird bei einem zweiten Lauf nicht
  überschrieben.

**Manuell (User, optional):** Eine über „+ New“ angelegte Datei öffnen: In welchem Ordner liegt sie, und steht
`project` im Frontmatter? Fehlt `project`, erscheint sie zwar im Board, aber nicht in „Offen je Projekt“. Dann
nimmt Phase 1 statt `groupBy: project` den Ordner (`file.folder`).

## Reihenfolge und Aufwand

| Phase | Nutzen | Aufwand |
|---|---|---|
| 1 Board/Übersicht nach Daten | hoch, sofort sichtbar | klein |
| 3 Zurückgestellte Abschnitte | hoch für alte Projekte | klein |
| 2 Inhalt auf Karten | mittel | klein |
| 7 Vollständigkeit | hoch vor dem Abschalten von Asana | mittel |
| 8 Neue Einträge | mittel, „+ New“ geht schon | klein |
| 5 Projekt-Seiten | mittel | mittel |
| 6 Dateinamen | mittel | klein |
| 4 Unterordner | zurückgestellt | mittel |

Empfohlen: 1, 3, 2, 7, 8, dann nach Bedarf 6, 5.

## Entscheidungen des Users (2026-11-30)

- „+ New“ legt die Karte in der Spalte „None“ an (Beobachtung 9).
- Kein Kartenbild.
- Abschnitte sind Arbeitsstände. Erledigt heißt in Asana abgehakt. Zurückgestellte Abschnitte wählt der User in der
  TOML aus, weil die Namen je Projekt verschieden sind (Phase 3).
- Unterordner je Abschnitt: zurückgestellt (Phase 4).
- Kein `summary` im Frontmatter (Phase 2).
- Erledigte und archivierte Tasks kommen im Umzug standardmäßig mit (Phase 7).

Offene Fragen gibt es derzeit keine. Es bleiben die manuellen Prüfungen in der App (Phasen 1 und 8).

## Nicht im Umfang

- Schreiben nach Asana.
- Dateien verschieben oder umbenennen, die schon im Vault liegen.
- Plugin-Einstellungen unter `.obsidian/`.
- Kartenbild.
