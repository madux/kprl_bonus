"""Annual Management Incentive (AIP) - pure Python, Decimal, no Odoo imports.

Source: "KPRL Annual Management Incentive (AIP): how it is calculated and
where every number comes from" (calculator v31, BONUS ENGINE section J).

  1 pool            = annual revenue target x pool rate (0.2% maximum)
  2 profit gate     = pool if average of the four quarterly EBITDA margins
                      >= gate (30%), else 0 - all or nothing
  3 average score   = mean of the four quarterly company scores
  4 annual score    = 60% x step 3 + 40% x Board strategic score
  5 AIP multiplier  = step 4 through aip_multiplier()
  6 effective pool  = step 2 x step 5
  7 manager score   = points x appraisal_multiplier(annual appraisal), where
                      annual appraisal = average of the quarterly appraisals
  8 manager AIP     = step 6 x own score / sum of all scores

Every intermediate is returned. Money is rounded to kobo (half-up) only at
the end, each share on its own, exactly as the calculator shows it (the CEO's
959,314.55 in the worked example). The rounded shares can therefore differ
from the effective pool by a few kobo; "rounding_difference" reports it.
"""
from decimal import Decimal, ROUND_HALF_UP

ZERO, ONE = Decimal(0), Decimal(1)
KOBO = Decimal("0.01")
MAX_POOL_RATE = Decimal("0.002")
MIN_GATE = Decimal("0.30")


def D(v, default=ZERO):
    """Exact Decimal from int / float / str (floats through repr)."""
    if v is None or v is False or v == "":
        return default
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        return Decimal(repr(v))
    return Decimal(str(v))


def fraction(v):
    """0-100 percent or 0-1 fraction -> fraction. None stays None."""
    if v is None or v is False or v == "":
        return None
    d = D(v)
    return d / Decimal(100) if d > Decimal(2) else d


def aip_multiplier(score):
    """Step 5: annual score -> pool multiplier (0.70 .. 1.20)."""
    s = D(score)
    if s < Decimal("0.6"):
        return Decimal("0.7")
    if s < Decimal("0.7"):
        return Decimal("0.7") + (s - Decimal("0.6"))
    if s < Decimal("0.8"):
        return Decimal("0.8") + (s - Decimal("0.7"))
    if s < Decimal("0.9"):
        return Decimal("0.9") + (s - Decimal("0.8"))
    return min(Decimal("1.2"), ONE + (s - Decimal("0.9")) * 2)


def appraisal_multiplier(appraisal):
    """Step 7: same curve as the quarterly team bonus. Below 65% -> 0."""
    a = D(appraisal)
    if a < Decimal("0.65"):
        return ZERO
    if a < Decimal("0.75"):
        return Decimal("0.6") + (a - Decimal("0.65")) / Decimal("0.1") * Decimal("0.15")
    if a < Decimal("0.9"):
        return Decimal("0.75") + (a - Decimal("0.75")) / Decimal("0.15") * Decimal("0.15")
    return min(Decimal("1.1"), Decimal("0.9") + (a - Decimal("0.9")) / Decimal("0.1") * Decimal("0.2"))


def annual_appraisal(quarter_scores):
    """H: average of the quarterly appraisals. A quarter with no score is
    left out (open management decision); no score at all -> 0."""
    scores = [fraction(x) for x in (quarter_scores or []) if x is not None and x is not False]
    scores = [s for s in scores if s is not None]
    return sum(scores, ZERO) / len(scores) if scores else ZERO


def _mean(values):
    vals = [D(v) for v in values]
    return sum(vals, ZERO) / len(vals) if vals else ZERO


def compute_aip(revenue_target, pool_rate, quarter_ebitda, gate, quarter_scores,
                board_score, managers):
    """Steps 1-8.

    quarter_ebitda / gate: fractions (0.40 = 40%).  quarter_scores, board_score: 0-1.
    managers: [{"id", "points", "quarter_appraisals": [..]}] - eligible people only.
    Returns a dict of Decimals plus "lines" (one dict per manager).
    """
    pool = D(revenue_target) * D(pool_rate)
    full_year_ebitda = _mean(quarter_ebitda)
    gate_factor = ONE if full_year_ebitda >= D(gate) else ZERO
    funded = pool * gate_factor
    avg_score = _mean(quarter_scores)
    annual_score = Decimal("0.6") * avg_score + Decimal("0.4") * D(board_score)
    multiplier = aip_multiplier(annual_score)
    effective = funded * multiplier

    lines = []
    for m in managers or []:
        appraisal = annual_appraisal(m.get("quarter_appraisals"))
        mult = appraisal_multiplier(appraisal)
        points = D(m.get("points"))
        lines.append({"id": m.get("id"), "points": points, "annual_appraisal": appraisal,
                      "appraisal_multiplier": mult, "score": points * mult,
                      "amount_exact": ZERO, "amount": ZERO})
    total_score = sum((l["score"] for l in lines), ZERO)
    if total_score > 0 and effective > 0:
        for l in lines:
            l["amount_exact"] = effective * l["score"] / total_score
            l["amount"] = l["amount_exact"].quantize(KOBO, rounding=ROUND_HALF_UP)
    return {
        "pool": pool, "full_year_ebitda": full_year_ebitda, "gate_factor": gate_factor,
        "funded_pool": funded, "average_company_score": avg_score,
        "annual_score": annual_score, "aip_multiplier": multiplier,
        "effective_pool": effective, "total_score": total_score,
        "total_exact": sum((l["amount_exact"] for l in lines), ZERO),
        "total_paid": sum((l["amount"] for l in lines), ZERO),
        "rounding_difference": sum((l["amount"] - l["amount_exact"] for l in lines), ZERO),
        "lines": lines,
    }
