from odoo import models, fields, api


class TerritoryPerformance(models.Model):
    """Regional Target vs Actual Sales vs Retrievals report, one row per
    region and period. Only Target, Sales and Cash Collection are typed; the
    other report columns are formulas."""
    _name = 'kprl.territory.performance'
    _description = 'Territory Quarterly Performance'
    _order = 'period_id desc, territory_id'

    territory_id = fields.Many2one('kprl.territory', string='Region',
                                   required=True, ondelete='cascade', index=True)
    period_id = fields.Many2one('kprl.bonus.period', string='Period',
                                required=True, ondelete='cascade', index=True)
    target = fields.Float(string='Target', digits='Product Price')
    sales = fields.Float(string='Sales', digits='Product Price')
    cash_collection = fields.Float(string='Cash Collection (Retrievals)',
                                   digits='Product Price')
    sales_variance = fields.Float(string='Sales Variance (Shortfall)',
                                  digits='Product Price', compute='_compute_figures',
                                  store=True)
    outstanding_receivables = fields.Float(string='Outstanding Receivables',
                                           digits='Product Price',
                                           compute='_compute_figures', store=True)
    sales_pct = fields.Float(string='Sales % Achieved', digits=(5, 2),
                             compute='_compute_figures', store=True)
    retrieval_pct = fields.Float(string='Retrievals % Achieved', digits=(5, 2),
                                 compute='_compute_figures', store=True)
    people_sales = fields.Float(
        string='Sum of Individual Sales', digits='Product Price',
        compute='_compute_people_sales',
        help='Sales captured in Performance Inputs for staff of this region. '
             'Reconciliation only; the regional Sales above drives the RSM.')
    reconcile_diff = fields.Float(string='Regional - Individual', digits='Product Price',
                                  compute='_compute_people_sales')

    _sql_constraints = [
        ('territory_period_unique', 'UNIQUE(territory_id, period_id)',
         'This region already has a performance row for that period.'),
    ]

    @api.depends('target', 'sales', 'cash_collection')
    def _compute_figures(self):
        for rec in self:
            rec.sales_variance = (rec.target or 0.0) - (rec.sales or 0.0)
            rec.outstanding_receivables = (rec.sales or 0.0) - (rec.cash_collection or 0.0)
            rec.sales_pct = (rec.sales / rec.target * 100.0) if rec.target else 0.0
            rec.retrieval_pct = (rec.cash_collection / rec.sales * 100.0) if rec.sales else 0.0

    @api.depends('territory_id', 'period_id', 'sales')
    def _compute_people_sales(self):
        Perf = self.env['kprl.performance.input']
        for rec in self:
            total = 0.0
            if rec.territory_id and rec.period_id:
                total = sum(Perf.search([
                    ('period_id', '=', rec.period_id.id),
                    ('employee_id.territory_id', '=', rec.territory_id.id),
                    ('employee_id.is_sales', '=', True),
                ]).mapped('own_sales'))
            rec.people_sales = total
            rec.reconcile_diff = (rec.sales or 0.0) - total

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs._refresh_engines()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if {'target', 'sales', 'cash_collection'} & set(vals):
            self._refresh_engines()
        return res

    def _refresh_engines(self):
        """Recompute the sales engines of the affected periods."""
        Engine = self.env['kprl.territory.engine'].sudo()
        for period in self.mapped('period_id'):
            for engine in Engine.search([('period_id', '=', period.id)]):
                engine.kprl_employee_engine_line_ids.invalidate_recordset()
                engine.action_refresh_territory_payouts()

    def action_copy_targets_next(self):
        """Copy this row's Target to the next period (same region)."""
        Period = self.env['kprl.bonus.period']
        for rec in self:
            nxt = Period.search([('date_start', '>', rec.period_id.date_start)],
                                order='date_start', limit=1)
            if not nxt:
                continue
            existing = self.search([('territory_id', '=', rec.territory_id.id),
                                    ('period_id', '=', nxt.id)], limit=1)
            if existing:
                existing.target = rec.target
            else:
                self.create({'territory_id': rec.territory_id.id,
                             'period_id': nxt.id, 'target': rec.target})
        return True
