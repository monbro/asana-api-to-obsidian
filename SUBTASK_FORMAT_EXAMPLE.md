# Aufbau einer Task-Datei

Beispiel mit erfundenen Daten.

````markdown
---
asana_gid: '1200000000000100'
asana_url: https://app.asana.com/0/0/1200000000000100
type: task
status: open
project: Clients
section: Aktiv
assignee: Coach
due: 2026-12-15
created: '2026-01-01T10:00:00Z'
modified: '2026-01-02T10:00:00Z'
tags:
- asana
---
# Onboarding Jane Doe

⏳ Offen • 📅 15.12.2026 • 👤 Coach • 📍 Aktiv • [In Asana öffnen](https://app.asana.com/0/0/1200000000000100)

## Beschreibung

Erstes Kennenlernen vorbereiten.

- Unterlagen
- **Raum**

## Unteraufgaben

- [x] Vertrag senden · [↗](https://app.asana.com/0/0/101)
    Erledigt am 01.01.2026
    An Jane per Mail.

    > [!quote] Coach · 01.01.2026
    > Unterschrieben zurück.
    - [ ] Vorlage ausfüllen · [↗](https://app.asana.com/0/0/102)

## Kommentare

> [!quote] Coach · 01.01.2026
> Termin ist bestätigt.

> [!info]- Details
> - **Projekt**: Clients
> - **Abschnitt**: Aktiv
> - **Zuständig**: Coach
> - **Erstellt**: 01.01.2026 von Coach
> - **Geändert**: 02.01.2026
> - **Asana ID**: `1200000000000100`
> - **Rohdaten**: `_Data/1200000000000100.json`

<!-- enhancer:start -->
<!-- enhancer:end -->

## Eigene Notizen
<!-- user:start -->
<!-- user:end -->
````

- Properties ohne Wert fehlen im Frontmatter. Weitere Abschnitte erscheinen nur bei Inhalt: „Felder“ (eigene Felder)
  und „Anhänge“.
- Beschreibung und Kommentare werden aus Asanas formatiertem Text in Markdown umgewandelt.
- Unteraufgaben sind eine Checkliste, ihre Inhalte und weiteren Ebenen stehen eingerückt darunter. Ein Häkchen in
  Obsidian ändert nichts in Asana und gilt als lokale Bearbeitung.
- Wie tief eingebettet wird, steuert `--subtask-depth` (Standard 2). Gibt es darunter weitere Unteraufgaben,
  folgt der Abschnitt „Weitere Unteraufgaben in Asana“ mit Links.
- Mit `--include-history` folgt nach den Kommentaren ein eingeklappter Block „Verlauf“.
- Die vollständigen Asana-Daten (auch das, was hier nicht angezeigt wird) stehen in `_Data/<GID>.json`.

## Im Umzugs-Modus (`--mode migrate`)

````markdown
---
asana_gid: '1200000000000100'
asana_url: https://app.asana.com/0/0/1200000000000100
type: task
status: open
project: Clients
section: Aktiv
due: 2026-12-15
created: '2026-01-01T10:00:00Z'
modified: '2026-01-02T10:00:00Z'
tags:
- Onboarding
cover: '[[Clients/attachments/skizze.png]]'
aufwand_stunden: 3
blocked_by:
- '[[Clients/Vertrag|Vertrag]]'
---
# Onboarding Jane Doe

## Beschreibung

Erstes Kennenlernen vorbereiten, siehe [[Clients/Checkliste|Checkliste]].

## Anhänge

![[Clients/attachments/skizze.png]]
[[Clients/attachments/vertrag.pdf|vertrag.pdf]]

## Unteraufgaben

- [x] Vertrag senden ✅ 2026-01-01
    An Jane per Mail.

    > [!quote] 01.01.2026
    > Unterschrieben zurück.
    - [ ] Vorlage ausfüllen 🛫 2026-12-01 📅 2026-12-10

## Kommentare

> [!quote] 01.01.2026
> Termin ist bestätigt.
````

Die Datei hat keine geschützten Bereiche: Sie gehört dir, und das Tool überschreibt sie nach einer Änderung nicht mehr.
