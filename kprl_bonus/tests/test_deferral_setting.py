"""Quarterly deferral comes from the period policy (Control Panel, Section D).

Pure Python, no Odoo:  python tests/test_deferral_setting.py
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "models" / "compensation"))
import grade_policy as G
from policy import PolicySnapshot
from preview import preview_payout

FAILS = []


def check(label, got, want):
    ok = abs(got - want) < 1e-9 if isinstance(want, float) else got == want
    if not ok:
        FAILS.append(label)
        print("FAIL %s got=%r want=%r" % (label, got, want))


def emp(grade, senior=True):
    return {"id": 1, "name": "T", "staff_id": "KPRL/9999", "status": "active",
            "grade": {"name": grade, "yp_points": 10.0, "skill_max": 2.0,
                      "aip_eligible": True, "is_senior_mgmt_tier": senior},
            "pool_type": "SUP", "track": "ops", "sales_role": "none",
            "years_of_service": 0, "skill_premium": 0.0}


PERF = {"appraisal": 0.9, "behaviour": 20.0}
POOL = {"value_per_point": 10000.0, "floor_eligible": True, "dept_kpi_score": 0.9}


def run(grade, pol, senior=True):
    r = preview_payout(emp(grade, senior), PERF, pol, POOL)
    return r["classification"]["deferral_rate"], r["operations_breakdown"]


# defaults = the rates used so far
d = PolicySnapshot()
check("default Senior Management", run("Senior Management", d)[0], 0.15)
check("default Tier 1", run("Senior Managers - Tier 1", d)[0], 0.15)
check("default Tier 2", run("Senior Managers - Tier 2", d)[0], 0.10)
check("default Tier 3", run("Senior Managers - Tier 3", d, senior=False)[0], 0.0)

# Control Panel set to 0: nothing is deferred, the whole bonus is immediate
z = PolicySnapshot.from_mapping({"senior_mgmt_deferred_rate": 0.0, "tier1_deferred_rate": 0.0,
                                 "tier2_deferred_rate": 0.0})
check("mapping keeps 0", (z.deferral_senior_mgmt, z.deferral_tier1, z.deferral_tier2), (0.0, 0.0, 0.0))
for g in ("Senior Management", "Senior Managers - Tier 1", "Senior Managers - Tier 2"):
    rate, ops = run(g, z)
    check("0%% rate %s" % g, rate, 0.0)
    check("nothing deferred %s" % g, ops["deferred_amount"], 0.0)
    check("all immediate %s" % g, ops["immediate_payment"], ops["final_before_deferral"])
# gross is the same; only the split between now and later moves
check("gross unchanged", run("Senior Management", z)[1]["gross_bonus"],
      run("Senior Management", d)[1]["gross_bonus"])

# each grade has its own rate
m = PolicySnapshot.from_mapping({"senior_mgmt_deferred_rate": 20.0, "tier1_deferred_rate": 5.0,
                                 "tier2_deferred_rate": 0.0})
check("own rate SM", run("Senior Management", m)[0], 0.20)
check("own rate T1", run("Senior Managers - Tier 1", m)[0], 0.05)
check("own rate T2", run("Senior Managers - Tier 2", m)[0], 0.0)
check("missing settings -> 15/15/10", PolicySnapshot.from_mapping({}).deferral_tier2, 0.10)
check("other grades ignore the setting", G.deferral_for_grade("Manager", m, 0.0), 0.0)

if FAILS:
    print("FAILURES: %d" % len(FAILS))
    sys.exit(1)
print("DEFERRAL SETTING CHECKS PASSED")
