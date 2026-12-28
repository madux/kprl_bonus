"""
KPRL quarterly TEAM BONUS — reference calculation (2027 rules)
================================================================

Source of truth: KPRL Bonus Calculator v31 (sheets BONUS ENGINE and STAFF PAYOUT),
with the three 2027 changes approved by the CEO/MD on 28 Dec 2026:

  CHANGE 1  Support pool split 80/20 (was 70/30)
            Senior-management sub-pool = 80% of the support pool,
            operations-support sub-pool = 20%.          -> Settings.sen_mgmt_share

  CHANGE 2  Regrades (data only, no code):              -> Employee.grade
            Yetunde Arojo  -> "Team Leads - Tier 1"
            Olufemi Oladiti -> "Team Leads - Tier 1"
            Sukurat Sogbaike stays "Ast. Team Leads"; Kafayat Odelade stays
            "Senior Managers - Tier 2".

  CHANGE 3  Sales-track weighting: ANY employee who earns from the sales commission
            pool (Employee Master "Track" = "Ops+Sales" or "Sales") counts at 50% of
            their points in the team bonus. Covers the GM, the NSM, and RSMs/ASMs.
            Decided by the CEO/MD 28 Dec 2026.         -> Settings.sales_track_weight

  CHANGE 4  No minimum payment (N20,000 / N25,000 floor) for anyone on a sales track.
            RSMs/ASMs earn through sales commission only.
            Decided by the CEO/MD 28 Dec 2026.         -> Settings.floor_for_sales_track = False

Everything is in Decimal. Amounts are naira. Round only for display/payment
(kobo, ROUND_HALF_UP), never in the middle of the calculation.

Pipeline (one quarter), in this order:
  1. Weighted points      wp = (base + skill) x sales-track weight
  2. Effective pool       E  = min(funded x (0.6 x company_mult + 0.4 x dept_mult_w), cap% x EBITDA)
                          dept_mult_w = sum(points x dept_mult) / sum(points)   [RAW points, not weighted]
  3. Pools                OPM = E x opm_share; SUP = E - OPM;
                          SEN = SUP x sen_mgmt_share; OPS_SUP = SUP - SEN
  4. Value per point      VPP[pool] = pool / sum(wp of everyone in that pool)
                          (leavers and unconfirmed staff STAY in the sum - policy 3.6/3.7)
  5. Base amount          base = wp x VPP[pool]
  6. Gross                gross = base x dept_mult x appraisal_mult x behaviour_mult x (1.10 if appraisal >= 90%)
  7. Proration            if sum(gross) > E: everyone x E / sum(gross)
  8. Tenure               x (1 + min(12%, 3% per 3 completed years))
  9. Minimum payment      max(step 8, floor)   [floor only if EBITDA >= 20% and appraisal >= 65%,
                                                and never for a sales track - CHANGE 4]
 10. Not eligible         -> 0 (and record what they would have had as 'unspent')
 11. Deferral             deferred = step 9 x defer_rate(grade); immediate = step 9 - deferred
 12. Net payable          min(cap, immediate x dept_GMP x (1 - malus) x QA/QC relief)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP

D = Decimal
ZERO, ONE = D(0), D(1)
KOBO = D("0.01")

# ---------------------------------------------------------------- reference data
# Grade table (Reference Tables / GradePtsTbl): base points, AIP, deferral rate
GRADES = {
    "Senior Management":        {"base": D(10),  "defer": D("0.15")},
    "Senior Managers - Tier 1": {"base": D(8),   "defer": D("0.15")},
    "Senior Managers - Tier 2": {"base": D(7),   "defer": D("0.10")},
    "Senior Managers - Tier 3": {"base": D(6),   "defer": ZERO},
    "Team Leads - Tier 1":      {"base": D(5),   "defer": ZERO},
    "Ast. Team Leads":          {"base": D(4),   "defer": ZERO},
    "Manager":                  {"base": D(3),   "defer": ZERO},
    "Asst. Manager":            {"base": D(2),   "defer": ZERO},
    "1st Level Supervisor":     {"base": D(2),   "defer": ZERO},
    "2nd Level Supervisor":     {"base": D("1.5"), "defer": ZERO},
    "Junior Staff":             {"base": D(1),   "defer": ZERO},
    "Hygiene Staff":            {"base": D("0.5"), "defer": ZERO},
}
# Grades that sit in the SENIOR-MANAGEMENT sub-pool when the employee's pool type is SUP-POOL
SENIOR_GRADES = {"Senior Management", "Senior Managers - Tier 1", "Senior Managers - Tier 2"}


@dataclass(frozen=True)
class Settings:
    opm_share: D = D("0.50")            # Control Panel L4: grand pool -> Operations
    sen_mgmt_share: D = D("0.80")       # Control Panel L5: support pool -> Senior management   (CHANGE 1; was 0.70)
    sales_track_weight: D = D("0.50")   # CHANGE 3: share of points counted for anyone on a sales track
    sales_tracks: frozenset = frozenset({"Ops+Sales", "Sales"})   # Employee Master col F values that earn sales commission
    ebitda_floor_gate: D = D("0.20")    # minimum payments only if EBITDA margin >= 20%
    appraisal_threshold: D = D("0.65")  # no team bonus below 65%
    exceptional_at: D = D("0.90")       # +10% premium and stretch cap at >= 90%
    exceptional_premium: D = D("0.10")
    floor_junior: D = D(25000)
    floor_hygiene: D = D(20000)         # staff with base points <= 0.5
    floor_for_sales_track: bool = False # CHANGE 4: no minimum payment for anyone on a sales track (RSMs/ASMs)
    cap_standard: D = D(2_000_000)
    cap_stretch: D = D(5_000_000)
    tenure_step: D = D("0.03")          # per 3 completed years
    tenure_max: D = D("0.12")
    pool_cap_pct_ebitda: D = D("0.10")  # effective pool never above 10% of quarterly EBITDA


@dataclass(frozen=True)
class Employee:
    emp_id: str
    name: str
    grade: str                    # key of GRADES
    department: str
    pool_type: str                # "OPM" or "SUP-POOL"  (Employee Master)
    appraisal: D                  # 0..1   (Q appraisal from the PMS)
    behaviour: D                  # 0..25
    years_service: D = ZERO
    skill_points: D = ZERO        # Employee Master "Skill Prem"
    track: str = "Ops"            # Employee Master col F: "Ops", "Ops+Sales" or "Sales"  (CHANGE 3)
    eligible: bool = True         # Performance Input col N "Eligible in period?" (policy 3.6 / 3.7)
    malus: D = ZERO               # 0..1, CEO-approved pre-payment malus
    base_points_override: D | None = None   # Employee Master "Base Pts" if typed instead of grade lookup


@dataclass(frozen=True)
class Quarter:
    funded_pool: D                # BONUS ENGINE B28: pool after profitability and GMP gates
    company_mult: D               # BONUS ENGINE B38: 0.70 .. 1.20
    ebitda: D                     # quarterly EBITDA in naira (for the 10% cap)
    ebitda_margin: D              # quarterly EBITDA margin 0..1 (for the minimum-payment gate)
    company_gmp_factor: D = ONE   # BONUS ENGINE B26 (1.0 = clean)
    dept_mult: dict = field(default_factory=dict)       # department -> 0.70..1.20  (missing = 1.0)
    dept_gmp_factor: dict = field(default_factory=dict) # department -> e.g. 0.95/0.80/0.60  (missing = 1.0)


@dataclass
class Result:
    emp_id: str
    name: str
    sub_pool: str = ""
    points: D = ZERO              # base + skill
    weighted_points: D = ZERO     # CHANGE 3 applied
    vpp: D = ZERO
    base_amount: D = ZERO
    gross: D = ZERO
    after_proration: D = ZERO
    after_tenure: D = ZERO
    floor: D = ZERO
    final: D = ZERO               # step 9 (0 if not eligible)
    deferred: D = ZERO
    immediate: D = ZERO
    net_payable: D = ZERO
    net_payable_kobo: D = ZERO
    unspent: D = ZERO             # what a non-eligible person would have received (kept by KPRL)


# ---------------------------------------------------------------- formulas
def base_points(e: Employee) -> D:
    if e.base_points_override is not None:
        return e.base_points_override
    return GRADES[e.grade]["base"]


def defer_rate(e: Employee) -> D:
    """STAFF PAYOUT col AA. Grades not in the table (e.g. RSM, ASM) defer 0%."""
    return GRADES.get(e.grade, {}).get("defer", ZERO)


def points(e: Employee) -> D:
    """STAFF PAYOUT col H = base points + skill premium."""
    return base_points(e) + e.skill_points


def weighted_points(e: Employee, s: Settings) -> D:
    """CHANGE 3. Anyone who earns from the sales pool counts at sales_track_weight of their points.
    Decided by TRACK (being on the commission roster), not by whether commission was earned
    this quarter - otherwise a bad sales quarter would buy back full team-bonus points."""
    w = s.sales_track_weight if e.track in s.sales_tracks else ONE
    return points(e) * w


def sub_pool(e: Employee) -> str:
    """STAFF PAYOUT col W."""
    if e.pool_type == "OPM":
        return "OPM"
    return "SEN-MGT" if e.grade in SENIOR_GRADES else "OPS-SUP"


def appraisal_mult(a: D) -> D:
    """STAFF PAYOUT col M: 0 below 65%; 0.60->0.75 (65-75%); 0.75->0.90 (75-90%); 0.90->1.10 (90-100%)."""
    if a < D("0.65"):
        return ZERO
    if a < D("0.75"):
        return D("0.6") + (a - D("0.65")) / D("0.1") * D("0.15")
    if a < D("0.9"):
        return D("0.75") + (a - D("0.75")) / D("0.15") * D("0.15")
    return min(D("1.1"), D("0.9") + (a - D("0.9")) / D("0.1") * D("0.2"))


def behaviour_mult(b: D) -> D:
    """STAFF PAYOUT col O: 0.90 + (behaviour / 25) x 0.20."""
    return D("0.9") + b / D(25) * D("0.2")


def tenure_mult(years: D, s: Settings) -> D:
    """STAFF PAYOUT col V: 1 + min(12%, 3% per completed 3 years)."""
    return ONE + min(s.tenure_max, D(int(years // 3)) * s.tenure_step)


def floor_amount(e: Employee, q: Quarter, s: Settings) -> D:
    """STAFF PAYOUT col AP. Uses the grade's BASE points (not weighted, not skill)."""
    if q.ebitda_margin < s.ebitda_floor_gate or e.appraisal < s.appraisal_threshold:
        return ZERO
    if e.track in s.sales_tracks and not s.floor_for_sales_track:   # CHANGE 4
        return ZERO
    base = base_points(e)
    if base <= D("0.5"):
        return s.floor_hygiene
    if base <= ONE:
        return s.floor_junior
    return ZERO


