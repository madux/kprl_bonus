"""Team bonus rule changes (80/20, sales-track weighting, no sales-track
minimum): the app's pure operations engine against the client's reference
engine (tests/reference_2027/team_bonus.py) on calculator v31.7 Q3 2026 data.

Pure Python, no Odoo:  python tests/test_team_bonus_2027.py
"""
import json
import sys
from decimal import Decimal as D
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "models" / "compensation"))
sys.path.insert(0, str(Path(__file__).resolve().parent / "reference_2027"))
import operations as OPS
from policy import PolicySnapshot
import team_bonus as REF

FX = json.loads((Path(__file__).resolve().parent / "reference_2027"
                 / "v31_7_q3_2026_fixture.json").read_text(encoding="utf-8"))
FAILS = []
TRACK = {"Ops": "ops", "Sales": "sales", "Ops+Sales": "both"}
GMP = {1.0: "clean", 0.95: "minor", 0.8: "major", 0.6: "critical"}
POOL_KEY = {"OPM": "opm", "SEN-MGT": "sen", "OPS-SUP": "sup"}


def check(label, ok, detail=""):
    if not ok:
        FAILS.append(label)
        print("FAIL %s %s" % (label, detail))


def d(x):
    return D(str(x)) if x not in (None, "") else D(0)


def ref_run(settings):
    staff = [REF.Employee(
        emp_id=r["emp_id"], name=r["name"], grade=r["grade"], department=r["department"],
        pool_type=r["pool_type"], appraisal=d(r["appraisal"]), behaviour=d(r["behaviour"]),
        years_service=d(r["years"]), skill_points=d(r["skill"]), base_points_override=d(r["base"]),
        eligible=(r["eligible"] == "Yes"), malus=d(r["malus"]), track=r["track"]) for r in FX["staff"]]
    q = FX["quarter"]
    quarter = REF.Quarter(
        funded_pool=d(q["funded_pool"]), company_mult=d(q["company_mult"]), ebitda=d(q["ebitda"]),
        ebitda_margin=d(q["ebitda_margin"]), company_gmp_factor=d(q["company_gmp_factor"]),
        dept_mult={r["department"]: d(r["dept_mult"]) for r in FX["staff"]},
        dept_gmp_factor={r["department"]: d(r["dept_gmp"]) for r in FX["staff"]})
    return REF.compute_team_bonus(staff, quarter, settings)


def app_run(sen_share, weight, floor_sales):
    """The same quarter through the app's operations.py functions."""
    pol = PolicySnapshot(senior_mgmt_share_of_sup=sen_share, sales_track_weight=weight,
                         floor_for_sales_track=floor_sales, junior_floor=25000.0,
                         hygiene_floor=20000.0, opm_share=0.50)
    q = FX["quarter"]
    rows = FX["staff"]
    raw = lambda r: float(r["base"]) + float(r["skill"])
    dept_mult = {r["department"]: float(r["dept_mult"]) for r in rows}
    dept_w = OPS.weighted_department_multiplier(
        [(r["department"], raw(r)) for r in rows], dept_mult)          # RAW points
    eff = OPS.workbook_effective_pool(q["funded_pool"], 1.0, 1.0, q["company_mult"],
                                      dept_w, q["ebitda"], pol.bonus_pool_cap_pct)["effective_pool"]
    opm = eff * pol.opm_share
    sup = eff - opm
    pools = {"OPM": opm, "SEN-MGT": sup * sen_share, "OPS-SUP": sup - sup * sen_share}
    pts = {k: 0.0 for k in pools}
    for r in rows:
        pts[r["sub_pool"]] += OPS.weighted_points(raw(r), TRACK[r["track"]], pol)   # WEIGHTED
    vpp = {k: OPS.value_per_point(pools[k], pts[k]) for k in pools}

    def one(r, proration):
        return OPS.calculate_operations_payout(
            {"base_points": r["base"], "skill_premium": r["skill"], "skill_max": 99.0,
             "track": TRACK[r["track"]], "years_of_service": r["years"],
             "malus_percent": float(r["malus"]) * 100.0,
             "deferral_rate": float(REF.GRADES.get(r["grade"], {}).get("defer", 0))},
            {"appraisal": r["appraisal"], "behaviour": r["behaviour"],
             "dept_kpi_mult_override": r["dept_mult"],
             "dept_gmp_status": GMP[round(float(r["dept_gmp"]), 2)]},
            pol, {"value_per_point": vpp[r["sub_pool"]],
                  "floor_eligible": q["ebitda_margin"] >= 0.20},
            proration_factor=proration)

    gross = sum((one(r, 1.0).get("gross_bonus") or 0.0) for r in rows)
    factor = OPS.pool_proration_factor(gross, eff)
    return ({r["emp_id"]: one(r, factor) for r in rows},
            {"effective_pool": eff, "pools": pools, "vpp": vpp, "points": pts})


