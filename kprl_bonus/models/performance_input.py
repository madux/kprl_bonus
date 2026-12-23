from odoo import models, fields, api


class PerformanceInput(models.Model):
    _name = 'kprl.performance.input'
    _description = 'Employee Performance Input'
    _rec_name = 'employee_id'

    period_id = fields.Many2one('kprl.bonus.period', string='Period',
                                required=True)
    employee_id = fields.Many2one('kprl.employee', string='Employee',
                                  required=True)
    department_id = fields.Many2one(related='employee_id.department_id',
                                    string='Department', store=True)
    period_end = fields.Date(related='period_id.date_end', store=True, index=True)
    territory_id = fields.Many2one(related='employee_id.territory_id',
                                   string='Region', store=True, index=True)
    sales_role = fields.Selection(related='employee_id.sales_role',
                                  string='Sales Role', store=True)
    sales_pct = fields.Float(string='Sales %', digits=(5, 2),
                             compute='_compute_sales_pcts')
    retrieval_pct = fields.Float(string='Retrieval %', digits=(5, 2),
                                 compute='_compute_sales_pcts')

    sales_years = fields.Integer(
        string='Sales Years', help='Whole years in sales for THIS period (loyalty boost = +3% per full 3 years). '
        'Under the Option D rules a blank or 0 means no loyalty boost (x1.00); older periods (v31) fall back to the Employee Master tenure.')
    eligible_in_period = fields.Boolean(
        string='Eligible in period?', default=True,
        help='Untick for anyone who has left, or a new hire not yet confirmed. Their sales payout is 0 '
             '(the amount is kept as Unspent); their sales and collections still count for the team.')
    appraisal_score = fields.Float(string='Appraisal Score', digits=(5, 2))
    retain_score = fields.Float(string='Retain Score', digits=(5, 2))
    own_target = fields.Float(string='Own Target', digits='Product Price')
    own_sales = fields.Float(string='Own Sales', digits='Product Price')
    own_revenue = fields.Float(string='Own Revenue', digits='Product Price')
    own_retrievals = fields.Float(string='Own Retrievals', digits='Product Price')
    prod_pct = fields.Float(string='Productivity (%)', digits=(5, 2))
    call_pct = fields.Float(string='Call Rate (%)', digits=(5, 2))
    present_pct = fields.Float(string='Presentation (%)', digits=(5, 2))
    team_pct = fields.Float(string='Behaviour (/25)', digits=(5, 2),
        help='Behavioural score out of 25 (workbook column Behav /25). Drives the behaviour multiplier.')
    potential_assessment_score = fields.Float(string='Potential Assessment', digits=(5, 2),
        help='PMS potential assessment score per employee (raw value as returned by the PMS API).')
    current_assessment_score = fields.Float(string='Current Assessment', digits=(5, 2),
        help='PMS current assessment score per employee (raw value as returned by the PMS API).')
    prod_know = fields.Float(
            string='Prod Know'
        )
    kpi_mult_floor = fields.Float(
                string='Multi Floor',
                default=0.80,
                help='Owned by the Control Panel (one value for all). Legacy per-person copy.'
            )
    kpi_mult_range = fields.Float(
                string='Multi Range', 
                default=0.40
            )
    
    call_rep = fields.Float(
        string='Call Rep'
    )

    coverage = fields.Float(
        string='Coverage'
    )

    new_cust = fields.Float(
        string='New Cust'
    )

    pk_norm = fields.Selection(
        [
            ('on', 'On'),
            ('off', 'Off'),
        ],
        string='Product Knowledge Normalization',
        default='off',
    )
    
    # Sales KPI fields (0-1 scale)
    product_knowledge_score = fields.Float(string='Product Knowledge Score', digits=(5, 2),
                                          help='Sales KPI: Product knowledge (0-1 scale)')
    call_report_compliance = fields.Float(string='Call Report Compliance', digits=(5, 2),
                                         help='Sales KPI: Call report compliance (0-1 scale)')
    customer_coverage_rate = fields.Float(string='Customer Coverage Rate', digits=(5, 2),
                                         help='Sales KPI: Customer coverage rate (0-1 scale)')
    new_customer_acquisition = fields.Float(string='New Customer Acquisition', digits=(5, 2),
                                          help='Sales KPI: New customer acquisition (0-1 scale)')
    
    # Territory data for RSM calculations
    territory_sales = fields.Float(string='Territory Sales', digits='Product Price',
                                   help='Derived from the region team (workbook SUMIF). Legacy; not typed.')
    territory_retrievals = fields.Float(string='Territory Retrievals', digits='Product Price',
                                        help='Total territory retrievals for RSM calculations')
    territory_target = fields.Float(string='Territory Target', digits='Product Price',
                                   help='Territory target for RSM calculations')

    accel_kick_in = fields.Float(
        string='Acceleration Kick-In',
        default=1.0,
        digits=(5, 4),
        help='Sales attainment level at which the accelerated payout cap applies.',
    )

    cap_stretch = fields.Float(
        string='Stretch Cap',
        default=0.0,
        digits=(16, 2),
        help='Maximum sales payout allowed when sales attainment exceeds the acceleration kick-in.',
    )

    cap_indiv_max = fields.Float(
        string='Individual Maximum Cap',
        default=0.0,
        digits=(16, 2),
        help='Maximum individual sales payout before reaching the acceleration kick-in.',
    )

    lead_premium = fields.Float(
        string='Lead Premium',
        default=0.0,
        digits=(16, 2),
        help='Premium applied to the highest ASM sub-base for the RSM role.',
    )
    note = fields.Text(string='Notes')

    def _refresh_dept_kpi(self):
        if self.env.context.get('skip_dept_kpi_refresh'):
            return
        recs = self.filtered('department_id')
        if recs:
            self.env['kprl.dept.kpi.multiplier'].refresh_from_staff(
                recs.mapped('period_id'), recs.mapped('department_id'))

    @api.depends('own_target', 'own_sales', 'own_retrievals')
    def _compute_sales_pcts(self):
        for rec in self:
            rec.sales_pct = (rec.own_sales / rec.own_target * 100.0) if rec.own_target else 0.0
            rec.retrieval_pct = (rec.own_retrievals / rec.own_sales * 100.0) if rec.own_sales else 0.0

    _SALES_FIELDS = {'own_target', 'own_sales', 'own_retrievals', 'prod_know',
                     'call_rep', 'coverage', 'new_cust', 'employee_id', 'period_id'}

    def _auto_refresh_sales(self):
        """Automatic payout: push the new inputs into the period's sales engine
        lines and Territory Payouts (regions with auto-calculate on)."""
        recs = self.filtered(lambda p: p.employee_id.sales_role in ('rsm', 'asm')
                             and p.employee_id.territory_id.auto_compute)
        if not recs:
            return
        Engine = self.env['kprl.territory.engine'].sudo()
        for period in recs.mapped('period_id'):
            engine = Engine.search([('period_id', '=', period.id)], limit=1)
            if not engine:
                continue
            emps = recs.filtered(lambda p: p.period_id == period).mapped('employee_id')
            lines = engine.kprl_employee_engine_line_ids.filtered(
                lambda l: l.employee_id in emps)
            lines.with_context(kprl_auto_refresh=True).action_refresh_inputs()
            engine.with_context(kprl_auto_refresh=True).action_refresh_territory_payouts()

    @api.model_create_multi
    def create(self, vals_list):
        team_terr = self.env.context.get('team_territory_id')
        recs = super().create(vals_list)
        if team_terr:
            # Added from a region's Team Sheet: the person joins that region.
            for rec in recs:
                emp = rec.employee_id.sudo()
                vals = {}
                if emp.territory_id.id != team_terr:
                    vals['territory_id'] = team_terr
                if not emp.is_sales:
                    vals['is_sales'] = True
                if not emp.sales_role or emp.sales_role == 'none':
                    vals['sales_role'] = 'asm'
                if vals:
                    emp.write(vals)
        recs._refresh_dept_kpi()
        recs._auto_refresh_sales()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if {'appraisal_score', 'employee_id', 'period_id'} & set(vals):
            self._refresh_dept_kpi()
        if self._SALES_FIELDS & set(vals):
            self._auto_refresh_sales()
        return res

    _sql_constraints = [
        ('employee_period_unique', 'UNIQUE(employee_id, period_id)',
         'An employee can only have one performance record per period!'),
    ]
