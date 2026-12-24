"""READ-ONLY check of the national roles (GM / NSM / Head Tech) in every Sales Engine.

    Get-Content "custom\\kprl\\kprl_bonus\\tools\\diag_national_roles.py" -Raw | & "..\\python\\python.exe" odoo-bin shell -c odoo.conf -d DB --no-http

Prints, per period: the rules in use, national totals, who is credited with
walk-in sales, each national row (attainment, gates, both commissions,
eligible, multipliers, payout), the Staff Payout row, and engine total vs the
sum of the lines. Changes nothing.
"""
f = lambda v: "{:,.2f}".format(v or 0.0)
NAT = ("gm", "nsm", "headtech")
Emp = env["kprl.employee"].with_context(active_test=False)
print("== EMPLOYEES with national sales role")
for e in Emp.search([("sales_role", "in", NAT)]):
    print("  %s | %s | role=%s pool=%s track=%s is_sales=%s active=%s terr=%s" % (
        e.staff_id, e.name, e.sales_role, e.pool_type, e.track, e.is_sales, e.active, e.territory_id.name))
for engine in env["kprl.territory.engine"].search([]):
    per = engine.period_id
    p = per.parameter_ids[:1]
    r = engine._rules()
    print("\n==== PERIOD %s (engine %s) | params=%s rule_set=%s retrieval_leg=%s min_coll=%s walkin=%s" % (
        per.name, engine.id, bool(p), p.sales_rule_set if p else None, p.retrieval_leg if p else None,
        p.min_collection_for_any_bonus if p else None, engine._walkin_roles()))
    print("  national: sales %s retr %s target %s (period target %s) attain %.4f retr_rate %.4f | rates s=%s r=%s" % (
        f(engine.national_actual_sales), f(engine.national_actual_retrivals), f(engine.national_sales_target),
        f(per.national_sales_target), engine.total_sales_attain, engine.total_retrival_rate,
        engine.sales_commission_rate, engine.retrival_commission_rate))
    lines = engine.kprl_employee_engine_line_ids
    sl = lines.filtered(lambda l: l.employee_id.sales_role in ("rsm", "asm"))
    perfs = env["kprl.performance.input"].search([("period_id", "=", per.id), ("employee_id.sales_role", "in", ("rsm", "asm"))])
    print("  lines: %d total, %d rsm/asm; sum line own_sales %s own_retr %s | perf inputs(rsm/asm) %d: sales %s retr %s" % (
        len(lines), len(sl), f(sum(sl.mapped("own_sales"))), f(sum(sl.mapped("own_retrival"))),
        len(perfs), f(sum(perfs.mapped("own_sales"))), f(sum(perfs.mapped("own_retrievals")))))
    print("  shares used: %s | share lines: %s" % (engine._sales_shares(),
          [(s.role_id.role, s.share_rate) for s in engine.kprl_role_share_line_ids]))
    if p:
        print("  top gates: sales %s/%s retr %s/%s | caps %s/%s" % (p.h1_top_mgmt_sales_floor, p.b34_top_mgmt_min_sales_attainment,
              p.h4_top_mgmt_retrieval_floor, p.b35_top_mgmt_min_retrieval_rate, p.g_individual_quarterly_cap, p.i4_stretch_individual_cap))
    nat_emps = Emp.search([("sales_role", "in", NAT)])
    for e in nat_emps:
        ls = lines.filtered(lambda l: l.employee_id == e)
        if not ls:
            print("  %-28s NO ENGINE LINE" % e.name); continue
        for l in ls:
            print("  %-28s role_id=%s attain=%.4f retr_rate=%.4f sgate=%.4f rgate=%.4f floors s %.2f/%.2f r %.2f/%.2f share=%.4f" % (
                e.name, l.role_id.role, l.sales_attain, l.retrival_rate, l.sales_gate, l.retrival_gate,
                l.sales_floor, l.min_sales, l.retrival_floor, l.min_retrival, l.eff_pool_share))
            print("  %-28s commS=%s commR=%s gross=%s elig=%s kpi=%.4f tenure=%.4f accel=%.4f years=%s eligible=%s perf=%s unspent=%s winner=%s PAYOUT=%s" % (
                "", f(l.commission_sales), f(l.commission_retrival), f(l.gross_commission), f(l.eligible_commission),
                l.kpi_mult, l.tenure_mult, l.accel_factor, l.sales_years, l.eligible_in_period, f(l.performance_pay), f(l.unspent), l.winner, f(l.sales_payout)))
        bp = env["kprl.bonus.payout"].search([("employee_id", "=", e.id), ("period_id", "=", per.id)], limit=1)
        if bp:
            print("  %-28s STAFF PAYOUT row: state=%s has_sales_leg=%s sales_comm=%s retr_comm=%s sales_payout=%s take_home=%s amount_to_pay=%s" % (
                "", bp.state, bp.has_sales_leg, f(bp.sales_commission), f(bp.retrieval_commission), f(bp.sales_payout), f(bp.take_home_pay), f(bp.amount_to_pay)))
        else:
            print("  %-28s no staff payout row" % "")
    print("  engine total payout %s | sum lines %s" % (f(engine.total_sales_payout), f(sum(lines.mapped("sales_payout")))))
print("\nREAD-ONLY: nothing was changed.")
