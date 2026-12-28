"""Option D (approved Dec-2026 sales rules) golden test, pure Python.

Feeds the workbook's Q3-2026 inputs (cached in v31, labelled Q2) through the
engine with sales_rule_set='option_d' and requires the client's published
payouts (spec A3 table). Also pins the three worked examples and the edge
cases of spec A5, and proves v31 mode is untouched.
Run: python tests/test_option_d_sales_parity.py
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "models" / "compensation"))
sys.path.insert(0, str(BASE / "tools"))
import sales as S
from policy import PolicySnapshot
import xlsx_min

XLSX = os.environ.get("KPRL_WORKBOOK", str(BASE.parent / "KPRL_Bonus_Calculator_v31_Q3.xlsx"))
FAILS = []

# Client table (spec A3): staff id -> payout under the new rules
EXPECTED = {
    "KPRL-048": 469746.66, "KPRL-003": 218595.26, "KPRL-004": 193198.16,
    "KPRL-052": 192715.10, "KPRL-054": 182332.42, "KPRL-050": 89076.03,
    "KPRL-056": 63794.95, "KPRL-047": 56582.95, "KPRL-055": 37387.59,
    "KPRL-049": 7290.52, "KPRL-046": 0.0, "KPRL-051": 0.0,
    "KPRL-057": 0.0, "KPRL-053": 0.0,
}
TOTAL = 1510719.64


def check(label, got, want, tol=0.01):
    if abs(float(got) - float(want)) > tol:
        FAILS.append(label)
        print("FAIL %s got=%r want=%r" % (label, got, want))


OPT_D = dict(
    sales_rule_set="option_d", retrieval_leg="separate_after_floor",
    retrieval_leg_sales_floor=0.0, min_collection_for_any_bonus=0.70,
    rsm_own_sales_credit=0.5, payout_round_places=2,
    retrieval_commission_rate=0.006,  # the rate these workbook figures were approved on
    rsm_sales_gate=(0.55, 0.80), asm_sales_gate=(0.55, 0.80))
pol_d = PolicySnapshot(**OPT_D)

wb = xlsx_min.load_workbook(XLSX, data_only=True)
ws = wb["SALES ENGINE"]
cell = lambda r, c: ws.cell(r, c).value
col = lambda letter: xlsx_min._col_to_index(letter)
ROLE = {"GM": "gm", "NSM": "nsm", "HeadTech": "headtech", "RSM": "rsm",
        "ASM": "asm", "RSM+ASM": "rsm"}  # RSM+ASM is scrapped: regional managers are RSM
rows = [r for r in range(18, 98) if cell(r, col("B"))]
nat_target = 908500000.0
tsales, tretr, ttarget = {}, {}, {}
for r in rows:
    t = cell(r, col("E"))
    tsales[t] = tsales.get(t, 0.0) + (cell(r, col("G")) or 0.0)
    tretr[t] = tretr.get(t, 0.0) + (cell(r, col("H")) or 0.0)
    ttarget[t] = ttarget.get(t, 0.0) + (cell(r, col("F")) or 0.0)
nat_sales = sum(cell(r, col("G")) or 0.0 for r in rows)
nat_retr = sum(cell(r, col("H")) or 0.0 for r in rows)

entries = []
for r in rows:
    t = cell(r, col("E"))
    entries.append({
        "role": ROLE[cell(r, col("D"))], "employee_id": cell(r, col("B")), "territory_key": t,
        "own_target": cell(r, col("F")), "own_sales": cell(r, col("G")),
        "own_retrieval": cell(r, col("H")),
        "territory_sales": tsales.get(t), "territory_retrieval": tretr.get(t),
        "territory_target": ttarget.get(t),
        "national_sales": nat_sales, "national_target": nat_target,
        "national_retrieval": nat_retr,
        "product_knowledge": cell(r, col("T")), "call_report": cell(r, col("U")),
        "customer_coverage": cell(r, col("V")), "new_customer": cell(r, col("W")),
        "years_of_service": cell(r, col("Y")),
    })
res = {x["employee_id"]: x for x in S.calculate_sales_batch(entries, pol_d)}
total = 0.0
for sid, want in EXPECTED.items():
    got = (res[sid].get("final_payout") or 0.0)
    check("payout %s" % sid, got, want)
    total += got
check("total", total, TOTAL, 0.05)
check("national attainment", nat_sales / nat_target, 0.5880, 5e-4)

# Worked example 1: RSM SW2 (KPRL-048)
x = res["KPRL-048"]
check("SW2 sales base", x["commissionable_sales_base"], 63625018.00, 0.01)
check("SW2 eligible", x["eligible_commission"], 395066.46, 0.01)
check("SW2 sales gate", x["sales_gate"], 0.5588, 5e-4)
# Example 2: ASM paid for collecting alone (KPRL-056)
x = res["KPRL-056"]
check("ASM sales gate 0", x["sales_gate"], 0.0, 1e-9)
check("ASM collecting alone eligible", x["eligible_commission"], 56177.30, 0.01)
# Example 3: collection minimum zeroes an RSM (KPRL-046)
x = res["KPRL-046"]
check("SW1 gate", x["sales_gate"], 0.2202, 5e-4)
check("SW1 collection min", x["final_payout"], 0.0, 1e-9)
assert x["winner"] == "collection below minimum", x["winner"]

# Ada the ASM, five quarters (spec B2): old v31 vs new
def ada(att, coll):
    s = 100e6 * att
    e = {"role": "asm", "own_target": 100e6, "own_sales": s, "own_retrieval": s * coll,
         "product_knowledge": .75, "call_report": .75, "customer_coverage": .75,
         "new_customer": .75, "years_of_service": 3}
    return (S.calculate_sales_payout(e, pol_d)["final_payout"],
            S.calculate_sales_payout(e, PolicySnapshot.v31())["final_payout"])
for att, coll, new, old in ((.75, .80, 304550.40, None), (.60, .80, 152275.20, None),
                            (.50, .80, 101516.80, None), (.75, .65, 0.0, None),
                            (1.10, .80, 552758.98, None)):
    check("Ada %s/%s" % (att, coll), ada(att, coll)[0], new, 0.01)
# v31 reference rows from the same table use the 65% starting gate
v31 = PolicySnapshot.v31()
for att, coll, old in ((.75, .80, 228412.80), (.60, .80, 0.0), (.75, .65, 126896.00), (1.10, .80, 552758.98)):
    s = 100e6 * att
    e = {"role": "asm", "own_target": 100e6, "own_sales": s, "own_retrieval": s * coll,
         "product_knowledge": .75, "call_report": .75, "customer_coverage": .75,
         "new_customer": .75, "years_of_service": 3}
    check("Ada v31 %s/%s" % (att, coll), S.calculate_sales_payout(e, v31)["final_payout"], old, 0.01)

# Edge cases (spec A5)
base = {"role": "asm", "own_target": 100e6, "own_sales": 0.0, "own_retrieval": 0.0}
check("zero sales => 0", S.calculate_sales_payout(dict(base, product_knowledge=0, call_report=0,
      customer_coverage=0, new_customer=0), pol_d)["final_payout"], 0.0, 1e-9)
e = dict(base, own_sales=55e6, own_retrieval=55e6 * 0.70, product_knowledge=0, call_report=0,
         customer_coverage=0, new_customer=0)
r55 = S.calculate_sales_payout(e, pol_d)
check("exactly 55% sales gate", r55["sales_gate"], 0.0, 1e-9)
check("exactly 70% collection gate", r55["retrieval_gate"], 0.0, 1e-9)
check("exactly 100% cap stays 2M", S.calculate_sales_payout(dict(e, own_sales=100e6, own_retrieval=100e6),
      pol_d)["cap"], 2000000.0, 1e-9)
check(">100% cap 5M", S.calculate_sales_payout(dict(e, own_sales=101e6, own_retrieval=101e6),
      pol_d)["cap"], 5000000.0, 1e-9)
# ineligible: pays 0, keeps unspent, still counts for the territory
ents = [dict(x, eligible=(x["employee_id"] != "KPRL-054")) for x in entries]
res2 = {x["employee_id"]: x for x in S.calculate_sales_batch(ents, pol_d)}
check("ineligible pays 0", res2["KPRL-054"]["final_payout"], 0.0, 1e-9)
check("ineligible unspent", res2["KPRL-054"]["unspent"], 182332.42, 0.01)
assert res2["KPRL-054"]["winner"] == "not eligible"
check("nobody else changes", res2["KPRL-048"]["final_payout"], 469746.66, 0.01)
# RSM+ASM refused under option D
assert S.calculate_sales_payout(dict(e, role="rsm_asm"), pol_d)["final_payout"] is None
# setting is data, not code: lowering the minimum collection pays Wuam
r = S.calculate_sales_batch(entries, PolicySnapshot(**dict(OPT_D, min_collection_for_any_bonus=0.60)))
check("config change moves result", {x["employee_id"]: x for x in r}["KPRL-046"]["final_payout"] > 0, True, 0)

# National roles (spec A1 / S3 / S6 / S8): GM 9%, NSM 8%, Head Tech (NTSM) 5%
# of NATIONAL sales and collections, each pot behind its own gate.
nat = {"own_target": 0, "own_sales": 0, "own_retrieval": 0, "national_sales": 534187947.01,
       "national_retrieval": 391281206.87, "national_target": 908500000,
       "product_knowledge": 0.8, "call_report": 0.8, "customer_coverage": 0.9,
       "new_customer": 0.67, "years_of_service": 8}
gm = S.calculate_sales_payout(dict(nat, role="gm"), pol_d)
check("GM collection pot", gm["retrieval_commission"], 211291.85, 0.01)
check("GM eligible = M*P + N*Q", gm["eligible_commission"], 183864.07, 0.01)
check("GM payout (spec A3)", gm["final_payout"], 218595.26, 0.01)
ht = S.calculate_sales_payout(dict(nat, role="headtech"), pol_d)
check("Head Tech sales pot = national x 5% x 0.4%", ht["sales_commission"], 534187947.01 * 0.05 * 0.004, 0.01)
check("Head Tech collection pot = national x 5% x 0.6%", ht["retrieval_commission"], 391281206.87 * 0.05 * 0.006, 0.01)
check("Head Tech eligible", ht["eligible_commission"],
      ht["sales_gate"] * ht["sales_commission"] + ht["retrieval_gate"] * ht["retrieval_commission"], 0.01)
# national sales under the 50% gate start: sales pot pays nothing, the
# collection pot still pays (the retrievals must never be dropped).
low = dict(nat, national_sales=400e6, national_retrieval=360e6)
for role in ("gm", "nsm", "headtech"):
    r = S.calculate_sales_payout(dict(low, role=role), pol_d)
    check("%s sales gate 0 below 50%%" % role, r["sales_gate"], 0.0, 1e-9)
    check("%s still paid on collections" % role, r["eligible_commission"], r["retrieval_commission"], 0.01)
    check("%s payout > 0" % role, r["final_payout"] > 0, True, 0)
# a Control Panel without the rule-set setting runs the approved rules, not v31
check("missing setting -> approved rules",
      PolicySnapshot.from_mapping({}).sales_rule_set == "option_d", True, 0)
check("default policy = approved rules", PolicySnapshot().sales_rule_set == "option_d"
      and PolicySnapshot().retrieval_leg == "separate_after_floor", True, 0)
check("default policy at the 0.6% workbook rate pays Q3 total 1,510,719.64",
      sum(x["final_payout"] or 0 for x in S.calculate_sales_batch(entries, PolicySnapshot(retrieval_commission_rate=0.006))), 1510719.64, 0.05)

if FAILS:
    print("FAILURES: %d" % len(FAILS))
    raise SystemExit(1)
print("OPTION D PARITY PASSED")
