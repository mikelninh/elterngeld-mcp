"""
elterngeld-mcp tests — hermetic, no network. Pins both the calculator math
(verifiable against elterngeld-blitz production calculator) and the MCP
wrapper contract.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from elterngeld_mcp.calculator import RechnerInput, berechne, berechne_satz  # noqa: E402
from elterngeld_mcp.server import (  # noqa: E402
    check_eligibility,
    compare_basis_vs_plus,
    compute_elterngeld,
    compute_satz,
    find_elterngeldstelle,
)


# ── berechne_satz — the tiered replacement rate ──────────────────────


@pytest.mark.parametrize(
    "netto,expected_satz",
    [
        (0, 0.0),  # no income
        (
            500,
            0.92,
        ),  # low income, big aufschlag: 67% + (1000-500)/2 * 0.001 * 100 = 67% + 25% = 92%
        (1000, 0.67),  # exactly at standard tier
        (1200, 0.67),  # top of standard tier
        (1220, 0.66),  # mid taper: 67% - (20/40)*2% = 66%
        (1240, 0.65),  # bottom of taper
        (5000, 0.65),  # high income
        (-100, 0.0),  # negative defensively
    ],
)
def test_berechne_satz_tiers(netto, expected_satz):
    actual = berechne_satz(netto)
    assert abs(actual - expected_satz) < 0.001, f"netto={netto}: got {actual}, want {expected_satz}"


# ── berechne — full calculation ──────────────────────────────────────


def test_typical_berlin_household():
    """Berlin Eltern, 2500€ Netto, Einling, Basis 12 Monate."""
    r = berechne(RechnerInput(durchschnitts_netto_monat=2500, monate=12))
    # 2500 × 0.65 = 1625, within cap → 1625 monthly
    assert abs(r.pro_monat_bezugsart - 1625) < 1
    assert r.gesamtbetrag == round(r.pro_monat_bezugsart * 12, 2)
    assert r.satz == 0.65
    assert not r.ueber_einkommensgrenze


def test_max_basis_cap_applies():
    """Sehr hohes Einkommen → Höchst-Elterngeld 1800 € greift."""
    r = berechne(RechnerInput(durchschnitts_netto_monat=10_000, monate=12))
    assert r.basis_pro_monat == 1800
    assert any("Höchst-Elterngeld" in h for h in r.hinweise)


def test_min_basis_cap_applies():
    """Kein Einkommen → Mindest-Elterngeld 300 € greift."""
    r = berechne(RechnerInput(durchschnitts_netto_monat=0, monate=12))
    assert r.basis_pro_monat == 300
    assert any("Mindest-Elterngeld" in h for h in r.hinweise)


def test_geschwisterbonus_adds_at_least_75():
    """Mit Geschwisterbonus mindestens +75 € pro Monat."""
    without = berechne(
        RechnerInput(durchschnitts_netto_monat=400, monate=12, geschwister_bonus=False)
    )
    withb = berechne(RechnerInput(durchschnitts_netto_monat=400, monate=12, geschwister_bonus=True))
    assert withb.pro_monat_mit_bonus - without.pro_monat_mit_bonus >= 75


def test_zwillinge_add_mehrlingszuschlag():
    einling = berechne(RechnerInput(durchschnitts_netto_monat=2000, monate=12, mehrlinge=1))
    zwillinge = berechne(RechnerInput(durchschnitts_netto_monat=2000, monate=12, mehrlinge=2))
    # +300 € per additional child (basis)
    assert zwillinge.pro_monat_mit_bonus - einling.pro_monat_mit_bonus == 300


def test_plus_halves_monthly_amount():
    basis = berechne(RechnerInput(durchschnitts_netto_monat=2000, monate=14, bezugs_art="basis"))
    plus = berechne(RechnerInput(durchschnitts_netto_monat=2000, monate=14, bezugs_art="plus"))
    # Plus is half the monthly Basis (approximately, within min/max caps)
    assert plus.pro_monat_bezugsart == round(basis.pro_monat_mit_bonus / 2, 2)


def test_einkommensgrenze_paar_200k():
    r = berechne(RechnerInput(durchschnitts_netto_monat=3000, monate=12, zve_vorjahr=250_000))
    assert r.ueber_einkommensgrenze is True
    assert any("Anspruchsgrenze" in h for h in r.hinweise)


def test_einkommensgrenze_allein_150k():
    r = berechne(
        RechnerInput(
            durchschnitts_netto_monat=3000,
            monate=12,
            zve_vorjahr=160_000,
            alleinerziehend=True,
        )
    )
    assert r.ueber_einkommensgrenze is True


def test_einkommensgrenze_unter_grenze_ok():
    r = berechne(RechnerInput(durchschnitts_netto_monat=3000, monate=12, zve_vorjahr=150_000))
    assert r.ueber_einkommensgrenze is False


def test_too_many_basis_monate_warned():
    r = berechne(RechnerInput(durchschnitts_netto_monat=2000, monate=20, bezugs_art="basis"))
    assert any("maximal 14 Monate" in h for h in r.hinweise)


# ── MCP wrapper — input validation ───────────────────────────────────


def test_invalid_bezugs_art_returns_error_envelope():
    result = compute_elterngeld(2000, bezugs_art="random")
    assert result.get("error") == "invalid_bezugs_art"


def test_invalid_mehrlinge_returns_error():
    result = compute_elterngeld(2000, mehrlinge=0)
    assert result.get("error") == "invalid_mehrlinge"


def test_invalid_monate_returns_error():
    result = compute_elterngeld(2000, monate=0)
    assert result.get("error") == "invalid_monate"


def test_compute_elterngeld_returns_full_shape():
    r = compute_elterngeld(2500, "basis", 12)
    assert "satz" in r
    assert "gesamtbetrag" in r
    assert "hinweise" in r
    assert "inputs" in r
    json.dumps(r)


# ── compute_satz ─────────────────────────────────────────────────────


def test_compute_satz_returns_tier_label():
    r = compute_satz(1100)
    assert r["satz"] == 0.67
    assert "Standardsatz" in r["tier"]


def test_compute_satz_low_income_returns_higher_rate():
    r = compute_satz(800)
    assert r["satz"] > 0.67


# ── check_eligibility ────────────────────────────────────────────────


def test_eligibility_under_cap_paar():
    r = check_eligibility(150_000)
    assert r["eligible"] is True
    assert r["cap_eur"] == 200_000


def test_eligibility_over_cap_paar():
    r = check_eligibility(220_000)
    assert r["eligible"] is False
    assert r["delta_eur"] < 0


def test_eligibility_alleinerziehend_lower_cap():
    paar = check_eligibility(170_000)
    allein = check_eligibility(170_000, alleinerziehend=True)
    assert paar["eligible"] is True  # under 200k
    assert allein["eligible"] is False  # over 150k


# ── find_elterngeldstelle ────────────────────────────────────────────


@pytest.mark.parametrize("code", ["BE", "BY", "NW", "HH", "TH"])
def test_find_elterngeldstelle_all_major_bundeslaender(code):
    r = find_elterngeldstelle(code)
    assert "error" not in r
    assert r["code"] == code
    assert "organisation" in r
    assert "anlagen" in r
    assert len(r["anlagen"]) > 0


def test_find_elterngeldstelle_lowercase_normalised():
    upper = find_elterngeldstelle("BE")
    lower = find_elterngeldstelle("be")
    assert upper["organisation"] == lower["organisation"]


def test_find_elterngeldstelle_unknown_code_returns_error():
    r = find_elterngeldstelle("ZZ")
    assert r.get("error") == "unknown_bundesland"
    assert "BE" in r["available"]


def test_find_elterngeldstelle_returns_16_total():
    """Germany has exactly 16 Bundesländer — surface via the error envelope's `available` list."""
    err = find_elterngeldstelle("INVALID_CODE")
    assert err.get("error") == "unknown_bundesland"
    assert len(err["available"]) == 16


# ── compare_basis_vs_plus ────────────────────────────────────────────


def test_compare_basis_plus_returns_both_sides():
    r = compare_basis_vs_plus(2500)
    assert "basis" in r
    assert "plus" in r
    assert "delta_eur" in r
    assert "recommendation" in r
    # Basis = 14 months, Plus = 28 months
    assert r["basis"]["inputs"]["monate"] == 14
    assert r["plus"]["inputs"]["monate"] == 28


def test_compare_recommendation_reflects_delta():
    r = compare_basis_vs_plus(2500)
    rec = r["recommendation"].lower()
    # The recommendation must mention either "plus" or "basis" or "identisch"
    assert any(kw in rec for kw in ["plus", "basis", "identisch"])


def test_all_tool_returns_are_json_serialisable():
    json.dumps(compute_elterngeld(2500))
    json.dumps(compute_satz(2000))
    json.dumps(check_eligibility(150_000))
    json.dumps(find_elterngeldstelle("BE"))
    json.dumps(compare_basis_vs_plus(2500))
