"""READ-ONLY PASS/FAIL check of the Q3-2026 figures against the Q3 source file.

    $env:KPRL_PERIOD = "Q3-2026"
    Get-Content "custom\\kprl\\kprl_bonus\\tools\\verify_q3.py" -Raw | & "..\\python\\python.exe" odoo-bin shell -c odoo.conf -d kachelan

Changes nothing (no write, no commit). Expected figures are those of
"Q3 TARGET, ACTUAL SALES & RETRIEVALS.xlsx".
"""
import os

PERIOD_NAME = os.environ.get("KPRL_PERIOD", "Q3-2026").strip()
TOL = 1.0  # naira

# region -> (team target, team sales) from the Q3 source file
REGIONS = {
    "NORTH": (274000000, 117291939),
    "SW1": (229500000, 169691222),
    "SW2": (261000000, 168560965),
    "SE/SS": (201000000, 85100751),
}
# production names differ from the short names above
ALIASES = {
    "SW1": ("SOUTH WEST1", "SOUTH WEST 1"),
    "SW2": ("SOUTH WEST 2", "SOUTH WEST2"),
    "SE/SS": ("SOUTH SOUTH & SOUTH EAST",),
}
WALKIN_SALES = 3432420
NATIONAL_TARGET = 965500000
NATIONAL_SALES = 544077297

results = []


def check(label, ok, detail=""):
    results.append(ok)
    print("%-6s %s %s" % ("PASS" if ok else "FAIL", label, ("| " + detail) if detail else ""))


def close(a, b, tol=TOL):
    return abs((a or 0.0) - b) <= tol


def main():
    period = env["kprl.bonus.period"].search([("name", "=", PERIOD_NAME)], limit=1)  # noqa: F821
    if not period:
        print("period %s not found" % PERIOD_NAME)
        return
    engine = env["kprl.territory.engine"].search([("period_id", "=", period.id)], limit=1)  # noqa: F821
    Emp = env["kprl.employee"].with_context(active_test=False)  # noqa: F821
    print("== %s ==" % period.name)

    print("\n-- National figures")
    check("national target set on period", close(period.national_sales_target, NATIONAL_TARGET),
          "%s" % "{:,.0f}".format(period.national_sales_target or 0))
    if not engine:
        check("sales engine exists", False)
        return
    check("national actual sales = source 544,077,297",
          close(engine.national_actual_sales, NATIONAL_SALES),
          "{:,.0f}".format(engine.national_actual_sales or 0))
    lines = engine.kprl_employee_engine_line_ids
    seen, dups = set(), []
    for l in lines:
        if l.employee_id.id in seen:
            dups.append(l.employee_id.name)
        seen.add(l.employee_id.id)
    check("no duplicate engine lines", not dups, ", ".join(dups))

    print("\n-- Regions (team target / sales)")
    for name, (tgt, sales) in REGIONS.items():
        t = env["kprl.territory"].search(  # noqa: F821
            [("name", "in", (name,) + ALIASES.get(name, ()))], limit=1)
        if not t:
            check("region %s exists" % name, False,
                  "territories in this DB: %s" % ", ".join(
                      env["kprl.territory"].search([]).mapped("name")))  # noqa: F821
            continue
        fig = t._sheet_figures(period)
        check("%s target" % name, close(fig["target"], tgt), "{:,.0f}".format(fig["target"] or 0))
        check("%s sales" % name, close(fig["sales"], sales), "{:,.0f}".format(fig["sales"] or 0))
        check("%s has no 'No RSM' warning" % name, not fig["warnings"], "; ".join(fig["warnings"]))
    walk = env["kprl.territory.payout"].search(  # noqa: F821
        [("period_id", "=", period.id), ("territory_id.is_walkin", "=", True)])
    check("walk-in (Office) sales", close(sum(walk.mapped("territory_sales")), WALKIN_SALES))

    print("\n-- Sales team is commission-only (no SKU pool share)")
    sales_emps = Emp.search([("sales_role", "in", ("rsm", "asm", "rsm_asm"))])
    pays = env["kprl.bonus.payout"].search(  # noqa: F821
        [("period_id", "=", period.id), ("employee_id", "in", sales_emps.ids)])
    with_ops = pays.filtered(lambda p: p.has_ops_leg)
    check("no RSM/ASM payout with an operations leg", not with_ops,
          ", ".join(with_ops.mapped("employee_id.name")))
    in_pool = pays.filtered(lambda p: (p.net_payable or 0) != 0)
    check("RSM/ASM have no ops bonus amount", not in_pool,
          ", ".join(in_pool.mapped("employee_id.name")))

    print("\n-- National leadership")
    nat = Emp.search([("sales_role", "in", ("gm", "nsm"))])
    by_emp = {l.employee_id.id: l for l in lines}
    for e in nat:
        l = by_emp.get(e.id)
        check("%s (%s) has an engine line" % (e.name, e.sales_role), bool(l))
        if l:
            check("%s attainment = national %.1f%%" % (e.name, 100.0 * NATIONAL_SALES / NATIONAL_TARGET),
                  close((l.sales_attain or 0) * 100, 100.0 * NATIONAL_SALES / NATIONAL_TARGET, 0.1),
                  "%.2f%%" % ((l.sales_attain or 0) * 100))
    ht = Emp.search([("sales_role", "=", "headtech"), ("active", "=", True)])
    check("no active Head Tech placeholder (none exists in Q3)", not ht, ", ".join(ht.mapped("name")))
    ht_lines = lines.filtered(lambda l: l.employee_id.sales_role == "headtech")
    check("no Head Tech engine line", not ht_lines)

    print("\n-- Section L / company scorecard")
    for p in env["kprl.bonus.parameter"].search([("period_id", "=", period.id)]):  # noqa: F821
        wsum = (p.l_score_rev_weight + p.l_score_ebitda_weight + p.l_score_gmp_weight
                + p.l_score_people_weight)
        check("scorecard weights sum to 100", close(wsum, 100.0, 0.01), "%.2f" % wsum)
        for lab, v in (("revenue", p.l_score_rev_score), ("gmp", p.l_score_gmp_score),
                       ("people", p.l_score_people_score)):
            check("%s score within 0-100%%" % lab, 0.0 <= (v or 0.0) <= 1.0, "%.2f%%" % ((v or 0) * 100))
        rev_exp = (min(1.0, period.revenue_amount / period.national_sales_target)
                   if period.national_sales_target else 0.0)
        check("revenue score = revenue amount / national sales target", close(p.l_score_rev_score, rev_exp, 0.0001),
              "%.4f vs %.4f" % (p.l_score_rev_score, rev_exp))
        factors = period.dept_kpi_ids.mapped("def_factor")
        gmp_exp = sum(factors) / len(factors) if factors else 0.0
        check("GMP score = mean of dept GMP", close(p.l_score_gmp_score, gmp_exp, 0.0001),
              "%.4f vs %.4f (%d depts)" % (p.l_score_gmp_score, gmp_exp, len(factors)))
        check("People score entered", (p.l_score_people_score or 0) > 0)
        check("GMP gate factor > 0 when status Clean",
              (p.l3_gmp_compliance_status != "clean") or (p.gmp_gate_factor or 0) > 0,
              "%.4f" % (p.gmp_gate_factor or 0))
        check("funded pool > 0", (p.funded_pool_after_both_gate or 0) > 0,
              "{:,.0f}".format(p.funded_pool_after_both_gate or 0))

    bad = results.count(False)
    print("\nSUMMARY: %d checks, %d passed, %d FAILED" % (len(results), len(results) - bad, bad))
    print("READ-ONLY: nothing was changed.")


main()
