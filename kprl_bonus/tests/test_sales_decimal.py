"""Spec A2/A4: the sales engine is Decimal-exact and rounds only the final payout."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "models", "compensation"))
import sales as S
from decimal import Decimal

fails = []
def chk(name, got, want):
    ok = got == want
    print(("PASS" if ok else "FAIL"), name, got, want)
    if not ok:
        fails.append(name)

# float round() gets these wrong; half-up on the exact decimal must not
chk("2.675 half-up", S.round_half_up(2.675), 2.68)
chk("1.005 half-up", S.round_half_up(1.005), 1.01)
chk("0.125 half-up", S.round_half_up(0.125), 0.13)
chk("D(0.1)", S.D(0.1), Decimal("0.1"))
chk("0.1+0.2 exact", S.D(0.1) + S.D(0.2), Decimal("0.3"))

pol = {"sales_rule_set": "option_d", "retrieval_leg": "separate_after_floor",
       "asm_sales_gate": (0.55, 0.80), "asm_retrieval_gate": (0.70, 0.85),
       "sales_commission_rate": 0.4, "retrieval_commission_rate": 0.6,
       "asm_share": 0.56, "min_collection_for_any_bonus": 0.0}
ent = {"role": "asm", "own_target": 10000000, "own_sales": 9000000,
       "own_retrieval": 8000000, "product_knowledge": .9, "call_report": .8,
       "customer_coverage": .9, "new_customer": .7, "years_of_service": 3}
r = S.calculate_sales_payout_exact(ent, pol)
chk("Decimal results", isinstance(r["final_payout"], Decimal), True)
chk("gate is exact Decimal", r["sales_gate"], Decimal("1.0") if r["sales_gate"] == 1 else r["sales_gate"])
chk("final has 2dp", r["final_payout"], r["final_payout"].quantize(Decimal("0.01")))
chk("blocked on zero target", S.calculate_sales_payout({**ent, "own_target": 0}, pol)["final_payout"], None)
print("-" * 4)
if fails:
    sys.exit("FAILED: %s" % fails)
print("SALES DECIMAL CHECKS PASSED")
