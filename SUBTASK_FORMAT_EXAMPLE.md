# Aufbau einer Task-Datei

Beispiel mit erfundenen Daten. Das Frontmatter ist gekürzt, ebenso der Block „Raw Asana Data“.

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
tags:
- asana
related: []
---
# Onboarding Jane Doe

⏳ **Pending** • 📅 2026-12-15 • 👤 Coach • 📍 Aktiv

---

## Notes

Erstes Kennenlernen vorbereiten.

## Metadata

### Dates / People / Organization / Technical Information
…

<details>
<summary>Raw Asana Data (JSON)</summary>
…
</details>

## 📋 Subtasks

### ✅ Vertrag senden

📌 **Sub-subtasks**: 1

| Field | Value |
|-------|-------|
| Asana ID | `101` |
| Link | [Open in Asana](https://app.asana.com/0/0/101) |

#### Sub-subtasks

#### ⏳ Vorlage ausfüllen

| Field | Value |
|-------|-------|
| Asana ID | `102` |

### Comments

**2026-01-01 - Coach**

Vertrag ist unterschrieben zurück.

## Timeline / Comments

### 2026-01-01 - Coach

Termin ist bestätigt.

<!-- enhancer:start -->
<!-- enhancer:end -->

## Eigene Notizen
<!-- user:start -->
<!-- user:end -->
````

- Subtasks sind als lesbares Markdown eingebettet, Ebene für Ebene mit einer Überschriftenstufe mehr.
- Wie tief eingebettet wird, steuert `--subtask-depth` (Standard 2). Gibt es darunter weitere Unteraufgaben,
  folgt der Abschnitt „Weitere Unteraufgaben in Asana“ mit Links.
- Kommentare einer Unteraufgabe stehen unter „Comments“ direkt bei ihr.
- Mit `--include-history` folgt nach den Kommentaren ein eingeklappter Block „Verlauf“.
