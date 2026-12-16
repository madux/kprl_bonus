"""READ-ONLY diagnostic: why do region / staff figures differ from the Q3 source?

    $env:KPRL_PERIOD = "Q3-2026"
    Get-Content "custom\\kprl\\kprl_bonus\\tools\\diag_q3_regions.py" -Raw | & "..\\python\\python.exe" odoo-bin shell -c odoo.conf -d kachelan

Changes nothing (no write, no commit). Prints, per sales person: master data
(role, region, pool, track, active), Performance Input, and the Sales Engine
line; then per region the figures the payout screen uses; then the national
leadership lines.
"""
import os

PERIOD_NAME = os.environ.get("KPRL_PERIOD", "Q3-2026").strip()
f = lambda v: "{:,.0f}".format(v or 0.0)  # noqa: E731


def main():
    period = env["kprl.bonus.period"].search([("name", "=", PERIOD_NAME)], limit=1)  # noqa: F821
    if not period:
        print("period not found")
        return
    engine = env["kprl.territory.engine"].search([("period_id", "=", period.id)], limit=1)  # noqa: F821
    Emp = env["kprl.employee"].with_context(active_test=False)  # noqa: F821
    print("period %s | engine: %s | national target %s | national sales %s | total payout %s" % (
        period.name, bool(engine), f(period.national_sales_target),
        f(engine.national_actual_sales) if engine else "-",
        f(engine.total_sales_payout) if engine else "-"))

    if engine:
        els = engine.kprl_employee_engine_line_ids
        per_emp = {}
        for l in els:
            per_emp.setdefault(l.employee_id.id, []).append(l)
        dups = {k: v for k, v in per_emp.items() if len(v) > 1}
        print("engine lines: %d (%d employees), sum own_sales %s, stored national sales %s" % (
            len(els), len(per_emp), f(sum(els.mapped("own_sales"))), f(engine.national_actual_sales)))
        for k, v in dups.items():
            print("  DUPLICATE lines for %s: %d" % (v[0].employee_id.name, len(v)))
        for l in els.filtered(lambda x: (x.own_sales or 0) > 0 and not x.employee_id):
            print("  line without employee but with sales:", f(l.own_sales))
    print("\n== SALES PEOPLE (master / input / engine line)")
    emps = Emp.search([("sales_role", "not in", ("none", False))], order="territory_id, sales_role, name")
    lines = {l.employee_id.id: l for l in (engine.kprl_employee_engine_line_ids if engine else [])}
    for e in emps:
        p = env["kprl.performance.input"].search(  # noqa: F821
            [("employee_id", "=", e.id), ("period_id", "=", period.id)], limit=1)
        l = lines.get(e.id)
        print("- %-30s role=%-8s terr=%-22s pool=%-5s track=%-5s status=%-8s is_active=%s active=%s" % (
            e.name, e.sales_role, e.territory_id.name or "(none)", e.pool_type, e.track,
            e.status, e.is_active, e.active))
        print("    input : target %s sales %s retr %s" % (
            f(p.own_target), f(p.own_sales), f(p.own_retrievals)) if p else "    input : (none)")
        print("    engine: " + ("territory=%s role=%s target %s sales %s attain %.1f%% gate %.2f payout %s" % (
            l.territory_id.name or "(none)", l.sales_role, f(l.own_target), f(l.own_sales),
            (l.sales_attain or 0) * 100, l.sales_gate or 0, f(l.sales_payout)) if l else "(NO ENGINE LINE)"))

    print("\n== REGIONS (what Territory Payout screen / export use)")
    for t in env["kprl.territory"].search([]):  # noqa: F821
        po = env["kprl.territory.payout"].search(  # noqa: F821
            [("territory_id", "=", t.id), ("period_id", "=", period.id)], limit=1)
        if t.is_walkin:
            print("- %-26s WALK-IN sales %s retr %s" % (t.name, f(po.territory_sales), f(po.territory_retrival)))
            continue
        fig = t._sheet_figures(period)
        print("- %-26s source=%-4s target %s sales %s cash %s | payout row: eff target %s attain %.1f%% payable %s" % (
            t.name, t.target_source, f(fig["target"]), f(fig["sales"]), f(fig["cash"]),
            f(po.effective_target), po.achievement_pct or 0, f(po.commission_payable)))
        for w in fig["warnings"]:
            print("    WARNING:", w)

    print("\n== NATIONAL LEADERSHIP (GM / NSM / Head Tech)")
    for e in Emp.search([("sales_role", "in", ("gm", "nsm", "headtech"))]):
        l = lines.get(e.id)
        print("- %-28s role=%-8s pool=%-5s track=%-5s grade=%s | %s" % (
            e.name, e.sales_role, e.pool_type, e.track, e.grade_id.name,
            "payout %s (attain %.1f%%, gate %.2f)" % (f(l.sales_payout), (l.sales_attain or 0) * 100, l.sales_gate or 0)
            if l else "NO ENGINE LINE"))
    gm_like = Emp.search([("grade_id.name", "ilike", "senior management"), ("sales_role", "in", ("none", False))])
    if gm_like:
        print("  senior-management staff WITHOUT a sales role (check if GM/NSM): %s" % ", ".join(gm_like.mapped("name")))
    print("\n== SECTION L (Control Panel) - stored vs fresh")
    from odoo.addons.kprl_bonus.models.compensation.multipliers import company_gmp_factor  # noqa
    for p in env["kprl.bonus.parameter"].search([("period_id", "=", period.id)]):  # noqa: F821
        fresh = company_gmp_factor(p.l3_gmp_compliance_status or "clean",
                                   p.g_company_gmp_self_reported, p.g_gmp_self_report_relief or 0.5)
        print("  pool method=%s status=%r | GMP gate stored %.4f fresh %.4f | profitability %.4f | base pool %s | funded stored %s fresh %s" % (
            p.l1_pool_funding_method, p.l3_gmp_compliance_status, p.gmp_gate_factor, fresh,
            p.profitability_gate_factor, f(p.base_bonus_pool), f(p.funded_pool_after_both_gate),
            f(p.base_bonus_pool * p.profitability_gate_factor * fresh)))
        print("  scores: revenue %.4f gmp %.4f people %.4f | scorecard total %.4f" % (
            p.l_score_rev_score, p.l_score_gmp_score, p.l_score_people_score, p.company_scorecard_total))
    print("\nREAD-ONLY: nothing was changed.")


main()
