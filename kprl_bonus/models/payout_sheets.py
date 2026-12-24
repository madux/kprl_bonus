"""Shared payout sheet builders.

One source of truth for the staff / territory payout tables, used by the
Excel routes, the consolidated wizard and the PDF printout so every output
carries identical figures.

A "sheet" is a dict: name, title, subtitle_lines, headers, widths, rows,
amount_cols.
"""
from datetime import datetime

TEAM_OPS = 'ops'
TEAM_SALES = 'sales'
TEAM_COMBINED = 'combined'
TEAM_LABELS = {TEAM_OPS: 'Ops', TEAM_SALES: 'Sales', TEAM_COMBINED: 'Combined'}

PAYOUT_SHEET_COLUMNS = [
    ("No", 6), ("Period", 16), ("Staff ID", 14), ("Name", 28),
    ("Department", 20), ("Grade", 22), ("Base Eligible", 16),
    ("Gross Bonus", 16), ("Deferred", 14), ("Bonus after Deferral", 18),
    ("Net Bonus", 16), ("Gov Tax Rate (%)", 14), ("Gov Tax", 14),
    ("Take-Home Pay", 18), ("Sales Payout (Sales Engine)", 20),
    ("Amount to Pay", 18), ("Gross Commission (Sales Engine)", 20),
    ("Status", 12),
]
PAYOUT_SHEET_AMOUNT_COLS = (6, 7, 8, 9, 10, 12, 13, 14, 15, 16)

TERRITORY_SHEET_COLUMNS = [
    ("No", 6), ("Period", 16), ("Region", 24), ("Type", 12), ("RSM", 26),
    ("Region Target", 18), ("Sales", 18), ("Sales Variance (Shortfall)", 20),
    ("Cash Collection (Retrievals)", 20), ("Outstanding Receivables", 20),
    ("Sales % Achieved", 12), ("Retrievals % Achieved", 12),
    ("RSM Payout", 16), ("ASM Payouts", 16), ("Commission Payable", 18),
    ("Gate", 10), ("Status", 12),
]
TERRITORY_SHEET_AMOUNT_COLS = (5, 6, 7, 8, 9, 12, 13, 14)

TERRITORY_DETAIL_COLUMNS = [
    ("No", 6), ("Period", 16), ("Region", 24), ("Role", 12), ("Staff ID", 14),
    ("Name", 28), ("Target (basis)", 18), ("Sales (basis)", 18),
    ("Attainment %", 12), ("Sales Gate", 12), ("Commission Payout", 18),
    ("Own Target", 18), ("Own Sales", 18),
    ("Retrieval Rate", 12), ("Retrieval Gate", 12), ("Own Retrievals", 18),
    ("Commission (Sales)", 18), ("Commission (Retrieval)", 18), ("Amount to Pay", 18),
    ("Decided By", 24), ("Unspent (ineligible)", 18),
]
TERRITORY_DETAIL_AMOUNT_COLS = (10, 11, 12, 15, 16, 17, 18, 20)  # basis columns are text (not additive)

NATIONAL_SHEET_COLUMNS = [
    ("No", 6), ("Period", 16), ("Role", 14), ("Staff ID", 14), ("Name", 28),
    ("National Target", 18), ("National Sales", 18), ("National Retrievals", 18), ("Sales % Achieved", 12),
    ("Retrieval Rate", 12), ("Sales Gate", 10), ("Retrieval Gate", 12),
    ("Pool Share", 10), ("Commission (Sales)", 18), ("Commission (Retrieval)", 18),
    ("Eligible Commission", 18), ("KPI Mult", 10), ("Tenure Mult", 10),
    ("Sales Payout", 18), ("Amount to Pay", 18),
    ("Decided By", 24), ("Unspent (ineligible)", 18), ("Walk-in / Office included", 14),
]
NATIONAL_SHEET_AMOUNT_COLS = (13, 14, 15, 18, 19, 21)


def _money(v):
    return float(v or 0.0)


def _pct(v):
    # non-amount cells are written as text
    return '%.2f%%' % float(v or 0.0)


def _stamp(env):
    return 'Generated %s by %s' % (datetime.now().strftime('%d %B %Y %H:%M'), env.user.name)


def staff_payout_sheet(env, period, domain=None, name='Ops - Staff Payouts'):
    """Staff Payouts (the Ops leg), every payout of the quarter - no limit."""
    Payout = env['kprl.bonus.payout']
    payouts = Payout.search(list(domain or []) + [('period_id', '=', period.id)],
                            order='period_id, employee_id')
    return _staff_sheet_from(env, payouts, period.name or 'N/A', name)


