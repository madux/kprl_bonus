from odoo import models, fields, api


class TerritoryPayout(models.Model):
    """Workbook DASHBOARD territory table + the RSM / ASM payouts of the
    SALES ENGINE. Rows are created and refreshed automatically from the
    engine lines (see `_refresh_for`); nothing is typed here."""
    _name = 'kprl.territory.payout'
    _description = 'Territory Payout'
    _rec_name = 'territory_id'
    _order = 'period_id desc, territory_id'

    territory_id = fields.Many2one('kprl.territory', string='Territory',
                                   required=True, ondelete='cascade')
    period_id = fields.Many2one('kprl.bonus.period', string='Period',
                                required=True, ondelete='cascade')
    engine_id = fields.Many2one('kprl.territory.engine', string='Sales Engine',
                                ondelete='set null', readonly=True)
    rsm_id = fields.Many2one('kprl.employee', string='RSM', readonly=True)
    rsm_target = fields.Float(string='RSM Target', digits='Product Price',
                              readonly=True)
    team_target = fields.Float(string='Team Targets', digits='Product Price',
                               readonly=True)
    target_source = fields.Selection(
        [('rsm', 'RSM'), ('team', 'Team')], string='Source', readonly=True)
    effective_target = fields.Float(string='Effective Target',
                                    digits='Product Price', readonly=True)
    territory_sales = fields.Float(string='Territory Sales',
                                   digits='Product Price', readonly=True)
    territory_retrival = fields.Float(string='Territory Retrieval',
                                      digits='Product Price', readonly=True)
    achievement_pct = fields.Float(string='Achievement (%)', digits=(5, 2),
                                   readonly=True)
    rsm_payout = fields.Float(string='RSM Payout', digits='Product Price',
                              readonly=True)
    asm_payout = fields.Float(string='ASM Payouts', digits='Product Price',
                              readonly=True)
    commission_payable = fields.Float(string='Commission Payable',
                                      digits='Product Price', readonly=True)
    gate_status = fields.Selection(
        [('pass', 'PASS'), ('review', 'REVIEW'), ('nodata', 'NO DATA')],
        string='Gate Status', readonly=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('computed', 'Computed'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
    ], string='Status', default='draft')
    line_ids = fields.One2many('kprl.territory.payout.line', 'payout_id',
                               string='RSM / ASM Payouts', readonly=True)

    _sql_constraints = [
        ('territory_period_unique', 'UNIQUE(territory_id, period_id)',
         'A territory can only have one payout per period!'),
    ]

    # ── workflow (the only manual step) ────────────────────────
    def action_approve(self):
        self.filtered(lambda p: p.state in ('draft', 'computed')).write(
            {'state': 'approved'})

    def action_mark_paid(self):
        self.filtered(lambda p: p.state == 'approved').write({'state': 'paid'})

    def action_reset(self):
        self.filtered(lambda p: p.state != 'paid').write({'state': 'computed'})

    # ── automatic computation from engine lines ────────────────
    @api.model
    def _refresh_for(self, engine, territory):
        """Upsert the payout row of (territory, engine period) from the engine
        lines. Mirrors DASHBOARD H18:N22 and the SALES ENGINE payout column."""
        self = self.sudo()
        lines = engine.kprl_employee_engine_line_ids.filtered(
            lambda l: l.territory_id == territory and l.employee_id)
        if not lines:
            return False
        rsm_lines = lines.filtered(lambda l: l.sales_role in ('rsm', 'rsm_asm'))
        asm_lines = lines.filtered(lambda l: l.sales_role == 'asm')
        rsm = rsm_lines[:1]
        rsm_target = rsm.own_target if rsm else 0.0
        team_target = sum(lines.mapped('own_target'))
        source = territory.target_source or 'team'
        effective = rsm_target if source == 'rsm' else team_target
        sales = sum(lines.mapped('own_sales'))
        retr = sum(lines.mapped('own_retrival'))
        perf = territory._performance_for(engine.period_id)
        if perf:
            # Regional report figures (Target / Sales / Cash Collection) win.
            effective = perf.target or 0.0
            sales = perf.sales or 0.0
            retr = perf.cash_collection or 0.0
        attain = (sales / effective * 100.0) if effective else 0.0
        rsm_pay = sum(rsm_lines.mapped('sales_payout'))
        asm_pay = sum(asm_lines.mapped('sales_payout'))
        gate = rsm[:1].sales_gate if rsm else 0.0
        if not effective or not sales:
            status = 'nodata'
        elif gate >= 1.0:
            status = 'pass'
        else:
            status = 'review'
        vals = {
            'engine_id': engine.id,
            'rsm_id': rsm.employee_id.id if rsm else False,
            'rsm_target': rsm_target,
            'team_target': team_target,
            'target_source': source,
            'effective_target': effective,
            'territory_sales': sales,
            'territory_retrival': retr,
            'achievement_pct': attain,
            'rsm_payout': rsm_pay,
            'asm_payout': asm_pay,
            'commission_payable': sum(lines.mapped('sales_payout')),
            'gate_status': status,
        }
        rec = self.search([('territory_id', '=', territory.id),
                           ('period_id', '=', engine.period_id.id)], limit=1)
        if rec:
            if rec.state in ('approved', 'paid'):
                return rec
            rec.write(vals)
            if rec.state == 'draft':
                rec.state = 'computed'
        else:
            vals.update({'territory_id': territory.id,
                         'period_id': engine.period_id.id,
                         'state': 'computed'})
            rec = self.create(vals)
        rec.line_ids.unlink()
        order = {'rsm': 0, 'rsm_asm': 0, 'asm': 1}
        for ln in lines.sorted(lambda l: (order.get(l.sales_role, 2), l.id)):
            self.env['kprl.territory.payout.line'].create({
                'payout_id': rec.id,
                'employee_id': ln.employee_id.id,
                'role': ln.sales_role,
                'own_target': ln.own_target,
                'own_sales': ln.own_sales,
                'attainment_pct': (ln.sales_attain or 0.0) * 100.0,
                'sales_gate': ln.sales_gate,
                'commission': ln.sales_payout,
            })
        return rec


class TerritoryPayoutLine(models.Model):
    _name = 'kprl.territory.payout.line'
    _description = 'Territory Payout - RSM / ASM breakdown'
    _order = 'id'

    payout_id = fields.Many2one('kprl.territory.payout', required=True,
                                ondelete='cascade', index=True)
    employee_id = fields.Many2one('kprl.employee', string='Staff')
    role = fields.Selection([
        ('gm', 'GM'), ('nsm', 'NSM'), ('headtech', 'Head Tech'),
        ('rsm', 'RSM'), ('asm', 'ASM'), ('rsm_asm', 'RSM + ASM')],
        string='Role')
    own_target = fields.Float(digits='Product Price')
    own_sales = fields.Float(digits='Product Price')
    attainment_pct = fields.Float(string='Attainment (%)', digits=(5, 2))
    sales_gate = fields.Float(string='Sales Gate', digits=(5, 2))
    commission = fields.Float(string='Payout', digits='Product Price')
