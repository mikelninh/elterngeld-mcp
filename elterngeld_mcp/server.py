"""
elterngeld-mcp — German parental-benefit (Elterngeld) tools as MCP.

Wraps the calculation engine from elterngeld-blitz (pure-function port) plus
the 16-Bundesland Elterngeldstelle lookup. Self-contained, no API key needed,
no network calls — works fully offline.

What this MCP answers for a citizen via Claude / Cursor:
  - "Wieviel Elterngeld bekomme ich bei Netto X / Y Monaten / Mehrlinge / etc.?"
  - "Lohnt sich für mich Basis oder Plus?"
  - "Welche Elterngeldstelle ist für mich zuständig?"
  - "Was muss ich beantragen?"
  - "Bin ich überhaupt anspruchsberechtigt (zvE Vorjahr)?"

What this MCP doesn't do (intentional v0.1 scope):
  - File the actual Antrag — that's elterngeld-blitz (web UI)
  - Generate the PDF — same
  - Auth, user accounts, Antragsverfolgung
"""

from __future__ import annotations

import json as _json
import logging
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from elterngeld_mcp.calculator import RechnerInput, berechne, berechne_satz


HERE = Path(__file__).resolve().parent
BUNDESLAENDER_FILE = HERE / "data" / "bundeslaender.json"


log = logging.getLogger("elterngeld_mcp")


def _log_json(level: int, **fields: Any) -> None:
    fields.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
    log.log(level, _json.dumps(fields, ensure_ascii=False))


def _traced(tool_name: str):
    def decorator(fn):
        def wrapper(*args, **kwargs):
            request_id = uuid.uuid4().hex[:12]
            t0 = time.perf_counter()
            try:
                result = fn(*args, **kwargs)
                _log_json(
                    logging.INFO,
                    msg=f"tool.{tool_name}",
                    request_id=request_id,
                    tool=tool_name,
                    latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                    status="ok",
                )
                return result
            except Exception as e:  # pragma: no cover — defensive
                _log_json(
                    logging.ERROR,
                    msg=f"tool.{tool_name}",
                    request_id=request_id,
                    tool=tool_name,
                    latency_ms=round((time.perf_counter() - t0) * 1000, 2),
                    status="error",
                    error=f"{type(e).__name__}: {e}",
                )
                return {"error": "internal_error", "message": str(e)}

        wrapper.__name__ = fn.__name__
        wrapper.__doc__ = fn.__doc__
        return wrapper

    return decorator


mcp = FastMCP(
    "elterngeld",
    host=os.getenv("FASTMCP_HOST", "0.0.0.0"),
    port=int(os.getenv("FASTMCP_PORT", os.getenv("PORT", "8005"))),
)


try:
    from starlette.responses import JSONResponse

    @mcp.custom_route("/health", methods=["GET"])
    async def _health(_request):  # noqa: ANN001
        return JSONResponse({"status": "ok", "service": "elterngeld-mcp"})
except Exception:  # pragma: no cover
    pass


_bundeslaender_cache: dict[str, Any] | None = None


def _load_bundeslaender() -> dict[str, Any]:
    global _bundeslaender_cache
    if _bundeslaender_cache is None:
        _bundeslaender_cache = _json.loads(BUNDESLAENDER_FILE.read_text(encoding="utf-8"))
    return _bundeslaender_cache


# ─── Tool 1: compute_elterngeld ──────────────────────────────────────