def effective_pool(staff: list[Employee], q: Quarter, s: Settings) -> D:
    """BONUS ENGINE B39 and B41. The department multiplier is weighted by RAW points (base + skill),
    so the sales-track weighting changes who gets the pool, never how big the pool is."""
    p_total = sum((points(e) for e in staff), ZERO)
    dept_w = (sum((points(e) * q.dept_mult.get(e.department, ONE) for e in staff), ZERO) / p_total) if p_total else ONE
    return min(q.funded_pool * (D("0.6") * q.company_mult + D("0.4") * dept_w), s.pool_cap_pct_ebitda * q.ebitda)


def compute_team_bonus(staff: list[Employee], q: Quarter, s: Settings = Settings()) -> tuple[dict, dict]:
    """Returns (results by emp_id, summary)."""
    E = effective_pool(staff, q, s)
    opm = E * s.opm_share
    sup = E - opm
    pools = {"OPM": opm, "SEN-MGT": sup * s.sen_mgmt_share, "OPS-SUP": sup - sup * s.sen_mgmt_share}

    # step 4: points per sub-pool - EVERYONE counts, eligible or not (policy 3.6 / 3.7)
    pts = {k: ZERO for k in pools}
    for e in staff:
        pts[sub_pool(e)] += weighted_points(e, s)
    vpp = {k: (pools[k] / pts[k] if pts[k] else ZERO) for k in pools}

    res = {}
    for e in staff:                                   # steps 5-6
        r = Result(e.emp_id, e.name, sub_pool(e), points(e), weighted_points(e, s))
        r.vpp = vpp[r.sub_pool]
        r.base_amount = r.weighted_points * r.vpp
        g = r.base_amount * q.dept_mult.get(e.department, ONE) * appraisal_mult(e.appraisal) * behaviour_mult(e.behaviour)
        if e.appraisal >= s.exceptional_at:
            g += g * s.exceptional_premium
        r.gross = g
        res[e.emp_id] = r

    total_gross = sum((r.gross for r in res.values()), ZERO)       # step 7 (everyone included)
    proration = min(ONE, E / total_gross) if total_gross else ONE

    for e in staff:                                   # steps 8-12
        r = res[e.emp_id]
        r.after_proration = r.gross * proration
        r.after_tenure = r.after_proration * tenure_mult(e.years_service, s)
        r.floor = floor_amount(e, q, s)
        would_be = max(r.after_tenure, r.floor)
        rate = defer_rate(e)
        qa = (ONE / q.company_gmp_factor) if e.department == "QA/QC" else ONE    # QA/QC insulated from company GMP gate
        cap = s.cap_stretch if e.appraisal >= s.exceptional_at else s.cap_standard
        def net(final):
            return min(cap, (final - final * rate) * q.dept_gmp_factor.get(e.department, ONE) * (ONE - e.malus) * qa)
        if e.eligible:
            r.final = would_be
            r.deferred = r.final * rate
            r.immediate = r.final - r.deferred
            r.net_payable = net(r.final)
        else:                                         # step 10
            r.unspent = net(would_be) + would_be * rate
        r.net_payable_kobo = r.net_payable.quantize(KOBO, rounding=ROUND_HALF_UP)

    summary = {"effective_pool": E, "pools": pools, "points": pts, "vpp": vpp, "proration": proration,
               "total_net_payable": sum((r.net_payable for r in res.values()), ZERO),
               "total_deferred": sum((r.deferred for r in res.values()), ZERO),
               "total_unspent": sum((r.unspent for r in res.values()), ZERO)}
    return res, summary


def explain(r: Result) -> str:
    n = lambda x: f"{x:,.2f}"
    return "\n".join([
        f"{r.emp_id} {r.name}  [{r.sub_pool}]",
        f"  points {r.points}  -> weighted {r.weighted_points}",
        f"  x value per point {n(r.vpp)} = base {n(r.base_amount)}",
        f"  gross (dept x appraisal x behaviour x premium) {n(r.gross)}",
        f"  after proration {n(r.after_proration)}  after tenure {n(r.after_tenure)}  floor {n(r.floor)}",
        f"  final {n(r.final)}  deferred {n(r.deferred)}  NET PAYABLE {n(r.net_payable_kobo)}",
        f"  unspent (not eligible) {n(r.unspent)}" if r.unspent else "",
    ]).rstrip()
