from odoo import models, fields, api
from odoo.exceptions import ValidationError


class KprlTerritoryEngine(models.Model):
    _name = 'kprl.territory.engine'
    _description = 'KPRL Territory Engine'
    _rec_name = 'period_id'

    period_id = fields.Many2one(
        'kprl.bonus.period',
        string='Period',
        required=True
    )

    @api.constrains('period_id')
    def _check_one_engine_per_period(self):
        """The Bonus Engine and reports read one Sales Engine per period
        (search limit=1), and the workbook has one SALES ENGINE per quarter."""
        for rec in self:
            if rec.period_id and self.search_count([
                    ('period_id', '=', rec.period_id.id),
                    ('id', '!=', rec.id)]):
                raise ValidationError(
                    'A Sales Engine already exists for %s. Open the existing one '
                    'instead of creating another.' % rec.period_id.display_name)

    national_actual_sales = fields.Float(
        string='National Actual Sales',
        compute='_compute_engine_totals',
        store=True
    )

    national_actual_retrivals = fields.Float(
        string='National Actual Retrivals',
        compute='_compute_engine_totals',
        store=True
    )

    national_sales_target = fields.Float(
        string='National Sales Target',
        compute='_compute_engine_totals',
        store=True
    )

    sales_commission_rate = fields.Float(
        string='Sales Commission Rate',
        default=0.40,
        help='Percent (0.40 = 0.40%, workbook CONTROL PANEL B24). Taken from the '
             "period's Control Panel parameters when the period is chosen."
    )

    total_sales_attain = fields.Float(
        string='Total Sales Attain'
    )

    total_retrival_rate = fields.Float(
        string='Total Retrival Rate'
    )

    total_sales_gate = fields.Float(
        string='Total Sales Gate'
    )

    total_retrival_gate = fields.Float(
        string='Total Retrival Gate'
    )

    total_eff_pool_share = fields.Float(
        string='Total Eff Pool Share'
    )

    total_commission_sales = fields.Float(
        string='Total Commission Sales',
        compute='_compute_engine_totals',
        store=True
    )

    total_commission_retrival = fields.Float(
        string='Total Commission Retrival',
        compute='_compute_engine_totals',
        store=True
    )

    total_prod_know = fields.Float(
        string='Total Prod Know'
    )

    total_call_rep = fields.Float(
        string='Total Call Rep'
    )

    total_coverage = fields.Float(
        string='Total Coverage'
    )

    total_new_cust = fields.Float(
        string='Total New Cust'
    )

    total_kpi_mult = fields.Float(
        string='Total KPI Mult'
    )

    total_yrs = fields.Float(
        string='Total Yrs'
    )

    total_tenure_mult = fields.Float(
        string='Total Tenure Mult'
    )


    total_sub_base = fields.Float(
        string='Total Sub-base (Helper)'
    )

    total_accel_factor = fields.Float(
        string='Total Accel Factor'
    )

    total_pk_effective = fields.Float(
        string='Total PK (Effective)'
    )

    total_rsm_territory_key = fields.Float(
        string='Total RSM Territory Key'
    )

    total_sales_floor = fields.Float(
        string='Total Sales Floor'
    )

    total_min_sales = fields.Float(
        string='Total Min Sales'
    )

    total_retrival_floor = fields.Float(
        string='Total Retrival Floor'
    )

    total_min_retrival = fields.Float(
        string='Total Min Retrival'
    )

    total_own_target = fields.Float(
        string='Total Own Target'
    )
    total_territory_retrival = fields.Float(
            string='Total Territory Retrival'
        )

    retrival_commission_rate = fields.Float(
        string='Retrival Commission Rate',
        default=0.60,
        help='Percent (0.60 = 0.60%, workbook CONTROL PANEL B25). Taken from the '
             "period's Control Panel parameters when the period is chosen."
    )

    total_gross_commission = fields.Float(
        string='Total Gross Commission',
        compute='_compute_engine_totals',
        store=True
    )

    total_eligible_commission = fields.Float(
        string='Total Eligible Commission',
        compute='_compute_engine_totals',
        store=True
    )

    total_sales_payout = fields.Float(
        string='TOTAL SALES PAYOUT',
        compute='_compute_engine_totals',
        store=True
    )

    kprl_employee_engine_line_ids = fields.One2many(
        'kprl.territory.engine.lines',
        'territory_engine_id',
        string='Employee Engine Lines'
    )
    sale_territory_config_ids = fields.One2many(
        'sale.territory.config',
        'territory_engine_id',
        string='Sales Territory Configuration',
    )

    @api.depends(
        'kprl_employee_engine_line_ids.own_sales',
        'kprl_employee_engine_line_ids.own_retrival',
        'kprl_employee_engine_line_ids.own_target',
        'kprl_employee_engine_line_ids.gross_commission',
        'kprl_employee_engine_line_ids.eligible_commission',
        'kprl_employee_engine_line_ids.sales_payout',
        'kprl_employee_engine_line_ids.commission_sales',
        'kprl_employee_engine_line_ids.commission_retrival',
    )
    def _compute_engine_totals(self):
        for record in self:
            lines = record.kprl_employee_engine_line_ids

            record.national_actual_sales = sum(lines.mapped('own_sales'))
            record.national_actual_retrivals = sum(lines.mapped('own_retrival'))
            record.national_sales_target = sum(lines.mapped('own_target'))
            record.total_gross_commission = sum(
                lines.mapped('gross_commission')
            )
            record.total_eligible_commission = sum(
                lines.mapped('eligible_commission')
            )
            record.total_sales_payout = sum(
                lines.mapped('sales_payout')
            )
            record.total_commission_sales = sum(
                lines.mapped('commission_sales')
            )
            record.total_commission_retrival = sum(
                lines.mapped('commission_retrival')
            )
    missing_role_shares = fields.Boolean(compute='_compute_missing_config')
    missing_territory_config = fields.Boolean(compute='_compute_missing_config')
    missing_performance = fields.Boolean(compute='_compute_missing_config')
    has_missing_config = fields.Boolean(compute='_compute_missing_config')

    @api.depends('period_id', 'kprl_role_share_line_ids',
                 'sale_territory_config_ids',
                 'kprl_employee_engine_line_ids.territory_id',
                 'kprl_employee_engine_line_ids.own_target')
    def _compute_missing_config(self):
        Perf = self.env['kprl.performance.input']
        for rec in self:
            lines = rec.kprl_employee_engine_line_ids
            terr = lines.mapped('territory_id')
            configured = rec.sale_territory_config_ids.mapped('territory_id')
            rec.missing_role_shares = not rec.kprl_role_share_line_ids
            rec.missing_territory_config = bool(terr - configured)
            rec.missing_performance = bool(rec.period_id) and not (
                Perf.search_count([('period_id', '=', rec.period_id.id)]))
            rec.has_missing_config = (rec.missing_role_shares
                                      or rec.missing_territory_config
                                      or rec.missing_performance)

    @api.onchange('period_id')
    def _onchange_period_rates(self):
        params = self.period_id.parameter_ids[:1] if self.period_id else False
        if params:
            self.sales_commission_rate = params.sales_commission_rate
            self.retrival_commission_rate = params.retrieval_commission_rate

    def action_load_role_shares(self):
        """Create the workbook role shares (CONTROL PANEL B26-B31) for this
        engine's period where missing. RSM+ASM = (RSM+ASM share) x dual factor."""
        self.ensure_one()
        Role = self.env['kprl.role.parameter']
        defaults = {'gm': 0.09, 'nsm': 0.08, 'headtech': 0.05,
                    'rsm': 0.22, 'asm': 0.56}
        existing = self.kprl_role_share_line_ids.mapped('role_id.role')
        for code, share in defaults.items():
            if code in existing:
                continue
            role = Role.search([('role', '=', code)], limit=1)
            if role:
                self.env['kprl.role.share.lines'].create({
                    'period_id': self.period_id.id,
                    'role_share_line_id': self.id,
                    'role_id': role.id,
                    'share_rate': share,
                    'dual_factor': 0.55,
                })
        return True

    def action_load_territories(self):
        """One configuration row per active territory, with workbook defaults."""
        self.ensure_one()
        have = self.sale_territory_config_ids.mapped('territory_id')
        for terr in self.env['kprl.territory'].search([('is_active', '=', True)]):
            if terr not in have:
                self.env['sale.territory.config'].create({
                    'territory_engine_id': self.id, 'territory_id': terr.id})
        return True

    kprl_role_share_line_ids = fields.One2many(
            'kprl.role.share.lines',
            'role_share_line_id',
            string='Role share Lines'
        )

class KprlRoleShareLine(models.Model):
    _name = 'kprl.role.share.lines'
    _description = 'KPRL Role Share Lines'

    period_id = fields.Many2one(
        'kprl.bonus.period',
        string='Bonus Period',
        required=True,
        ondelete='cascade',
    )

    role_share_line_id = fields.Many2one(
            'kprl.territory.engine',
            string='Bonus Period',
            required=True,
            ondelete='cascade',
        )

    role_id = fields.Many2one(
        'kprl.role.parameter',
        string='Role',
        required=True,
    )

    share_rate = fields.Float(
        string='Share Rate',
        required=True,
    )

    dual_factor = fields.Float(
        string='Dual Factor',
        default=1.0,
    )