def _staff_sheet_from(env, payouts, periods, name='Ops - Staff Payouts'):
    states = dict(env['kprl.bonus.payout']._fields['state']._description_selection(env))
    rows = []
    for seq, po in enumerate(payouts, start=1):
        emp = po.employee_id
        rows.append([
            seq, po.period_id.name or '', emp.staff_id or '', emp.name or '',
            po.department_id.name or '', po.grade_id.name or '',
            _money(po.base_eligible), _money(po.gross_payable),
            _money(po.deferred_amount), _money(po.net_immediate),
            _money(po.net_payable), _money(po.gov_tax_rate),
            _money(po.gov_tax_amount), _money(po.take_home_pay),
            _money(po.sales_payout), _money(po.amount_to_pay),
            _money(po.gross_commission), states.get(po.state, po.state or ''),
        ])
    return {
        'name': name,
        'title': 'KPRL Staff Payouts',
        'subtitle_lines': ['Period(s): %s - %s staff' % (periods, len(rows)), _stamp(env)],
        'headers': [n for n, _w in PAYOUT_SHEET_COLUMNS],
        'widths': [w for _n, w in PAYOUT_SHEET_COLUMNS],
        'rows': rows,
        'amount_cols': PAYOUT_SHEET_AMOUNT_COLS,
    }


def staff_payout_sheet_from_records(env, payouts):
    """Variant for the legacy list export (ids / domain / any periods)."""
    periods = ', '.join(sorted(set(payouts.mapped('period_id.name')))) or 'N/A'
    return _staff_sheet_from(env, payouts, periods, 'Bonus Ledger')