@mcp.tool()
@_traced("compute_elterngeld")
def compute_elterngeld(
    durchschnitts_netto_monat: float,
    bezugs_art: str = "basis",
    monate: int = 12,
    geschwister_bonus: bool = False,
    mehrlinge: int = 1,
    alleinerziehend: bool = False,
    zve_vorjahr: float | None = None,
) -> dict[str, Any]:
    """
    Compute the full Elterngeld payment for a household, per BEEG (Bundeselterngeld-
    und Elternzeitgesetz). All amounts in EUR.

    Args:
      durchschnitts_netto_monat: Average net monthly income (Bemessungseinkommen) of
                                 the parent claiming Elterngeld, 12 months pre-birth.
      bezugs_art: "basis" (full amount, max 14 months) or "plus" (half amount,
                  double duration — max 28 months).
      monate: How many months of Elterngeld to receive (basis: ≤14 incl. Partnermonate,
              plus: ≤28).
      geschwister_bonus: True if an older sibling under 3 (or 2 under 6) lives in the
                         household — adds +10% (min €75) per month.
      mehrlinge: 1 = Einling, 2 = Zwillinge, 3 = Drillinge, etc.
                 Each additional child adds €300 (basis) or €150 (plus) per month.
      alleinerziehend: True for single parents (income cap lowered to €150k).
      zve_vorjahr: zu versteuerndes Einkommen Vorjahr — used to check the income cap
                   (€200k for couples, €150k single). Optional; omit to skip the check.

    Returns:
      {
        "satz":                  <0.65 - 1.0 — Lohnersatzquote>,
        "basis_pro_monat":       <EUR after min/max cap, before bonuses>,
        "pro_monat_mit_bonus":   <EUR after sibling + multiple bonus>,
        "pro_monat_bezugsart":   <EUR final — halved for "plus">,
        "gesamtbetrag":          <pro_monat_bezugsart × monate>,
        "ueber_einkommensgrenze": <bool — voraussichtlich kein Anspruch>,
        "hinweise":              [<plain-German strings, e.g. cap reached, eligibility>],
        "inputs":                <echo of the inputs>
      }

    Reference: BEEG §§ 1, 2, 2a, 4, 6.
    """
    if bezugs_art not in ("basis", "plus"):
        return {"error": "invalid_bezugs_art", "must_be_one_of": ["basis", "plus"]}
    if mehrlinge < 1:
        return {"error": "invalid_mehrlinge", "must_be": ">=1"}
    if monate < 1:
        return {"error": "invalid_monate", "must_be": ">=1"}

    result = berechne(
        RechnerInput(
            durchschnitts_netto_monat=durchschnitts_netto_monat,
            bezugs_art=bezugs_art,
            monate=monate,
            geschwister_bonus=geschwister_bonus,
            mehrlinge=mehrlinge,
            alleinerziehend=alleinerziehend,
            zve_vorjahr=zve_vorjahr,
        )
    )

    return {
        "satz": result.satz,
        "basis_pro_monat": result.basis_pro_monat,
        "pro_monat_mit_bonus": result.pro_monat_mit_bonus,
        "pro_monat_bezugsart": result.pro_monat_bezugsart,
        "gesamtbetrag": result.gesamtbetrag,
        "ueber_einkommensgrenze": result.ueber_einkommensgrenze,
        "hinweise": result.hinweise,
        "inputs": {
            "durchschnitts_netto_monat": durchschnitts_netto_monat,
            "bezugs_art": bezugs_art,
            "monate": monate,
            "geschwister_bonus": geschwister_bonus,
            "mehrlinge": mehrlinge,
            "alleinerziehend": alleinerziehend,
            "zve_vorjahr": zve_vorjahr,
        },
    }


# ─── Tool 2: compute_satz ────────────────────────────────────────────


@mcp.tool()
@_traced("compute_satz")
def compute_satz(durchschnitts_netto_monat: float) -> dict[str, Any]:
    """
    Just the Lohnersatzquote (replacement rate, 0.65-1.0) for a given net income.
    No bonuses, no caps applied. Useful for citizens asking "wie viel Prozent
    bekomme ich?" without the full calculation.

    Tiers per BEEG § 2:
      < 1000 EUR  → 67% + 0.1% per 2-EUR-step below 1000 (cap 100%)
      1000-1200   → 67%
      1200-1240   → linear taper from 67% to 65%
      ≥ 1240      → 65%

    Returns:
      {"satz": 0.67, "satz_pct": "67.0%", "tier": "1000-1200 EUR (Standardsatz)"}
    """
    satz = berechne_satz(durchschnitts_netto_monat)
    if durchschnitts_netto_monat <= 0:
        tier = "<= 0 (kein Einkommen, kein Satz)"
    elif durchschnitts_netto_monat < 1000:
        tier = "< 1000 EUR (Niedrigverdiener — Aufschlag bis 100%)"
    elif durchschnitts_netto_monat <= 1200:
        tier = "1000-1200 EUR (Standardsatz 67%)"
    elif durchschnitts_netto_monat < 1240:
        tier = "1200-1240 EUR (Übergangszone — taper 67% → 65%)"
    else:
        tier = ">= 1240 EUR (Höhersatz 65%)"

    return {
        "satz": round(satz, 4),
        "satz_pct": f"{satz * 100:.1f}%",
        "tier": tier,
    }


# ─── Tool 3: check_eligibility ───────────────────────────────────────


@mcp.tool()
@_traced("check_eligibility")
def check_eligibility(
    zve_vorjahr: float,
    alleinerziehend: bool = False,
) -> dict[str, Any]:
    """
    Quick eligibility check against the BEEG income cap (§ 1 Abs. 8).
    Above the cap → no Elterngeld claim, period.

    Args:
      zve_vorjahr:      zu versteuerndes Einkommen Vorjahr (Steuerbescheid).
      alleinerziehend:  True for single parents (cap €150k instead of €200k).

    Returns:
      {
        "eligible":      true | false,
        "cap_eur":       150000 | 200000,
        "actual_eur":    <zve_vorjahr>,
        "delta_eur":     <cap - actual, negative if over>,
        "explanation":   "<plain-German>"
      }
    """
    from elterngeld_mcp.calculator import EINKOMMENSGRENZE_ALLEIN, EINKOMMENSGRENZE_PAAR

    cap = EINKOMMENSGRENZE_ALLEIN if alleinerziehend else EINKOMMENSGRENZE_PAAR
    eligible = zve_vorjahr <= cap
    delta = cap - zve_vorjahr

    if eligible:
        explanation = (
            f"Anspruchsberechtigt: zvE Vorjahr ({zve_vorjahr:,.0f} €) liegt unter "
            f"der Grenze von {cap:,.0f} € "
            f"({'allein' if alleinerziehend else 'Paar'})."
        )
    else:
        explanation = (
            f"Voraussichtlich KEIN Anspruch: zvE Vorjahr ({zve_vorjahr:,.0f} €) "
            f"liegt über der Grenze von {cap:,.0f} € "
            f"({'allein' if alleinerziehend else 'Paar'})."
        )

    return {
        "eligible": eligible,
        "cap_eur": cap,
        "actual_eur": zve_vorjahr,
        "delta_eur": delta,
        "explanation": explanation,
    }


