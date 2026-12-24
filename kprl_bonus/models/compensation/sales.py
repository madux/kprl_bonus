"""Sales commission engine (pure Python, no Odoo imports, no ORM).

Implements spec steps 19-25 (sales leg), faithful to the workbook pattern
confirmed in sales_engine_main_line.py:
  role shares -> attainment/retrieval by role -> ramp gates (sales gate
  is master) -> commissionable bases -> 0.30%/0.70% legs -> eligible ->
  sales KPI -> accelerator -> tenure -> leadership floor (RSM) ->
  2M/5M caps -> final payout.

Every intermediate is returned, not just the final amount.
"""
try:
    from . import multipliers as M
except ImportError:
    import multipliers as M

TOP_ROLES = ("gm", "nsm", "headtech", "head_tech")
RSM_ROLES = ("rsm",)
# The combined RSM+ASM role was scrapped (approved Option D rules); it is refused.
REFUSED_ROLES = ("rsm_asm", "rsm+asm", "dual")
ASM_ROLES = ("asm",)


def is_option_d(p):
    p = p if isinstance(p, dict) else p.__dict__
    # Approved rules unless a policy explicitly says v31.
    return str(p.get("sales_rule_set") or "option_d").lower() == "option_d"


# ---------------------------------------------------------------------------
# Decimal arithmetic (spec A2/A4): every money / rate calculation below runs on
# decimal.Decimal; floats are only accepted at the edges (converted through
# their shortest repr so 0.1 is exactly 0.1) and returned to callers as float.
# Division by zero yields None/0, rounding happens once, on the final payout.
# ---------------------------------------------------------------------------
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal(0)
ONE = Decimal(1)


def D(v, default=None):
    """Exact Decimal from int/float/str/Decimal (floats via repr). None -> default."""
    if v is None:
        return default
    if isinstance(v, Decimal):
        return v
    if isinstance(v, float):
        return Decimal(repr(v))
    return Decimal(str(v))


def _dz(v):
    return D(v, ZERO)


def _frac(v):
    """0-100 percent or 0-1 fraction -> Decimal fraction (mirrors M.normalize_fraction)."""
    d = D(v)
    if d is None:
        return None
    return d / Decimal(100) if d > Decimal(2) else d


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _ramp_gate(attain, floor, minimum):
    a, f, m = _frac(attain), _frac(floor), _frac(minimum)
    if m <= f:
        return ONE if a >= m else ZERO
    return _clamp((a - f) / (m - f), ZERO, ONE)


def _kpi(pk, call, cov, new, p):
    if pk is None or call is None or cov is None or new is None:
        return None
    w = (D(pk) * _dz(p.get("kpi_pk", 0.40) or 0.40)
         + D(call) * _dz(p.get("kpi_call", 0.10) or 0.10)
         + D(cov) * _dz(p.get("kpi_coverage", 0.30) or 0.30)
         + D(new) * _dz(p.get("kpi_new", 0.20) or 0.20))
    return (_dz(p.get("sales_kpi_floor", 0.80) or 0.80)
            + _clamp(w, ZERO, ONE) * _dz(p.get("sales_kpi_range", 0.40) or 0.40))


def _accelerator(attain, kick, ceil, boost):
    a, k, c = _frac(attain), _frac(kick), _frac(ceil)
    if c == k:
        return ONE
    return ONE + D(boost) * _clamp((a - k) / (c - k), ZERO, ONE)


def _tenure(years, step=Decimal("0.03"), step_years=3, cap=Decimal("0.12")):
    if years is None:
        return None
    n = int((D(years) / Decimal(step_years)).to_integral_value(rounding="ROUND_FLOOR"))
    return ONE + min(cap, Decimal(n) * step)


def round_half_up(value, places=2):
    q = Decimal(1).scaleb(-int(places))
    return float(D(value, ZERO).quantize(q, rounding=ROUND_HALF_UP))


def normalize_role(role):
    """Canonical role key. None/empty -> None (missing, not zero)."""
    if role is None:
        return None
    r = str(role).strip().lower().replace("+", "_").replace(" ", "_")
    return r or None


