"""Annual Management Incentive (AIP): the pure calculation against the client's
worked example (calculator v31.7, BONUS ENGINE section J rows 94-134) and the
rules of "KPRL_AIP_Calculation_Explained.pdf" section 7.

Pure Python, no Odoo:  python tests/test_aip_calculation.py
"""
import sys
from decimal import Decimal as D
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "models" / "compensation"))
import aip as A

FAILS = []


def check(label, got, want, tol="0.005"):
    ok = (abs(D(str(got)) - D(str(want))) <= D(tol)) if not isinstance(want, bool) else got is want
    if not ok:
        FAILS.append(label)
        print("FAIL %s got=%r want=%r" % (label, got, want))


# the calculator's typed list: (id, points, annual appraisal, AIP amount)
EXAMPLE = [
    ("KPRL-001", 12, "0.97", "959314.5462941977"), ("KPRL-002", 12, "0.97", "959314.5462941977"),
    ("KPRL-003", 12, "0.9568", "934962.7155036523"), ("KPRL-004", 10, "0.7595", "583813.6201205472"),
    ("KPRL-005", 12, "0.8046", "742177.3884118379"), ("KPRL-007", 7, "0.6823", "348916.07554577774"),
    ("KPRL-009", 8, "0.72", "433536.3814983392"), ("KPRL-010", 8, "0.8526", "524302.296263098"),
    ("KPRL-018", 8, "0.8102", "498228.61885099934"), ("KPRL-006", 7, "0.8091", "435358.1567184654"),
    ("KPRL-011", 6, "0.7508", "346275.6544988864"),
]
Q_SCORES = ["0.875", "0.88", "0.84", "0.87"]


def run(ebitda=("0.40",) * 4, board="0.80", managers=None, scores=Q_SCORES, rate="0.002"):
    managers = managers if managers is not None else [
        {"id": i, "points": p, "quarter_appraisals": [a] * 4} for i, p, a, _amt in EXAMPLE]
    return A.compute_aip("3600000000", rate, list(ebitda), "0.30", list(scores), board, managers)


r = run()
check("1 pool", r["pool"], "7200000")
check("2 profit gate", r["funded_pool"], "7200000")
check("3 average company score", r["average_company_score"], "0.86625", "0.0000001")
check("4 annual score", r["annual_score"], "0.83975", "0.0000001")
check("5 AIP multiplier", r["aip_multiplier"], "0.93975", "0.0000001")
check("6 effective pool", r["effective_pool"], "6766200")
check("total score 88.02", r["total_score"], "88.02", "0.005")
by = {l["id"]: l for l in r["lines"]}
for i, _p, _a, amt in EXAMPLE:
    check("8 AIP %s" % i, by[i]["amount"], amt, "0.006")
check("CEO 12 x 1.04 = 12.48", by["KPRL-001"]["score"], "12.48", "0.0000001")
check("CEO AIP 959,314.55", by["KPRL-001"]["amount"], "959314.55", "0.0001")
check("Dr. Sulaimon AIP 742,177.39", by["KPRL-005"]["amount"], "742177.39", "0.0001")
check("Yetunde AIP 346,275.65", by["KPRL-011"]["amount"], "346275.65", "0.0101")
# rule 4: total paid equals the effective pool (exactly before rounding; each
# share is then rounded to the kobo on its own, as the calculator shows it)
check("total = effective pool, exact", r["total_exact"], "6766200", "0.0000000001")
check("total paid within rounding", r["total_paid"], "6766200.00", "0.06")
check("rounding difference reported", r["rounding_difference"], r["total_paid"] - r["total_exact"], "0")

# rule 3: the profit gate is all or nothing
low = run(ebitda=("0.299",) * 4)
check("29.9% -> pool 0", low["effective_pool"], "0", "0")
check("29.9% -> nobody paid", low["total_paid"], "0", "0")
check("exactly 30% bakes", run(ebitda=("0.30",) * 4)["gate_factor"], "1", "0")
check("gate uses the average of the quarters", run(ebitda=("0.10", "0.50", "0.30", "0.30"))["gate_factor"], "1", "0")
check("average below the gate", run(ebitda=("0.10", "0.40", "0.30", "0.30"))["gate_factor"], "0", "0")

# multiplier break points (section 5)
for score, want in (("0.59", "0.70"), ("0.60", "0.70"), ("0.65", "0.75"), ("0.70", "0.80"),
                    ("0.80", "0.90"), ("0.90", "1.00"), ("0.95", "1.10"), ("1.00", "1.20"), ("1.40", "1.20")):
    check("multiplier at %s" % score, A.aip_multiplier(score), want, "0.0000001")
for a, want in (("0.6499", "0"), ("0.65", "0.60"), ("0.75", "0.75"), ("0.90", "0.90"), ("1.00", "1.10")):
    check("appraisal multiplier at %s" % a, A.appraisal_multiplier(a), want, "0.0000001")

# H: annual appraisal = average of the four quarterly appraisals; a missing quarter is left out
check("average of four", A.annual_appraisal([80, 90, 70, 100]), "0.85", "0.0000001")
check("percent or fraction", A.annual_appraisal(["0.8", "0.9", "0.7", "1.0"]), "0.85", "0.0000001")
check("missing quarter left out", A.annual_appraisal([80, None, 90, None]), "0.85", "0.0000001")
check("no appraisal at all", A.annual_appraisal([None] * 4), "0", "0")

# everyone below 65%: nothing is paid (rule 4's exception)
none = run(managers=[{"id": 1, "points": 12, "quarter_appraisals": [60] * 4},
                     {"id": 2, "points": 8, "quarter_appraisals": [None] * 4}])
check("all scores 0 -> nothing paid", none["total_paid"], "0", "0")
# a lower pool rate shrinks the pool in proportion
check("pool rate 0.1%", run(rate="0.001")["pool"], "3600000", "0")
# rounding leftovers never lose or create a kobo
three = run(managers=[{"id": i, "points": 7, "quarter_appraisals": [80] * 4} for i in range(3)])
check("three equal shares total the pool within a kobo each", three["total_paid"], three["effective_pool"], "0.03")

if FAILS:
    print("FAILURES: %d" % len(FAILS))
    sys.exit(1)
print("AIP CALCULATION CHECKS PASSED")
