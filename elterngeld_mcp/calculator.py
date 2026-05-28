"""
Elterngeld calculator — direct port of elterngeld-blitz/src/lib/elterngeld.ts.

Implements BEEG (Bundeselterngeld- und Elternzeitgesetz) calculation logic:
Lohnersatzquote (67-100% tiered by income), Mindest- und Höchstbetrag,
Geschwisterbonus, Mehrlingszuschlag, Bezugsart (Basis vs Plus), and the
income-cap eligibility check (Paar 200k, Alleinerziehend 150k zvE Vorjahr).

Pure functional. No state. No I/O. Same numerics as elterngeld-blitz —
verifiable against the production calculator at https://elterngeld-blitz.de.

Reference: BEEG §§ 1, 2-2c, 3, 4, 4a, 6 (2024/2025 Fassung).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

BezugsArt = Literal["basis", "plus"]


@dataclass
class RechnerInput:
    durchschnitts_netto_monat: float  # average net income per month (Bemessungseinkommen)
    bezugs_art: BezugsArt = "basis"  # "basis" | "plus"
    monate: int = 12  # bezugsmonate
    geschwister_bonus: bool = False  # älteres Geschwisterkind unter 3 (oder zwei unter 6)
    mehrlinge: int = 1  # 1 = Einling, 2 = Zwillinge, …
    alleinerziehend: bool = False
    zve_vorjahr: float | None = None  # zu versteuerndes Einkommen Vorjahr (für Anspruchsgrenze)


@dataclass
class RechnerErgebnis:
    satz: float  # Lohnersatzquote (0.65-1.0)
    basis_pro_monat: float  # rohes Basis-Elterngeld nach Min/Max-Cap
    pro_monat_mit_bonus: float  # nach Geschwister- und Mehrlingszuschlag
    pro_monat_bezugsart: float  # final, je nach basis/plus
    gesamtbetrag: float  # pro_monat_bezugsart × monate
    ueber_einkommensgrenze: bool  # voraussichtlich kein Anspruch
    hinweise: list[str]


# ── Constants (BEEG 2024/2025) ─────────────────────────────────────

MIN_BASIS = 300  # § 2 Abs. 4 BEEG — Mindest-Elterngeld
MAX_BASIS = 1800  # § 2 Abs. 1 BEEG — Höchst-Elterngeld
MIN_PLUS = 150
MAX_PLUS = 900
MEHRLINGSZUSCHLAG_BASIS = 300  # § 2a Abs. 4 BEEG
MEHRLINGSZUSCHLAG_PLUS = 150
EINKOMMENSGRENZE_PAAR = 200_000  # § 1 Abs. 8 BEEG — zvE Vorjahr
EINKOMMENSGRENZE_ALLEIN = 150_000


# ── Core functions ─────────────────────────────────────────────────


def berechne_satz(netto: float) -> float:
    """
    Compute the Lohnersatzquote (replacement rate) based on net monthly income.

    Tiered per BEEG § 2:
      < 1000 EUR  → 67% + 0.1% per 2-EUR-step below 1000 (cap 100%)
      1000-1200   → 67%
      1200-1240   → linear taper from 67% down to 65%
      ≥ 1240      → 65%
    """
    if netto <= 0:
        return 0.0
    if netto < 1000:
        aufschlag = math.floor((1000 - netto) / 2) * 0.001
        return min(1.0, 0.67 + aufschlag)
    if netto <= 1200:
        return 0.67
    if netto < 1240:
        return 0.67 - ((netto - 1200) / 40) * 0.02
    return 0.65


def berechne(inp: RechnerInput) -> RechnerErgebnis:
    """Full BEEG calculation. Returns satz, monatliche und Gesamtbeträge, plus Hinweise."""
    hinweise: list[str] = []

    satz = berechne_satz(inp.durchschnitts_netto_monat)
    roh = inp.durchschnitts_netto_monat * satz
    basis_pro_monat = max(MIN_BASIS, min(MAX_BASIS, roh))

    # Geschwisterbonus — § 2a Abs. 1 BEEG
    mit_bonus = basis_pro_monat
    if inp.geschwister_bonus:
        mit_bonus += max(75.0, basis_pro_monat * 0.10)

    # Mehrlingszuschlag — § 2a Abs. 4 BEEG (pro weiterem Kind)
    mehrlings_zuschlag = (
        MEHRLINGSZUSCHLAG_PLUS if inp.bezugs_art == "plus" else MEHRLINGSZUSCHLAG_BASIS
    )
    if inp.mehrlinge > 1:
        mit_bonus += mehrlings_zuschlag * (inp.mehrlinge - 1)

    # Bezugsart — ElterngeldPlus halbiert den Monatsbetrag, verdoppelt aber die Bezugsdauer
    pro_monat_bezugsart = mit_bonus
    if inp.bezugs_art == "plus":
        pro_monat_bezugsart = max(MIN_PLUS, min(MAX_PLUS, mit_bonus / 2))

    # Einkommensgrenze — § 1 Abs. 8 BEEG
    grenze = EINKOMMENSGRENZE_ALLEIN if inp.alleinerziehend else EINKOMMENSGRENZE_PAAR
    ueber_grenze = inp.zve_vorjahr is not None and inp.zve_vorjahr > grenze
    if ueber_grenze:
        hinweise.append(
            f"Achtung: zvE Vorjahr über Anspruchsgrenze ({grenze:,} €). "
            f"Voraussichtlich kein Anspruch."
        )

    if basis_pro_monat <= MIN_BASIS:
        hinweise.append(f"Mindest-Elterngeld {MIN_BASIS} €/Monat greift.")
    if basis_pro_monat >= MAX_BASIS:
        hinweise.append(f"Höchst-Elterngeld {MAX_BASIS} €/Monat erreicht.")
    if inp.bezugs_art == "basis" and inp.monate > 14:
        hinweise.append("Basis-Elterngeld maximal 14 Monate (inkl. Partnermonate).")
    if inp.bezugs_art == "plus" and inp.monate > 28:
        hinweise.append("ElterngeldPlus maximal 28 Monate.")

    return RechnerErgebnis(
        satz=round(satz, 4),
        basis_pro_monat=round(basis_pro_monat, 2),
        pro_monat_mit_bonus=round(mit_bonus, 2),
        pro_monat_bezugsart=round(pro_monat_bezugsart, 2),
        gesamtbetrag=round(pro_monat_bezugsart * inp.monate, 2),
        ueber_einkommensgrenze=ueber_grenze,
        hinweise=hinweise,
    )