def role_share(role, policy):
    """Commissionable share (Decimal) for a role."""
    p = policy if isinstance(policy, dict) else policy.__dict__
    r = normalize_role(role)
    if r in TOP_ROLES:
        key = {"gm": "gm_share", "nsm": "nsm_share"}.get(r, "headtech_share")
        return _dz(p.get(key, 0.0) or 0.0)
    if r in RSM_ROLES:
        return _dz(p.get("rsm_share", 0.22) or 0.0)
    if r in ASM_ROLES:
        return _dz(p.get("asm_share", 0.56) or 0.0)
    return ZERO


def _div(n, d):
    d = D(d)
    return (D(n, ZERO) / d) if d else None


def attainment_for_role(role, s):
    """Sales attainment (Decimal) by role. None when the divisor is missing/zero."""
    r = normalize_role(role)
    if r in TOP_ROLES:
        return _div(s.get("national_sales"), s.get("national_target"))
    if r in RSM_ROLES:
        return _div(s.get("territory_sales"), s.get("territory_target"))
    return _div(s.get("own_sales"), s.get("own_target"))


def retrieval_rate_for_role(role, s):
    """Retrieval rate (Decimal) by role. None when the divisor is missing/zero."""
    r = normalize_role(role)
    if r in TOP_ROLES:
        return _div(s.get("national_retrieval"), s.get("national_sales"))
    if r in RSM_ROLES:
        return _div(s.get("territory_retrieval"), s.get("territory_sales"))
    return _div(s.get("own_retrieval"), s.get("own_sales"))


def gate_pair_for_role(role, policy):
    """((sales_floor, sales_min), (retr_floor, retr_min)) for a role."""
    p = policy if isinstance(policy, dict) else policy.__dict__
    r = normalize_role(role)
    if r in TOP_ROLES:
        return (p.get("top_sales_gate", (0.50, 0.75)),
                p.get("top_retrieval_gate", (0.65, 0.80)))
    if r in RSM_ROLES:
        return (p.get("rsm_sales_gate", (0.65, 0.80)),
                p.get("rsm_retrieval_gate", (0.70, 0.80)))
    return (p.get("asm_sales_gate", (0.65, 0.80)),
            p.get("asm_retrieval_gate", (0.70, 0.85)))


def commissionable_bases(role, s, policy):
    """(sales_base, retrieval_base) Decimals before commission rates."""
    p = policy if isinstance(policy, dict) else policy.__dict__
    r = normalize_role(role)
    gm = _dz(p.get("gm_share", 0.09) or 0.0)
    nsm = _dz(p.get("nsm_share", 0.08) or 0.0)
    ht = _dz(p.get("headtech_share", 0.05) or 0.0)
    rsm = _dz(p.get("rsm_share", 0.22) or 0.0)
    asm = _dz(p.get("asm_share", 0.56) or 0.0)
    nz = lambda k: _dz(s.get(k))
    if r == "gm":
        return nz("national_sales") * gm, nz("national_retrieval") * gm
    if r == "nsm":
        return nz("national_sales") * nsm, nz("national_retrieval") * nsm
    if r in ("headtech", "head_tech"):
        return nz("national_sales") * ht, nz("national_retrieval") * ht
    if r in RSM_ROLES:
        sb = nz("territory_sales") * rsm
        rb = nz("territory_retrieval") * rsm
        if is_option_d(p):
            # Option D: own sales are credited again at asm_share x credit
            # (22% territory + 28% own); applies to both pots.
            own = asm * _dz(p.get("rsm_own_sales_credit", 0.5) or 0.0)
            sb += nz("own_sales") * own
            rb += nz("own_retrieval") * own
        return sb, rb
    if r in ASM_ROLES:
        return nz("own_sales") * asm, nz("own_retrieval") * asm
    return ZERO, ZERO


def _f(v):
    """Decimal -> float for the result dict (None passes through)."""
    return None if v is None else float(v)


