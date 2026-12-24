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
        compute='_compute_national_inputs',
        store=True
    )

    national_actual_retrivals = fields.Float(
        string='National Actual Retrivals',
        compute='_compute_national_inputs',
        store=True
    )

    national_sales_target = fields.Float(
        string='National Sales Target',
        compute='_compute_national_inputs',
        store=True
    )

    sales_commission_rate = fields.Float(
        string='Sales Commission Rate',
        default=0.40,
        readonly=True,
        help='Percent (0.40 = 0.40%). Read-only: change it on the period Control Panel '
             "(Sales Commission tab); it is copied here when the engine is rebuilt."
    )

    total_sales_attain = fields.Float(
        string='National Sales Attainment',
        compute='_compute_national_inputs', store=True, digits=(8, 4),
        help='National actual sales / national sales target (SALES ENGINE K for GM/NSM).'
    )

    total_retrival_rate = fields.Float(
        string='National Retrieval Rate',
        compute='_compute_national_inputs', store=True, digits=(8, 4),
        help='National retrievals / national sales (SALES ENGINE L for GM/NSM).'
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
        compute='_compute_payout_totals',
        store=True
    )

    total_commission_retrival = fields.Float(
        string='Total Commission Retrival',
        compute='_compute_payout_totals',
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
        readonly=True,
        help='Percent (0.60 = 0.60%). Read-only: change it on the period Control Panel '
             "(Sales Commission tab); it is copied here when the engine is rebuilt."
    )

    total_gross_commission = fields.Float(
        string='Total Gross Commission',
        compute='_compute_payout_totals',
        store=True
    )

    total_eligible_commission = fields.Float(
        string='Total Eligible Commission',
        compute='_compute_payout_totals',
        store=True
    )

    total_sales_payout = fields.Float(
        string='TOTAL SALES PAYOUT',
        compute='_compute_payout_totals',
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

    walkin_sales = fields.Float(
        string='Walk-in / Office Sales', compute='_compute_national_inputs', store=True,
        help='Sales typed on the walk-in / OFFICE territory payout of this period. Added to the '
             'national figures only of the roles the CEO ticked on the Control Panel.')
    walkin_retrival = fields.Float(
        string='Walk-in / Office Retrievals', compute='_compute_national_inputs', store=True)
    walkin_beneficiaries = fields.Char(
        string='Walk-in Sales Benefit', compute='_compute_walkin_beneficiaries',
        help='Who is credited with the walk-in / OFFICE sales this period (Control Panel, CEO).')

    SALES_ROLES = ('gm', 'nsm', 'headtech', 'rsm', 'asm')
    NATIONAL_ROLES = ('gm', 'nsm', 'headtech')

    # NOTE: the national INPUTS and the payout TOTALS are two separate computes
    # on purpose. As one method they formed a loop (GM/NSM/Head Tech line ->
    # national sales -> payout totals -> every line's payout -> that line's
    # gate), and Odoo then handed a national line its OLD stored gate: one of
    # GM / NSM was left with sales gate 0 and the engine total went stale.
    @api.depends(
        'kprl_employee_engine_line_ids',
        'kprl_employee_engine_line_ids.employee_id',
        'kprl_employee_engine_line_ids.role_id',
        'kprl_employee_engine_line_ids.own_sales',
        'kprl_employee_engine_line_ids.own_retrival',
        'kprl_employee_engine_line_ids.own_target',
        'period_id.national_sales_target',
    )
    def _compute_national_inputs(self):
        """Spec S1: national sales / collections = sum of everyone's own
        figures (every line with a sales role); target = the typed period
        figure. Walk-in / OFFICE figures are kept apart (see _national_figures)."""
        for record in self:
            lines = record.kprl_employee_engine_line_ids.filtered(
                lambda l: l.employee_id and l.role_id.role in self.SALES_ROLES)
            record.national_actual_sales = sum(lines.mapped('own_sales'))
            record.national_actual_retrivals = sum(lines.mapped('own_retrival'))
            walkin = self.env['kprl.territory.payout'].sudo().search([
                ('period_id', '=', record.period_id.id),
                ('territory_id.is_walkin', '=', True)]) if record.period_id else []
            record.walkin_sales = sum(w.territory_sales for w in walkin)
            record.walkin_retrival = sum(w.territory_retrival for w in walkin)
            record.national_sales_target = (
                record.period_id.national_sales_target
                or sum(lines.mapped('own_target')))
            record.total_sales_attain = (
                record.national_actual_sales / record.national_sales_target
                if record.national_sales_target else 0.0)
            record.total_retrival_rate = (
                record.national_actual_retrivals / record.national_actual_sales
                if record.national_actual_sales else 0.0)

    @api.depends(
        'kprl_employee_engine_line_ids',
        'kprl_employee_engine_line_ids.gross_commission',
        'kprl_employee_engine_line_ids.eligible_commission',
        'kprl_employee_engine_line_ids.sales_payout',
        'kprl_employee_engine_line_ids.commission_sales',
        'kprl_employee_engine_line_ids.commission_retrival',
    )
    def _compute_payout_totals(self):
        for record in self:
            lines = record.kprl_employee_engine_line_ids
            record.total_gross_commission = sum(lines.mapped('gross_commission'))
            record.total_eligible_commission = sum(lines.mapped('eligible_commission'))
            record.total_sales_payout = sum(lines.mapped('sales_payout'))
            record.total_commission_sales = sum(lines.mapped('commission_sales'))
            record.total_commission_retrival = sum(lines.mapped('commission_retrival'))

    old_rules_in_use = fields.Boolean(compute='_compute_national_data_warning')
    national_data_warning = fields.Char(compute='_compute_national_data_warning')

    @api.depends('period_id.parameter_ids.sales_rule_set',
                 'period_id.parameter_ids.retrieval_leg',
                 'kprl_employee_engine_line_ids.role_id',
                 'kprl_employee_engine_line_ids.sales_years',
                 'kprl_employee_engine_line_ids.prod_know',
                 'kprl_employee_engine_line_ids.call_rep',
                 'kprl_employee_engine_line_ids.coverage',
                 'kprl_employee_engine_line_ids.new_cust')
    def _compute_national_data_warning(self):
        """Spec S9: missing KPI scores count as zero (KPI multiplier 0.80) and
        0 sales years means no tenure boost. Say so before anyone is paid."""
        for rec in self:
            rules = rec._rules()
            rec.old_rules_in_use = bool(rec.period_id) and not (
                rules.option_d and rules.separate_legs)
            notes = []
            for ln in rec.kprl_employee_engine_line_ids:
                if not ln.employee_id or ln.role_id.role not in self.NATIONAL_ROLES:
                    continue
                missing = []
                if not any(ln._kpi_inputs()):
                    missing.append('no KPI scores (multiplier 0.80)')
                if not ln.sales_years:
                    missing.append('Sales Years is 0 (no tenure boost)')
                if missing:
                    notes.append('%s: %s' % (ln.employee_id.name, ', '.join(missing)))
            rec.national_data_warning = '; '.join(notes) + (
                '. Enter them on Performance Inputs.' if notes else '') or False

    def _walkin_roles(self):
        """National roles the CEO credited with the walk-in / OFFICE sales
        for this period (Control Panel). Default: nobody (spec S1)."""
        self.ensure_one()
        p = self.period_id.parameter_ids[:1] if self.period_id else False
        if not p:
            return ()
        return tuple(r for r, f in (('gm', 'walkin_benefit_gm'), ('nsm', 'walkin_benefit_nsm'),
                                    ('headtech', 'walkin_benefit_headtech')) if p[f])

    def _national_figures(self, role):
        """(sales, retrievals, target) a national role is measured on: the
        national totals, plus the walk-in figures if the CEO ticked the role."""
        self.ensure_one()
        sales = self.national_actual_sales or 0.0
        retr = self.national_actual_retrivals or 0.0
        if role in self._walkin_roles():
            sales += self.walkin_sales or 0.0
            retr += self.walkin_retrival or 0.0
        return sales, retr, self.national_sales_target or 0.0

    @api.depends('period_id.parameter_ids.walkin_benefit_gm',
                 'period_id.parameter_ids.walkin_benefit_nsm',
                 'period_id.parameter_ids.walkin_benefit_headtech')
    def _compute_walkin_beneficiaries(self):
        label = {'gm': 'GM', 'nsm': 'NSM', 'headtech': 'Head Tech (NTSM)'}
        for rec in self:
            roles = rec._walkin_roles()
            rec.walkin_beneficiaries = ', '.join(label[r] for r in roles) or 'Nobody (not added to anyone)'

    show_overrides = fields.Boolean(string='Show Overrides', default=False)

    def action_toggle_overrides(self):
        for rec in self:
            rec.show_overrides = not rec.show_overrides
        return True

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
            # Control Panel is the source; override rows are optional.
            rec.missing_role_shares = not (rec.period_id and rec.period_id.parameter_ids)
            rec.missing_territory_config = False
            rec.missing_performance = bool(rec.period_id) and not (
                Perf.search_count([('period_id', '=', rec.period_id.id)]))
            rec.has_missing_config = (rec.missing_role_shares
                                      or rec.missing_territory_config
                                      or rec.missing_performance)

    @api.onchange('period_id')
    def _onchange_period_rates(self):
        if self.period_id:
            existing = self.search([('period_id', '=', self.period_id.id),
                                    ('id', '!=', self._origin.id)], limit=1)
            if existing:
                return {'warning': {
                    'title': 'Sales Engine already exists',
                    'message': 'A Sales Engine for %s already exists. Do not create '
                               'a new one: go back to the list and open it (any '
                               'button you press here would try to save a duplicate '
                               'and fail).' % self.period_id.display_name}}
        params_period = self.period_id
        params = self.period_id.parameter_ids[:1] if self.period_id else False
        if params:
            self.sales_commission_rate = params.sales_commission_rate
            self.retrival_commission_rate = params.retrieval_commission_rate

    def _control_panel_shares(self):
        """Role pool shares (fractions) from the period's Control Panel
        (Section B). Single source of truth."""
        self.ensure_one()
        p = self.period_id.parameter_ids[:1] if self.period_id else False
        if not p:
            return {}
        return {
            'gm': (p.gm_poolshare_rate or 0.0) / 100.0,
            'nsm': (p.national_sm_pool or 0.0) / 100.0,
            'headtech': (p.head_technical_poolshare or 0.0) / 100.0,
            'rsm': (p.rsm_pool_share or 0.0) / 100.0,
            'asm': (p.asm_pool_share or 0.0) / 100.0,
        }

    def _pk_norm_enabled(self):
        """Workbook PK_Norm (CONTROL PANEL B103): one global switch per period."""
        self.ensure_one()
        if not self.period_id:
            return False
        params = self.period_id.parameter_ids[:1]
        if params and params.pk_normalization_enabled:
            return True
        return bool(self.env['kprl.performance.input'].search_count([
            ('period_id', '=', self.period_id.id), ('pk_norm', '=', 'on')]))

    def _territory_limits(self, territory):
        """Accelerator, caps and lead premium: the period's Control Panel
        (B77, B78, B94-B97) unless the territory row is explicitly overridden."""
        from types import SimpleNamespace
        self.ensure_one()
        row = self.sale_territory_config_ids.filtered(
            lambda c: c.territory_id == territory)[:1]
        if row and row.override:
            return row
        p = self.period_id.parameter_ids[:1] if self.period_id else False
        if not p:
            return row or SimpleNamespace(
                accel_kick_in=1.0, accel_max=1.5, accel_boost=0.5,
                cap_stretch=5000000.0, cap_indiv_max=2000000.0,
                lead_premium=1.2)
        return SimpleNamespace(
            accel_kick_in=(p.i1_accelerator_kick_in or 0.0) / 100.0,
            accel_max=(p.i2_accelerator_ceiling or 0.0) / 100.0,
            accel_boost=(p.i3_accelerator_boost or 0.0) / 100.0,
            cap_stretch=p.i4_stretch_individual_cap or 0.0,
            cap_indiv_max=p.g_individual_quarterly_cap or 0.0,
            lead_premium=p.g_leadership_premium or 0.0)

    def _rules(self):
        """Period Control Panel sales rules (v31 / Option D), as fractions."""
        from types import SimpleNamespace
        self.ensure_one()
        p = self.period_id.parameter_ids[:1] if self.period_id else False
        g = (lambda n, d: getattr(p, n) if p and getattr(p, n, None) not in (None, False) else d)
        # The approved rules (spec, Dec 2026) are the fallback: a period with
        # no setting is never silently run on the old v31 formula.
        opt_d = (g('sales_rule_set', 'option_d') == 'option_d')
        return SimpleNamespace(
            option_d=opt_d,
            own_credit=(p.rsm_own_sales_credit if p and p.rsm_own_sales_credit is not False else 0.5),
            separate_legs=(g('retrieval_leg', 'separate_after_floor') == 'separate_after_floor'),
            leg_floor=(g('retrieval_leg_sales_floor', 0.0) or 0.0) / 100.0,
            min_collection=((p.min_collection_for_any_bonus or 0.0) if p else 70.0) / 100.0,
            round_places=int(g('payout_round_places', 2) if p and p.payout_round_places is not None else 2))

    def _role_gates(self, role):
        """(sales_floor, sales_full, retr_floor, retr_full) fractions for a role,
        read from THIS period's Control Panel (not the global role table), so
        editing a later period never changes an earlier one."""
        self.ensure_one()
        p = self.period_id.parameter_ids[:1] if self.period_id else False
        top, rsm, asm = (
            ('h1_top_mgmt_sales_floor', 'b34_top_mgmt_min_sales_attainment',
             'h4_top_mgmt_retrieval_floor', 'b35_top_mgmt_min_retrieval_rate'),
            ('h2_rsm_sales_floor', 'b36_rsm_min_territory_sales_attainment',
             'h5_rsm_retrieval_floor', 'b37_rsm_min_territory_retrieval_rate'),
            ('h3_asm_sales_floor', 'b38_asm_min_personal_sales_attainment',
             'h6_asm_retrieval_floor', 'b39_asm_min_personal_retrieval_rate'))
        names = {'gm': top, 'nsm': top, 'headtech': top, 'rsm': rsm,
                 'asm': asm}.get(role)
        if p and names:
            return tuple((getattr(p, n) or 0.0) / 100.0 for n in names)
        rp = self.env['kprl.role.parameter'].search([('role', '=', role)], limit=1)
        return (rp.sales_floor, rp.min_sales_attainment, rp.retr_floor, rp.min_retrieval_rate)

    def _sales_shares(self):
        """Role shares: Control Panel values, overridden per role by any Role
        Share line explicitly entered on this engine."""
        self.ensure_one()
        shares = self._control_panel_shares()
        for sl in self.kprl_role_share_line_ids:
            if sl.role_id and sl.role_id.role in shares:
                shares[sl.role_id.role] = sl.share_rate
        return shares

    def action_load_role_shares(self):
        """Create/refresh role share lines from the period's Control Panel
        (CONTROL PANEL B26-B31)."""
        self.ensure_one()
        Role = self.env['kprl.role.parameter']
        shares = self._control_panel_shares()
        existing = self.kprl_role_share_line_ids.mapped('role_id.role')
        for code, share in shares.items():
            if code in existing:
                continue
            role = Role.search([('role', '=', code)], limit=1)
            if role:
                self.env['kprl.role.share.lines'].create({
                    'period_id': self.period_id.id,
                    'role_share_line_id': self.id,
                    'role_id': role.id,
                    'share_rate': share,
                })
        return True

    def action_load_sales_staff(self):
        """One line per sales employee (workbook SALES ENGINE rows): role and
        territory come from the Employee Master; inputs from Performance Inputs."""
        self.ensure_one()
        self._sync_rates()
        Emp = self.env['kprl.employee'].with_context(active_test=False)
        Line = self.env['kprl.territory.engine.lines']
        have = self.kprl_employee_engine_line_ids.mapped('employee_id')
        emps = Emp.search(['|', '|', ('sales_role', '!=', False),
                           ('pool_type', '=', 'SALES'),
                           ('track', 'in', ('sales', 'both'))])
        for emp in emps - have:
            if not emp.sales_role:
                continue
            Line.create({'territory_engine_id': self.id, 'employee_id': emp.id})
        self.kprl_employee_engine_line_ids.action_refresh_inputs()
        self.action_refresh_territory_payouts()
        return True

    def _sync_rates(self):
        """Commission rates come from the period's Control Panel (B24, B25)."""
        for engine in self:
            p = engine.period_id.parameter_ids[:1] if engine.period_id else False
            if p:
                engine.write({
                    'sales_commission_rate': p.sales_commission_rate,
                    'retrival_commission_rate': p.retrieval_commission_rate,
                })

    def action_refresh_inputs(self):
        self._sync_rates()
        self.mapped('kprl_employee_engine_line_ids').action_refresh_inputs()
        self.action_refresh_territory_payouts()
        return True

    def action_refresh_territory_payouts(self):
        """Create/refresh the computed Territory Payout rows (DASHBOARD
        territory table + RSM/ASM payouts) for this engine's period."""
        Payout = self.env['kprl.territory.payout']
        for engine in self:
            if not engine.period_id:
                continue
            terrs = engine.kprl_employee_engine_line_ids.mapped('territory_id')
            for terr in terrs:
                Payout._refresh_for(engine, terr)
        self._sync_staff_payouts()
        return True

    def _sync_staff_payouts(self):
        """Copy each person's Sales Engine result onto their Staff Payout row
        (display fields + Amount to Pay), so it never shows an older figure
        than the engine. Approved / paid rows are frozen."""
        Payout = self.env['kprl.bonus.payout'].sudo()
        for engine in self:
            if not engine.period_id:
                continue
            emps = engine.kprl_employee_engine_line_ids.filtered('role_id').mapped('employee_id')
            rows = Payout.search([('period_id', '=', engine.period_id.id),
                                  ('employee_id', 'in', emps.ids),
                                  ('state', 'not in', ('approved', 'paid'))])
            for row in rows:
                vals = row._sales_engine_display_vals()
                changed = {k: v for k, v in vals.items() if row[k] != v}
                if changed:
                    row.write(changed)
        return True

    # Stored chain of the engine lines, in dependency order (workbook cols
    # I/J, then national D5:D7, then K..AB).
    rules_snapshot = fields.Text(
        string='Rules Used', readonly=True,
        help='Copy of the period settings (rule set, gates, shares, rates, caps) taken '
             'at the last rebuild, so a past run can always be explained.')

    def _validate_rules(self):
        """Spec A4 validate(): stop the run with a clear message."""
        from odoo.exceptions import UserError
        for engine in self:
            rules = engine._rules()
            if not rules.option_d:
                continue
            problems = []
            by_terr = {}
            for ln in engine.kprl_employee_engine_line_ids:
                if ln.employee_id and ln.role_id.role == 'rsm' and ln.territory_id:
                    by_terr.setdefault(ln.territory_id, set()).add(ln.employee_id)
            for terr, emps in by_terr.items():
                if len(emps) > 1:
                    problems.append('%s has %d RSMs (%s): a region has one RSM.' % (
                        terr.name, len(emps), ', '.join(sorted(e.name for e in emps))))
            p = engine.period_id.parameter_ids[:1]
            if p:
                w = (p.sales_pk_weight + p.sales_call_weight
                     + p.sales_coverage_weight + p.sales_new_cust_weight)
                if abs(w - 100.0) > 0.01:
                    problems.append('KPI weights add up to %.2f%%, not 100%%.' % w)
            if problems:
                raise UserError('Cannot run the Sales Engine for %s:\n- %s' % (
                    engine.period_id.display_name, '\n- '.join(problems)))
        return True

    def _snapshot_rules(self):
        import json
        for engine in self:
            p = engine.period_id.parameter_ids[:1]
            if not p:
                continue
            fields_ = ['sales_rule_set', 'retrieval_leg', 'retrieval_leg_sales_floor',
                       'min_collection_for_any_bonus', 'rsm_own_sales_credit',
                       'walkin_benefit_gm', 'walkin_benefit_nsm', 'walkin_benefit_headtech',
                       'payout_round_places',
                       'sales_commission_rate', 'retrieval_commission_rate',
                       'gm_poolshare_rate', 'national_sm_pool', 'head_technical_poolshare',
                       'rsm_pool_share', 'asm_pool_share', 'g_leadership_premium',
                       'g_individual_quarterly_cap', 'i4_stretch_individual_cap',
                       'i1_accelerator_kick_in', 'i2_accelerator_ceiling', 'i3_accelerator_boost',
                       'h1_top_mgmt_sales_floor', 'b34_top_mgmt_min_sales_attainment',
                       'h4_top_mgmt_retrieval_floor', 'b35_top_mgmt_min_retrieval_rate',
                       'h2_rsm_sales_floor', 'b36_rsm_min_territory_sales_attainment',
                       'h5_rsm_retrieval_floor', 'b37_rsm_min_territory_retrieval_rate',
                       'h3_asm_sales_floor', 'b38_asm_min_personal_sales_attainment',
                       'h6_asm_retrieval_floor', 'b39_asm_min_personal_retrieval_rate',
                       'sales_pk_weight', 'sales_call_weight', 'sales_coverage_weight',
                       'sales_new_cust_weight', 'kpi_multiplier_floor', 'kpi_multiplier_range']
            data = {f: p[f] for f in fields_ if f in p._fields}
            data['national_sales_target'] = engine.period_id.national_sales_target
            engine.rules_snapshot = json.dumps(data, indent=1, sort_keys=True, default=str)

    def _rebuild_stored(self):
        """Recompute every stored figure of the engine from its inputs, in
        dependency order, so nothing stale survives (region rows, national
        totals and each line column agree). Idempotent; no input is changed."""
        Line = self.env['kprl.territory.engine.lines']
        first = ('territory_sales', 'territory_retrival', 'territory_sales_target',
                 'sales_floor', 'min_sales', 'retrival_floor', 'min_retrival',
                 'rsm_territory_key')
        later = ('sales_attain', 'retrival_rate', 'sales_gate', 'retrival_gate',
                 'eff_pool_share', 'commission_sales', 'commission_retrival',
                 'gross_commission', 'eligible_commission', 'tenure_mult',
                 'pk_effective', 'kpi_mult', 'accel_factor', 'sub_base',
                 'sales_payout')
        national = ('national_actual_sales', 'national_actual_retrivals',
                    'walkin_sales', 'walkin_retrival',
                    'national_sales_target', 'total_sales_attain',
                    'total_retrival_rate')
        totals = ('total_gross_commission', 'total_eligible_commission',
                  'total_sales_payout', 'total_commission_sales',
                  'total_commission_retrival')

        def recompute(records, names):
            for n in names:
                self.env.add_to_compute(records._fields[n], records)
            records.flush_recordset(list(names))

        self._snapshot_rules()
        for engine in self:
            lines = engine.kprl_employee_engine_line_ids
            if not lines:
                continue
            recompute(lines, first)      # territory sums (I/J) and role limits
            recompute(engine, national)  # national D5:D7 from the fresh sums
            recompute(lines, later)      # K..AB from the fresh national/territory
            recompute(lines, later)      # 2nd pass: RSM floor reads the ASM sub-bases
            recompute(engine, totals)    # engine totals from the fresh lines
        return True

    def action_rebuild_engine(self):
        """Load missing sales staff, re-read the Performance Inputs, recompute
        the whole stored chain and refresh the territory payout rows."""
        for engine in self:
            engine.action_load_sales_staff()
            engine._validate_rules()
            engine.kprl_employee_engine_line_ids.action_refresh_inputs()
            engine._rebuild_stored()
            engine.with_context(force_refresh=True).action_refresh_territory_payouts()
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

