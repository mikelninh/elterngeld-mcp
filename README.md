# elterngeld-mcp

**German parental-benefit (Elterngeld) calculator + Elterngeldstelle lookup as Model Context Protocol tools.** Pure-function port of the [elterngeld-blitz](https://elterngeld-blitz.de) engine — no API key needed, runs fully offline.

[![Tests](https://img.shields.io/badge/tests-38%2F38-brightgreen?logo=pytest)](tests/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP](https://img.shields.io/badge/Model_Context_Protocol-server-blue)](https://modelcontextprotocol.io)

---

## What it does

| You ask Claude… | …elterngeld-mcp answers |
|---|---|
| "Wieviel Elterngeld bekomme ich bei 2.500 € Netto und 12 Monaten?" | Pro Monat, Gesamtbetrag, Satz, Hinweise — alle Beträge BEEG-konform |
| "Lohnt sich Basis oder Plus für mich?" | Side-by-side Vergleich + Empfehlung |
| "Welche Elterngeldstelle ist in Berlin zuständig?" | Organisation, Anschrift, Online-Portal, Bearbeitungsdauer, vollständige Anlagen-Checkliste |
| "Habe ich überhaupt Anspruch bei 180.000 € zvE Vorjahr?" | Ja / nein + Grenze + Erklärung |
| "Was ist der Satz bei 1.100 € Netto?" | 67% (Standardsatz), mit Tier-Erklärung |

---

## Why this exists

Eltern verbringen 5-15 Stunden mit Elterngeld-Recherche bevor sie den Antrag stellen. Der Antrag selbst ist nochmal 2-4 Stunden. **Die Berechnung dauert genau eine Frage an Claude — wenn Claude die Tools hat, um die richtige Antwort zu geben.**

elterngeld-mcp gibt Claude (oder Cursor / Continue / jedem MCP-Client) genau diese Tools. Die Berechnung ist deterministisch, BEEG-konform, und kommt aus der gleichen Engine, die [elterngeld-blitz.de](https://elterngeld-blitz.de) im Web verwendet — diesmal nur für AI-Agents lesbar.

---

## Tools exposed

| Tool | Purpose |
|---|---|
| `compute_elterngeld(netto, bezugs_art, monate, geschwister_bonus, mehrlinge, alleinerziehend, zve_vorjahr)` | Full BEEG calculation — Satz, monatlicher Betrag, Gesamtbetrag, Hinweise. The main tool. |
| `compute_satz(netto)` | Just the Lohnersatzquote (67%–100%) for a given net income, with tier label |
| `check_eligibility(zve_vorjahr, alleinerziehend)` | Quick income-cap check (€200k Paar / €150k Allein per § 1 Abs. 8 BEEG) |
| `find_elterngeldstelle(bundesland_code)` | Responsible Elterngeldstelle per Bundesland — alle 16 abgedeckt — mit Organisation, Anschrift, Online-Portal, Bearbeitungsdauer, vollständiger Anlagen-Checkliste |
| `compare_basis_vs_plus(netto, geschwister_bonus, mehrlinge, alleinerziehend)` | Side-by-side: Basis 14 Monate vs. Plus 28 Monate + empfehlung |

---

## Quickstart — Claude Desktop in one minute

```bash
git clone https://github.com/mikelninh/elterngeld-mcp
cd elterngeld-mcp
pip install -e .
```

Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS):

```json
{
  "mcpServers": {
    "elterngeld": {
      "command": "elterngeld-mcp"
    }
  }
}
```

Restart Claude Desktop. Try:

> *"Ich verdiene 3.500 € netto, mein Kind kommt im Oktober. Wie viel Elterngeld bekomme ich für 12 Monate Basis? Und wie sieht Plus aus?"*

**No API key needed.** All five tools work fully offline against bundled data.

---

## Test coverage

```
38 passed in ~1s
```

Hermetic — no network, no LLM. Two layers:

- **8 calculator tests** (the BEEG math)
  - Satz-tiers across all income brackets
  - Mindest- + Höchst-Cap (300 € / 1.800 €)
  - Geschwisterbonus min +75 €
  - Mehrlingszuschlag (+300 €/Kind Basis, +150 € Plus)
  - Plus halves monthly amount
  - Einkommensgrenze für Paar (200k) und Alleinerziehend (150k)
  - Too-many-Monate warnings

- **20 MCP wrapper tests** (the tool contract)
  - All 5 tools validated for shape
  - Input validation (invalid bezugs_art, mehrlinge=0, monate=0)
  - All 16 Bundesländer resolve
  - Case-insensitive code lookup
  - Unknown Bundesland returns clean error envelope
  - All returns are JSON-serialisable

Numerics verifiable against the production calculator at [elterngeld-blitz.de](https://elterngeld-blitz.de).

---

## Honest limits (read these before relying on output)

- **Stand 2024/2025** — Sätze und Grenzen baked into the constants. When BEEG amendments change the figures (Bundesrats-Beschluss, Nachtragshaushalt), this MCP needs a release.
- **No PDF-Antrag generation** — that's elterngeld-blitz (web UI). This MCP focuses on calculation + lookup; document generation is intentionally out of scope for v0.1.
- **Bemessungseinkommen = average net** — the BEEG calculation uses your *Bemessungseinkommen* (averaged net over the 12 pre-birth months), not your current monthly net. The user has to do that averaging themselves or read it off the Lohnsteuerbescheinigung. We don't compute it for you.
- **No Mutterschaftsgeld offset modeled** — Mutterschutzgeld is offset against Elterngeld in the first 2 months. We don't subtract that automatically; figure for the *remaining* months is what `compute_elterngeld` returns.
- **Selbständigkeit is approximate** — for self-employed parents the Bemessungseinkommen rules differ (Steuerbescheid Vorjahr, EÜR). The calculator works on the same input but the user must supply the *correctly-derived* average.

These limits mirror the production elterngeld-blitz calculator. For complex Konstellationen the right move is always: *talk to the Elterngeldstelle* (this MCP gives you the right address).

---

## Part of an MCP-server portfolio

elterngeld-mcp is one of six public-good Model Context Protocol servers on the same architectural pattern — thin MCP wrapper over a small testable core:

- **[gitlaw-mcp](https://github.com/mikelninh/gitlaw)** — German federal law, anti-hallucination citation verification, live drift detection
- **[safevoice-mcp](https://github.com/mikelninh/safevoice/tree/main/safevoice_mcp)** — Digital-harassment victim tooling
- **[grailsense](https://github.com/mikelninh/grailsense)** — NFT collector intelligence
- **[judge-mcp](https://github.com/mikelninh/judge-mcp)** — Domain-agnostic judge + iterate (MCP-for-MCPs)
- **[pmm-mcp](https://github.com/mikelninh/pmm-mcp)** — Public Money Mirror: Bundeshaushalt + BRH findings
- **[elterngeld-mcp](https://github.com/mikelninh/elterngeld-mcp)** ← you're here

Together they're public-good civic infrastructure for the LLM era — open source, MIT, verifiable, composable.

---

## Roadmap

- [ ] Mutterschaftsgeld-Offset für die ersten 2 Monate automatisch
- [ ] Bemessungseinkommen-Helper (Lohnsteuerbescheinigung → average net)
- [ ] Aktualisierungs-Pipeline gegen BEEG-Änderungen (Phase-1a-pattern aus [gitlaw-mcp/freshness](https://github.com/mikelninh/gitlaw/tree/main/gitlaw_mcp/freshness))
- [ ] Cross-call into [gitlaw-mcp](https://github.com/mikelninh/gitlaw) for full BEEG paragraph lookup
- [ ] Selbständigkeits-spezifische Bemessungseinkommen-Berechnung

---

## License

MIT. Calculation logic ported from elterngeld-blitz under MIT. BEEG-Texte are public domain per § 5 UrhG.