def _calc(sales, policy, highest_asm_sub_base=0):
    """Decimal core. Returns a dict whose numeric values are Decimals."""
    p = policy if isinstance(policy, dict) else policy.__dict__
    s = dict(sales or {})
    out = {"sales_role": normalize_role(s.get("role"))}
    if out["sales_role"] is None:
        out.update({"final_payout": None, "blocked_reason": M.missing_reason("sales_role")})
        return out
    opt_d = is_option_d(p)
    if out["sales_role"] in REFUSED_ROLES:
        out.update({"final_payout": None,
                    "blocked_reason": "RSM+ASM role no longer exists; use RSM"})
        return out
    role = out["sales_role"]
    attain = attainment_for_role(role, s)
    retr_rate = retrieval_rate_for_role(role, s)
    (sf, sm), (rf, rm) = gate_pair_for_role(role, policy)
    sales_gate = _ramp_gate(attain, sf, sm) if attain is not None else None
    retr_gate = _ramp_gate(retr_rate, rf, rm) if retr_rate is not None else None
    out.update({"sales_attainment": attain, "retrieval_rate": retr_rate,
                "sales_gate": sales_gate, "retrieval_gate": retr_gate,
                "sales_gate_floor": sf, "sales_gate_minimum": sm,
                "retrieval_gate_floor": rf, "retrieval_gate_minimum": rm})
    if attain is None or sales_gate is None:
        out.update({"final_payout": None,
                    "blocked_reason": M.missing_reason("attainment")})
        return out
    s_base, r_base = commissionable_bases(role, s, policy)
    s_comm = s_base * _dz(p.get("sales_commission_rate", 0.004) or 0.0)
    r_comm = r_base * _dz(p.get("retrieval_commission_rate", 0.006) or 0.0)
    out.update({"role_share": role_share(role, policy),
                "commissionable_sales_base": s_base,
                "commissionable_retrieval_base": r_base,
                "sales_commission": s_comm, "retrieval_commission": r_comm})
    if opt_d and (p.get("retrieval_leg") or "separate_after_floor") == "separate_after_floor":
        # Option D S8: the two pots are gated separately; the collection pot
        # needs only retrieval_leg_sales_floor attainment (0 = none).
        leg_ok = attain >= _dz(p.get("retrieval_leg_sales_floor", 0.0) or 0.0)
        eligible = sales_gate * s_comm + ((retr_gate or ZERO) if leg_ok else ZERO) * r_comm
    else:
        # Workbook v31 col S = M*(P+N*Q): sales gate is the master gate.
        eligible = sales_gate * (s_comm + (retr_gate or ZERO) * r_comm)
    out["eligible_commission"] = eligible
    pk_eff = s.get("effective_pk", s.get("product_knowledge"))
    out["effective_pk"] = pk_eff
    kpi = _kpi(pk_eff, s.get("call_report"), s.get("customer_coverage"),
               s.get("new_customer"), p)
    out["kpi_multiplier"] = kpi
    if kpi is None:
        out.update({"final_payout": None,
                    "blocked_reason": M.missing_reason("sales_kpi")})
        return out
    accel = _accelerator(attain, p.get("accel_kick_in", 1.00),
                         p.get("accel_ceiling", 1.50), p.get("accel_boost", 0.50))
    tenure_m = _tenure(s.get("years_of_service"))
    calculated = eligible * kpi * (accel or ONE) * (tenure_m or ONE)
    out.update({"accelerator": accel, "years_of_service": s.get("years_of_service"),
                "tenure_multiplier": tenure_m, "calculated_payout": calculated})
    leadership_floor = ZERO
    if role in RSM_ROLES:
        leadership_floor = (sales_gate or ZERO) * _dz(p.get("leadership_premium", 1.20) or 0.0) * _dz(highest_asm_sub_base)
    out["leadership_floor"] = leadership_floor
    kick = _frac(p.get("accel_kick_in", 1.00))
    stretch = attain is not None and kick is not None and _frac(attain) > kick
    cap = _dz(p.get("stretch_cap", 5000000.0)) if stretch else _dz(p.get("normal_cap", 2000000.0))
    out.update({"cap": cap, "stretch_cap_applied": bool(stretch)})
    before_cap = max(calculated, leadership_floor)
    payout = max(min(before_cap, cap), ZERO)
    out["performance_pay"] = calculated
    out["rsm_floor"] = leadership_floor
    if not opt_d:
        out["final_payout"] = payout
        return out
    # Option D S12: minimum collection runs LAST, overriding floor and cap.
    min_coll = _dz(p.get("min_collection_for_any_bonus", 0.70) or 0.0)
    rate = retr_rate or ZERO
    if rate < min_coll:
        winner, payout = "collection below minimum", ZERO
        out["unspent"] = ZERO
    else:
        if before_cap > cap:
            winner = "cap"
        elif leadership_floor > calculated:
            winner = "leadership floor"
        elif payout > 0:
            winner = "performance"
        else:
            winner = "none"
    # S13: eligibility flag, applied after S12.
    if s.get("eligible", True) is False:
        out["unspent"] = payout
        payout, winner = ZERO, "not eligible"
    out["winner"] = winner
    out["final_payout"] = D(round_half_up(payout, p.get("payout_round_places", 2)))
    return out


