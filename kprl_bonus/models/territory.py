from odoo import models, fields, api


class Territory(models.Model):
    """Workbook DASHBOARD "TERRITORY PERFORMANCE": only the territory name,
    the Source selector (Team / RSM) and Active are inputs. RSM, RSM Target,
    Team Targets, Effective Target and Achievement are derived from the
    engine lines (Performance Inputs) of the latest period."""
    _name = 'kprl.territory'
    _description = 'Sales Territory'
    _order = 'name'

    name = fields.Char(string='Territory Name', required=True)
    target_source = fields.Selection(
        [('team', 'Team Targets'), ('rsm', 'RSM Target')],
        string='Source', default='team',
        help='Workbook DASHBOARD L: Eff. Target = RSM Target if Source is RSM, '
             'otherwise the sum of the team members\' own targets.')
    is_active = fields.Boolean(string='Active', default=True)

    payout_ids = fields.One2many('kprl.territory.payout', 'territory_id',
                                 string='Payouts')
    performance_ids = fields.One2many('kprl.territory.performance', 'territory_id',
                                      string='Quarterly Performance')
    latest_payout_id = fields.Many2one('kprl.territory.payout',
                                       compute='_compute_latest')
    latest_line_ids = fields.One2many(related='latest_payout_id.line_ids',
                                      string='RSM / ASM Payouts')
    rsm_id = fields.Many2one('kprl.employee', string='RSM',
                             compute='_compute_latest')
    rsm_target = fields.Float(string='RSM Target', digits='Product Price',
                              compute='_compute_latest')
    team_target = fields.Float(string='Team Targets', digits='Product Price',
                               compute='_compute_latest')
    effective_target = fields.Float(string='Eff. Target', digits='Product Price',
                                    compute='_compute_latest')
    territory_sales = fields.Float(string='Territory Sales',
                                   digits='Product Price',
                                   compute='_compute_latest')
    achieve_pct = fields.Float(string='Achieve %', digits=(5, 2),
                               compute='_compute_latest')
    latest_achievement = fields.Float(string='Achievement', digits=(5, 2),
                                      compute='_compute_latest')
    retrieval_rate = fields.Float(string='Retrieval Rate (%)', digits=(5, 2),
                                  compute='_compute_latest')
    total_commission = fields.Float(string='Total Commission',
                                    digits='Product Price',
                                    compute='_compute_latest')
    rsm_payout = fields.Float(string='RSM Payout', digits='Product Price',
                              compute='_compute_latest')
    asm_payout = fields.Float(string='ASM Payouts', digits='Product Price',
                              compute='_compute_latest')
    total_target = fields.Float(string='Total Target', digits='Product Price',
                                compute='_compute_latest')
    payout_count = fields.Integer(string='Payout Records',
                                  compute='_compute_latest')
    gate_status = fields.Selection(
        [('pass', 'PASS'), ('review', 'REVIEW'), ('nodata', 'NO DATA')],
        string='Gate Status', compute='_compute_latest')
    latest_period = fields.Char(string='Latest Period',
                                compute='_compute_latest')
    asm_count = fields.Integer(string='ASMs', compute='_compute_latest')

    @api.depends('payout_ids', 'payout_ids.commission_payable',
                 'payout_ids.achievement_pct', 'payout_ids.effective_target',
                 'payout_ids.rsm_payout', 'payout_ids.asm_payout',
                 'payout_ids.gate_status')
    def _compute_latest(self):
        for rec in self:
            payouts = rec.payout_ids.sorted(
                lambda p: (p.period_id.date_start or p.period_id.id, p.id))
            latest = payouts[-1:] if payouts else payouts
            rec.latest_payout_id = latest.id if latest else False
            rec.payout_count = len(payouts)
            rec.total_commission = sum(payouts.mapped('commission_payable'))
            rec.total_target = sum(payouts.mapped('effective_target'))
            rec.rsm_id = latest.rsm_id if latest else False
            rec.rsm_target = latest.rsm_target if latest else 0.0
            rec.team_target = latest.team_target if latest else 0.0
            rec.effective_target = latest.effective_target if latest else 0.0
            rec.territory_sales = latest.territory_sales if latest else 0.0
            rec.achieve_pct = latest.achievement_pct if latest else 0.0
            rec.latest_achievement = rec.achieve_pct
            rec.retrieval_rate = (
                latest.territory_retrival / latest.territory_sales * 100.0
                if latest and latest.territory_sales else 0.0)
            rec.rsm_payout = latest.rsm_payout if latest else 0.0
            rec.asm_payout = latest.asm_payout if latest else 0.0
            rec.gate_status = latest.gate_status if latest else 'nodata'
            rec.latest_period = latest.period_id.name if latest else '—'
            rec.asm_count = len(latest.line_ids.filtered(
                lambda l: l.role == 'asm')) if latest else 0

    def _effective_target_for(self, engine):
        """DASHBOARD M for one engine/period: RSM's own target when Source is
        RSM, else the sum of the team's own targets."""
        self.ensure_one()
        perf = self._performance_for(engine.period_id)
        if perf:
            # Regional report figure (Target) wins over the people roll-up.
            return perf.target or 0.0
        lines = engine.kprl_employee_engine_line_ids.filtered(
            lambda l: l.territory_id == self and l.employee_id)
        if self.target_source == 'rsm':
            rsm = lines.filtered(lambda l: l.sales_role in ('rsm', 'rsm_asm'))[:1]
            return rsm.own_target if rsm else 0.0
        return sum(lines.mapped('own_target'))

    def _performance_for(self, period):
        """Regional Target/Sales/Cash row of this period, if entered."""
        self.ensure_one()
        if not period:
            return self.env['kprl.territory.performance']
        return self.performance_ids.filtered(lambda p: p.period_id == period)[:1]

    def action_view_payouts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Payouts - %s' % self.name,
            'res_model': 'kprl.territory.payout',
            'view_mode': 'tree,form',
            'domain': [('territory_id', '=', self.id)],
            'context': {'default_territory_id': self.id},
        }