def territory_sheets(env, period):
    """Regions, RSM & ASM Payouts and GM / NSM / Head Tech sheets (the Sales team)."""
    Payout = env['kprl.territory.payout']
    payouts = Payout.search([('period_id', '=', period.id)], order='territory_id')
    states = dict(Payout._fields['state']._description_selection(env))
    gates = dict(Payout._fields['gate_status']._description_selection(env))
    stamp = _stamp(env)
    rows = []
    for seq, po in enumerate(payouts, start=1):
        rows.append([
            seq, po.period_id.name or '', po.territory_id.name or '',
            'Walk-in / Office' if po.is_walkin else 'Regional',
            po.rsm_id.name or '',
            _money(po.sheet_target), _money(po.sheet_sales),
            _money(po.sheet_variance), _money(po.sheet_cash),
            _money(po.sheet_outstanding),
            _pct(po.sheet_sales_pct), _pct(po.sheet_retr_pct),
            _money(po.rsm_payout), _money(po.asm_payout),
            _money(po.commission_payable),
            gates.get(po.gate_status, '') if po.gate_status else '',
            states.get(po.state, po.state or ''),
        ])
    # RSM / ASM of every region with their own payout
    role_label = dict(env['kprl.territory.payout.line']._fields['role']._description_selection(env))
    role_order = {'rsm': 0, 'asm': 1}
    detail = []
    n = 0
    for po in payouts:
        for ln in po.line_ids.sorted(lambda l: (role_order.get(l.role, 2), l.id)):
            n += 1
            emp = ln.employee_id
            # RSM is measured on the REGION; ASM on own figures.
            if ln.role == 'rsm':
                basis_target, basis_sales = po.sheet_target, po.sheet_sales
            else:
                basis_target, basis_sales = ln.own_target, ln.own_sales
            detail.append([
                n, po.period_id.name or '', po.territory_id.name or '',
                role_label.get(ln.role, ln.role or ''),
                emp.staff_id or '', emp.name or '',
                '{:,.2f}'.format(_money(basis_target)), '{:,.2f}'.format(_money(basis_sales)),
                _pct(ln.attainment_pct), '%.2f' % float(ln.sales_gate or 0.0),
                _money(ln.commission), _money(ln.own_target), _money(ln.own_sales),
                _pct(ln.retrival_rate_pct), '%.2f' % float(ln.retrival_gate or 0.0),
                _money(ln.own_retrival), _money(ln.commission_sales),
                _money(ln.commission_retrival), _money(ln.commission),
                ln.winner or '', _money(ln.unspent)])
    # GM / NSM / Head Tech: national roles, from the SALES ENGINE rows
    national = []
    engine = env['kprl.territory.engine'].search([('period_id', '=', period.id)], limit=1)
    nat_order = {'gm': 0, 'nsm': 1, 'headtech': 2}
    walkin_roles = engine._walkin_roles() if engine else ()
    nat_label = {'gm': 'GM', 'nsm': 'NSM', 'headtech': 'Head Tech'}
    nat_lines = engine.kprl_employee_engine_line_ids.filtered(
        lambda l: l.employee_id and l.sales_role in nat_order
    ).sorted(lambda l: (nat_order[l.sales_role], l.id)) if engine else []
    for i, ln in enumerate(nat_lines, start=1):
        emp = ln.employee_id
        # The figures THIS person is measured on (walk-in added only if the
        # CEO credited the role on the Control Panel).
        nat_sales, nat_retr, nat_target = engine._national_figures(ln.sales_role)
        national.append([
            i, period.name or '', nat_label[ln.sales_role],
            emp.staff_id or '', emp.name or '',
            '{:,.2f}'.format(_money(nat_target)),
            '{:,.2f}'.format(_money(nat_sales)),
            '{:,.2f}'.format(_money(nat_retr)),
            _pct((ln.sales_attain or 0.0) * 100.0),
            _pct((ln.retrival_rate or 0.0) * 100.0),
            '%.2f' % float(ln.sales_gate or 0.0),
            '%.2f' % float(ln.retrival_gate or 0.0),
            '%.2f%%' % ((ln.eff_pool_share or 0.0) * 100.0),
            _money(ln.commission_sales), _money(ln.commission_retrival),
            _money(ln.eligible_commission),
            '%.4f' % float(ln.kpi_mult or 0.0),
            '%.2f' % float(ln.tenure_mult or 0.0),
            _money(ln.sales_payout), _money(ln.sales_payout),
            ln.winner or '', _money(ln.unspent),
            'Yes' if ln.sales_role in walkin_roles else 'No'])
    national_total = sum(r[18] for r in national)
    regional_total = sum(float(po.commission_payable or 0.0) for po in payouts)
    engine_total = float(engine.total_sales_payout or 0.0) if engine else 0.0
    check_note = 'Check: regions %s + national %s = %s; Sales Engine total %s%s' % (
        '{:,.2f}'.format(regional_total), '{:,.2f}'.format(national_total),
        '{:,.2f}'.format(regional_total + national_total),
        '{:,.2f}'.format(engine_total),
        '' if abs(regional_total + national_total - engine_total) < 1.0
        else '  ** DIFFERENCE - refresh the Sales Engine **')
    pname = period.name or 'N/A'
    return [{
        'name': 'Regions',
        'title': 'KPRL Territory Payouts',
        'subtitle_lines': ['Period: %s - %s region(s)' % (pname, len(rows)), stamp],
        'headers': [h for h, _w in TERRITORY_SHEET_COLUMNS],
        'widths': [w for _h, w in TERRITORY_SHEET_COLUMNS],
        'rows': rows, 'amount_cols': TERRITORY_SHEET_AMOUNT_COLS,
    }, {
        'name': 'RSM & ASM Payouts',
        'title': 'KPRL Territory Payouts - RSM & ASM Detail',
        'subtitle_lines': ['Period: %s - %s staff' % (pname, len(detail)), stamp],
        'headers': [h for h, _w in TERRITORY_DETAIL_COLUMNS],
        'widths': [w for _h, w in TERRITORY_DETAIL_COLUMNS],
        'rows': detail, 'amount_cols': TERRITORY_DETAIL_AMOUNT_COLS,
    }, {
        'name': 'GM, NSM & Head Tech',
        'title': 'KPRL Territory Payouts - National Leadership (GM, NSM, Head Tech)',
        'subtitle_lines': ['Period: %s - %s staff' % (pname, len(national)), check_note],
        'headers': [h for h, _w in NATIONAL_SHEET_COLUMNS],
        'widths': [w for _h, w in NATIONAL_SHEET_COLUMNS],
        'rows': national, 'amount_cols': NATIONAL_SHEET_AMOUNT_COLS,
    }]


def sheets_for_team(env, period, team):
    if team == TEAM_OPS:
        return [staff_payout_sheet(env, period)]
    if team == TEAM_SALES:
        return territory_sheets(env, period)
    return [staff_payout_sheet(env, period)] + territory_sheets(env, period)


def build_workbook(sheets):
    """Sheets -> xlsx bytes (first sheet is the main one)."""
    from odoo.addons.kprl_bonus.tools.xlsx_write import build_ledger_workbook
    first, rest = sheets[0], sheets[1:]
    return build_ledger_workbook(
        first['title'], first['subtitle_lines'], first['headers'], first['widths'],
        [list(r) for r in first['rows']], first['amount_cols'],
        sheet_name=first['name'], extra_sheets=rest)


def sheet_totals(sheet):
    """Column totals for amount columns (used by the PDF total row)."""
    totals = {}
    for idx in sheet['amount_cols']:
        totals[idx] = sum(float(r[idx]) for r in sheet['rows']
                          if idx < len(r) and isinstance(r[idx], (int, float)))
    return totals