def calculate_sales_payout(sales, policy, highest_asm_sub_base=0.0):
    """Single-employee sales payout (Decimal arithmetic, float results).

    Missing inputs -> None legs + reason. Round only the final payout, half-up
    (Option D); the unrounded intermediates are returned as floats.
    sales: {role, own_target, own_sales, own_retrieval, territory_sales,
            territory_retrieval, territory_target, national_sales,
            national_target, national_retrieval, product_knowledge,
            call_report, customer_coverage, new_customer, years_of_service}
    """
    raw = _calc(sales, policy, highest_asm_sub_base)
    return {k: (_f(v) if isinstance(v, Decimal) else v) for k, v in raw.items()}


def calculate_sales_payout_exact(sales, policy, highest_asm_sub_base=0):
    """Same as calculate_sales_payout but values stay Decimal (no float hop)."""
    return _calc(sales, policy, highest_asm_sub_base)


def asm_sub_base_exact(sales, policy):
    """ASM sub-base (Decimal): MIN(normal cap, eligible*KPI*tenure), pre-accelerator."""
    r = _calc(sales, policy)
    if r.get("sales_role") not in ASM_ROLES or r.get("eligible_commission") is None:
        return ZERO
    p = policy if isinstance(policy, dict) else policy.__dict__
    if r.get("kpi_multiplier") is None:
        return ZERO
    return min(_dz(p.get("normal_cap", 2000000.0) or 0.0),
               r["eligible_commission"] * (r.get("kpi_multiplier") or ZERO)
               * (r.get("tenure_multiplier") or ONE))


def asm_sub_base(sales, policy):
    """ASM sub-base for the leadership floor (float)."""
    return float(asm_sub_base_exact(sales, policy))


def aggregate_territory_performance(entries):
    """Sum staff actuals and targets for the workbook's territory roll-up."""
    totals = {"territory_sales": 0.0, "territory_retrieval": 0.0,
              "team_target": 0.0}
    for entry in entries or ():
        totals["territory_sales"] += float(entry.get("own_sales") or 0.0)
        totals["territory_retrieval"] += float(entry.get("own_retrieval") or 0.0)
        totals["team_target"] += float(entry.get("own_target") or 0.0)
    return totals


def normalize_pk_team(entries, policy):
    """Min-max PK normalization across the team (AD18). Returns pk map.

    effective = MEDIAN(0, (pk - min) / (max - min), 1). Degenerate
    (max == min) or missing pk falls back to the raw value.
    """
    pks = [e.get("product_knowledge") for e in (entries or [])]
    pks = [float(v) for v in pks if v is not None]
    if not pks:
        return {}
    lo, hi = min(pks), max(pks)
    span = hi - lo
    out = {}
    for e in (entries or []):
        key = e.get("employee_id", id(e))
        raw = e.get("product_knowledge")
        if raw is None or not span:
            out[key] = raw
        else:
            out[key] = max(0.0, min(1.0, (float(raw) - lo) / span))
    return out


def calculate_sales_batch(entries, policy):
    """Two-pass batch: ASM sub-bases per territory first, then finals
    (RSM leadership floor needs the highest ASM sub-base)."""
    entries = [dict(e) for e in (entries or [])]
    best = {}
    for e in entries:
        if normalize_role(e.get("role")) in ASM_ROLES and e.get("territory_key") is not None:
            v = asm_sub_base_exact(e, policy)
            k = e.get("territory_key")
            best[k] = max(best.get(k, ZERO), v)
    p = policy if isinstance(policy, dict) else policy.__dict__
    pk_norm = bool(p.get("pk_normalization_enabled", False))
    pk_map = normalize_pk_team(entries, policy) if pk_norm else {}
    results = []
    for _e in entries:
        e = _e
        if pk_norm:
            key = _e.get("employee_id", id(_e))
            e = dict(_e)
            e["effective_pk"] = pk_map.get(key, _e.get("product_knowledge"))
        top = best.get(e.get("territory_key"), ZERO)
        r = calculate_sales_payout(e, policy, highest_asm_sub_base=top)
        r["employee_id"] = e.get("employee_id")
        r["territory_key"] = e.get("territory_key")
        results.append(r)
    return results