# ─── Tool 4: find_elterngeldstelle ───────────────────────────────────


@mcp.tool()
@_traced("find_elterngeldstelle")
def find_elterngeldstelle(bundesland_code: str) -> dict[str, Any]:
    """
    Find the responsible Elterngeldstelle for a given Bundesland.

    Args:
      bundesland_code: ISO-3166-2 region code — "BW", "BY", "BE", "BB", "HB", "HH",
                       "HE", "MV", "NI", "NW", "RP", "SL", "SN", "ST", "SH", "TH".

    Returns:
      {
        "code":            "BE",
        "name":            "Berlin",
        "organisation":    "Bezirksamt des Wohnortes — Elterngeldstelle",
        "zustaendigkeit":  "Eines von 12 Berliner Bezirksämtern",
        "anschrift":       ["...", ...],
        "online_portal":   {"name": ..., "url": ...} | null,
        "bearbeitungsdauer": "ca. 6–10 Wochen",
        "anlagen":         ["...", ...]
      }

      Or {"error": "unknown_bundesland", "available": [...]}.
    """
    data = _load_bundeslaender()
    code = bundesland_code.strip().upper()
    entry = data["bundeslaender"].get(code)
    if not entry:
        return {
            "error": "unknown_bundesland",
            "searched": code,
            "available": sorted(data["bundeslaender"].keys()),
        }
    return {
        "code": code,
        **entry,
        "anlagen": data["common_anlagen"],
    }


# ─── Tool 5: compare_basis_vs_plus ───────────────────────────────────


@mcp.tool()
@_traced("compare_basis_vs_plus")
def compare_basis_vs_plus(
    durchschnitts_netto_monat: float,
    geschwister_bonus: bool = False,
    mehrlinge: int = 1,
    alleinerziehend: bool = False,
) -> dict[str, Any]:
    """
    Side-by-side: Basis-Elterngeld (max 14 Monate) vs. ElterngeldPlus (max 28 Monate)
    for the same household. Surfaces the trade-off: higher monthly Basis vs.
    longer-duration lower monthly Plus.

    Args:
      durchschnitts_netto_monat: average net monthly income.
      geschwister_bonus: older sibling bonus flag.
      mehrlinge: 1 = single, 2 = twins, etc.
      alleinerziehend: single parent flag.

    Returns:
      {
        "basis":      <full compute_elterngeld result for basis, 14 months>,
        "plus":       <full compute_elterngeld result for plus, 28 months>,
        "delta_eur":  <plus.gesamtbetrag - basis.gesamtbetrag>,
        "recommendation": "<plain-German tip>"
      }
    """
    basis = compute_elterngeld(
        durchschnitts_netto_monat=durchschnitts_netto_monat,
        bezugs_art="basis",
        monate=14,
        geschwister_bonus=geschwister_bonus,
        mehrlinge=mehrlinge,
        alleinerziehend=alleinerziehend,
    )
    plus = compute_elterngeld(
        durchschnitts_netto_monat=durchschnitts_netto_monat,
        bezugs_art="plus",
        monate=28,
        geschwister_bonus=geschwister_bonus,
        mehrlinge=mehrlinge,
        alleinerziehend=alleinerziehend,
    )
    delta = plus["gesamtbetrag"] - basis["gesamtbetrag"]
    if abs(delta) < 100:
        rec = (
            "Gesamtbetrag fast identisch. Wähle nach Lebensplan: Basis = höherer "
            "Monatsbetrag, kürzere Auszeit (14 M). Plus = halber Monatsbetrag, "
            "doppelte Auszeit (28 M)."
        )
    elif delta > 0:
        rec = (
            f"ElterngeldPlus bringt insgesamt {delta:.0f} € mehr (über doppelte "
            f"Bezugsdauer). Wenn du / dein Partner Teilzeit arbeitet, ist Plus oft "
            f"die bessere Wahl."
        )
    else:
        rec = (
            f"Basis-Elterngeld bringt insgesamt {abs(delta):.0f} € mehr. Wenn du "
            f"während der Bezugszeit gar nicht arbeitest, ist Basis meist optimal."
        )

    return {
        "basis": basis,
        "plus": plus,
        "delta_eur": round(delta, 2),
        "recommendation": rec,
    }


# ─── Entry point ─────────────────────────────────────────────────────


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(message)s",
        stream=sys.stderr,
    )
    transport = os.getenv("MCP_TRANSPORT", "stdio").lower()
    if transport in ("sse", "streamable-http"):
        mcp.run(transport=transport)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
