"""Golden parity: the pure-Python sales engine vs the v31 workbook SALES ENGINE.

Reads the workbook's own inputs and cached results (cols F-AC, rows 18+)
and requires every computed column to match. Quarter-independent: it proves
the formulas, whatever data is fed in. Run: python tests/test_workbook_sales_engine_parity.py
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


def check(label, got, want, tol=0.01):
    ok = abs(float(got) - float(want)) <= tol
    if not ok:
        FAILS.append(label)
        print("FAIL %s got=%r want=%r" % (label, got, want))
    return ok


wb = xlsx_min.load_workbook(XLSX, data_only=True)
ws = wb["SALES ENGINE"]
dash = wb["DASHBOARD"]
cell = lambda r, c: ws.cell(r, c).value
col = lambda letter: xlsx_min._col_to_index(letter)

nat_sales, nat_retr, nat_target = cell(5, 4), cell(6, 4), cell(7, 4)
eff_target = {dash.cell(r, 8).value: dash.cell(r, 13).value for r in range(19, 23)}
ROLE = {"GM": "gm", "NSM": "nsm", "HeadTech": "headtech", "RSM": "rsm",
        "ASM": "asm", "RSM+ASM": "rsm_asm"}

pol = PolicySnapshot.v31()  # defaults must equal the workbook CONTROL PANEL
rows = []
for r in range(18, 98):
    if not cell(r, col("B")):
        continue
    rows.append(r)
terr_sales, terr_retr = {}, {}
for r in rows:
    t = cell(r, col("E"))
    terr_sales[t] = terr_sales.get(t, 0.0) + (cell(r, col("G")) or 0.0)
    terr_retr[t] = terr_retr.get(t, 0.0) + (cell(r, col("H")) or 0.0)

entries = []
for r in rows:
    t = cell(r, col("E"))
    entries.append({
        "role": ROLE[cell(r, col("D"))], "employee_id": r, "territory_key": t,
        "own_target": cell(r, col("F")), "own_sales": cell(r, col("G")),
        "own_retrieval": cell(r, col("H")),
        "territory_sales": terr_sales.get(t), "territory_retrieval": terr_retr.get(t),
        "territory_target": eff_target.get(t),
        "national_sales": nat_sales, "national_target": nat_target,
        "national_retrieval": nat_retr,
        "product_knowledge": cell(r, col("T")), "call_report": cell(r, col("U")),
        "customer_coverage": cell(r, col("V")), "new_customer": cell(r, col("W")),
        "years_of_service": cell(r, col("Y")),
    })
results = {x["employee_id"]: x for x in S.calculate_sales_batch(entries, pol)}

# The combined RSM+ASM role was scrapped (Option D). The v31 workbook still has
# those rows; the engine refuses them, so only the surviving roles are compared.
for r in rows:
    name = cell(r, col("C"))
    x = results[r]
    if cell(r, col("D")) == "RSM+ASM":
        assert x.get("final_payout") is None and "no longer exists" in x.get("blocked_reason", "")
        continue
    for label, letter, key, tol in (
            ("attain", "K", "sales_attainment", 1e-6), ("retr_rate", "L", "retrieval_rate", 1e-6),
            ("sales_gate", "M", "sales_gate", 1e-6), ("retr_gate", "N", "retrieval_gate", 1e-6),
            ("comm_sales", "P", "sales_commission", 0.01), ("comm_retr", "Q", "retrieval_commission", 0.01),
            ("eligible", "S", "eligible_commission", 0.01), ("kpi", "X", "kpi_multiplier", 1e-6),
            ("tenure", "Z", "tenure_multiplier", 1e-6), ("payout", "AA", "final_payout", 0.01)):
        want = cell(r, col(letter))
        if want in (None, ""):
            continue
        if x.get("final_payout") is None and label in ("kpi", "tenure"):
            continue  # blocked (zero target): engine pays 0 and does not score KPI
        check("%s %s" % (name, label), x.get(key) or 0.0, want, tol)

# property tests: the sales gate is the master gate
for r in rows:
    x = results[r]
    if cell(r, col("D")) == "RSM+ASM":
        continue
    if (x["sales_gate"] or 0.0) == 0.0:
        check("%s gate0 => eligible 0" % cell(r, col("C")), x.get("eligible_commission") or 0.0, 0.0, 1e-9)

print("rows checked: %d" % len(rows))
if FAILS:
    print("FAILURES: %d" % len(FAILS))
    raise SystemExit(1)
print("WORKBOOK SALES ENGINE PARITY PASSED")