def compare(tag, app, app_s, ref, ref_s):
    check("%s effective pool" % tag, abs(app_s["effective_pool"] - float(ref_s["effective_pool"])) < 0.01)
    for k in app_s["vpp"]:
        check("%s value per point %s" % (tag, k), abs(app_s["vpp"][k] - float(ref_s["vpp"][k])) < 0.0001,
              "app=%r ref=%r" % (app_s["vpp"][k], ref_s["vpp"][k]))
    n = 0
    for r in FX["staff"]:
        a, b = app[r["emp_id"]], ref[r["emp_id"]]
        check("%s weighted points %s" % (tag, r["name"]),
              abs(a["weighted_points"] - float(b.weighted_points)) < 1e-9)
        if r["eligible"] != "Yes":
            continue  # leavers / unconfirmed are zeroed outside the pure ops function
        n += 1
        check("%s net payable %s" % (tag, r["name"]),
              abs((a.get("net_payable") or 0.0) - float(b.net_payable)) < 0.01,
              "app=%r ref=%s" % (a.get("net_payable"), b.net_payable))
        check("%s minimum %s" % (tag, r["name"]), abs((a.get("floor") or 0.0) - float(b.floor)) < 0.01,
              "app=%r ref=%s" % (a.get("floor"), b.floor))
    return n


OLD = REF.Settings(sen_mgmt_share=D("0.70"), sales_track_weight=D(1), floor_for_sales_track=True)
NEW = REF.Settings()

# the reference itself reproduces calculator v31.7 (guards the copied files)
ref_old, ref_old_s = ref_run(OLD)
for r in FX["staff"]:
    check("reference = v31.7 %s" % r["name"],
          abs(ref_old[r["emp_id"]].net_payable - d(r["expect_net"])) < D("0.01"))

app_old, app_old_s = app_run(0.70, 1.0, True)
n_old = compare("v31.7 rules", app_old, app_old_s, ref_old, ref_old_s)
ref_new, ref_new_s = ref_run(NEW)
app_new, app_new_s = app_run(0.80, 0.50, False)
n_new = compare("new rules", app_new, app_new_s, ref_new, ref_new_s)

# spec rules, on the app's own results
check("weighting never changes the pool size", app_old_s["effective_pool"] == app_new_s["effective_pool"])
check("OPM value per point unchanged", app_old_s["vpp"]["OPM"] == app_new_s["vpp"]["OPM"])
check("80/20 split", abs(app_new_s["pools"]["SEN-MGT"]
                         / (app_new_s["pools"]["SEN-MGT"] + app_new_s["pools"]["OPS-SUP"]) - 0.8) < 1e-12)
sales = [r for r in FX["staff"] if r["track"] != "Ops"]
check("14 people on a sales track", len(sales) == 14)
for r in sales:
    a = app_new[r["emp_id"]]
    check("half points %s" % r["name"], a["weighted_points"] == (float(r["base"]) + float(r["skill"])) * 0.5)
    check("no minimum %s" % r["name"], (a.get("floor") or 0.0) == 0.0)
for r in FX["staff"]:
    if r["track"] == "Sales":
        check("sales field staff paid 0 %s" % r["name"], (app_new[r["emp_id"]].get("net_payable") or 0.0) == 0.0)
    elif r["track"] == "Ops":
        check("ops minimum kept %s" % r["name"],
              app_new[r["emp_id"]].get("floor") == app_old[r["emp_id"]].get("floor"))
check("some ops staff still on the minimum",
      any((app_new[r["emp_id"]].get("floor") or 0) > 0 for r in FX["staff"] if r["track"] == "Ops"))
for k in ("KPRL-003", "KPRL-004"):   # GM, NSM
    check("GM/NSM fall %s" % k, app_new[k]["net_payable"] < app_old[k]["net_payable"])
# weight 100% + old split + minimum allowed = the old rules exactly
same, _s = app_run(0.70, 1.0, True)
check("weight 1.0 is identical to no rule",
      all(same[k].get("net_payable") == app_old[k].get("net_payable") for k in same))
# Control Panel mapping
m = PolicySnapshot.from_mapping({"sales_track_weight_pct": 50.0, "senior_mgmt_share_pct": 80.0})
check("mapping 50% / 80%", m.sales_track_weight == 0.5 and m.senior_mgmt_share_of_sup == 0.8
      and m.floor_for_sales_track is False)
m = PolicySnapshot.from_mapping({"sales_track_weight_pct": 100.0, "floor_for_sales_track": True})
check("mapping 100% + minimum on", m.sales_track_weight == 1.0 and m.floor_for_sales_track is True)
check("mapping 0% is zero, not the default",
      PolicySnapshot.from_mapping({"sales_track_weight_pct": 0.0}).sales_track_weight == 0.0)
check("Ops+Sales label", OPS.normalize_track("Ops+Sales") == "both")

print("staff compared: %d (v31.7 rules), %d (new rules)" % (n_old, n_new))
if FAILS:
    print("FAILURES: %d" % len(FAILS))
    sys.exit(1)
print("TEAM BONUS 2027 CHECKS PASSED")
