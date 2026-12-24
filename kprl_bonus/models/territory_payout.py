from markupsafe import Markup, escape

from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError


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
    # Typed only for a walk-in / OFFICE region (no sales staff); every other
    # region's figures are written by the automatic calculation.
    territory_sales = fields.Float(string='Territory Sales',
                                   digits='Product Price')
    territory_retrival = fields.Float(string='Territory Retrieval',
                                      digits='Product Price')
    is_walkin = fields.Boolean(related='territory_id.is_walkin')
    auto_compute = fields.Boolean(related='territory_id.auto_compute',
                                  string='Auto-calculate')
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

    # ── Team sheet (derived live from the people's Performance Inputs) ──
    sheet_target = fields.Float(string='Region Target', digits='Product Price',
                                compute='_compute_sheet')
    sheet_sales = fields.Float(string='Sales', digits='Product Price',
                               compute='_compute_sheet')
    sheet_variance = fields.Float(string='Sales Variance (Shortfall)',
                                  digits='Product Price', compute='_compute_sheet')
    sheet_cash = fields.Float(string='Cash Collection', digits='Product Price',
                              compute='_compute_sheet')
    sheet_outstanding = fields.Float(string='Outstanding Receivables',
                                     digits='Product Price', compute='_compute_sheet')
    sheet_sales_pct = fields.Float(string='Sales % Achieved', digits=(5, 2),
                                   compute='_compute_sheet')
    sheet_retr_pct = fields.Float(string='Retrievals % Achieved', digits=(5, 2),
                                  compute='_compute_sheet')
    sheet_warning = fields.Char(string='Attention', compute='_compute_sheet')
    team_html = fields.Html(string='Team', compute='_compute_sheet', sanitize=False)

    def _refresh_national_totals(self):
        """Walk-in sales feed the national actuals (GM / NSM / Head Tech)."""
        engines = self.env['kprl.territory.engine'].sudo().search([
            ('period_id', 'in', self.mapped('period_id').ids)])
        Engine = self.env['kprl.territory.engine']
        for fname in ('national_actual_sales', 'national_actual_retrivals',
                      'walkin_sales', 'walkin_retrival'):
            self.env.add_to_compute(Engine._fields[fname], engines)

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs.filtered('is_walkin')._refresh_national_totals()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if {'territory_sales', 'territory_retrival'} & set(vals):
            self.filtered('is_walkin')._refresh_national_totals()
        return res

    @staticmethod
    def _n(v):
        return '{:,.0f}'.format(v or 0.0)

    @api.depends('territory_id', 'period_id', 'territory_sales', 'territory_retrival',
                 'engine_id', 'state', 'commission_payable', 'gate_status')
    def _compute_sheet(self):
        for rec in self:
            terr, period = rec.territory_id, rec.period_id
            if terr.is_walkin:
                target, sales, cash = 0.0, rec.territory_sales, rec.territory_retrival
                rows, warnings = [], []
            else:
                fig = terr._sheet_figures(period)
                target, sales, cash = fig['target'], fig['sales'], fig['cash']
                rows, warnings = fig['rows'], fig['warnings']
            rec.sheet_target = target
            rec.sheet_sales = sales
            rec.sheet_variance = target - sales
            rec.sheet_cash = cash
            rec.sheet_outstanding = sales - cash
            rec.sheet_sales_pct = (sales / target * 100.0) if target else 0.0
            rec.sheet_retr_pct = (cash / sales * 100.0) if sales else 0.0
            rec.sheet_warning = '; '.join(warnings)
            rec.team_html = rec._render_team(rows, warnings)

    def _gate_badge(self, gate):
        if gate is None:
            return Markup('<span class="kt-badge kt-none">NOT CALCULATED</span>')
        if gate >= 1.0:
            return Markup('<span class="kt-badge kt-ok">UNLOCKED</span>')
        if gate > 0:
            return Markup('<span class="kt-badge kt-mid">RAMPING %s%%</span>') % round(gate * 100)
        return Markup('<span class="kt-badge kt-bad">LOCKED</span>')

    def _render_team(self, rows, warnings):
        n = self._n
        out = Markup('<div class="kt-team">')
        for w in warnings:
            out += Markup('<div class="kt-warn">%s</div>') % w
        rsm = [r for r in rows if r['role'] == 'rsm']
        asm = [r for r in rows if r['role'] == 'asm']
        for r in rsm:
            label = 'RSM'
            comm = '' if r['commission'] is None else n(r['commission'])
            out += Markup(
                '<div class="kt-rsm"><div class="kt-head"><span class="kt-name">%s</span>'
                '<span class="kt-role">%s</span>%s</div>'
                '<div class="kt-stats"><div><b>%s</b><i>Target</i></div>'
                '<div><b>%s</b><i>Sales</i></div><div><b>%s</b><i>Cash</i></div>'
                '<div><b>%s%%</b><i>Sales %%</i></div><div><b>%s%%</b><i>Retr %%</i></div>'
                '<div><b>%s</b><i>Commission</i></div></div></div>') % (
                escape(r['emp'].name or ''), label, self._gate_badge(r['gate']),
                n(r['target']), n(r['sales']), n(r['cash']),
                round(r['sales_pct'], 1), round(r['retr_pct'], 1), comm or '-')
        if asm:
            out += Markup('<div class="kt-asm-wrap"><table class="kt-asm"><thead><tr><th>ASM</th><th>Target</th>'
                          '<th>Sales</th><th>Cash</th><th>Sales %</th><th>Retr %</th>'
                          '<th>Gate</th><th>Commission</th></tr></thead><tbody>')
            for r in asm:
                comm = '-' if r['commission'] is None else n(r['commission'])
                pct = min(max(r['sales_pct'], 0.0), 100.0)
                out += Markup(
                    '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>'
                    '<td><div class="kt-bar"><span style="width:%s%%"></span></div>%s%%</td>'
                    '<td>%s%%</td><td>%s</td><td>%s</td></tr>') % (
                    escape(r['emp'].name or ''), n(r['target']), n(r['sales']),
                    n(r['cash']), round(pct), round(r['sales_pct'], 1),
                    round(r['retr_pct'], 1), self._gate_badge(r['gate']), comm)
            out += Markup('</tbody></table></div>')
        if not rows:
            out += Markup('<div class="kt-empty">No sales staff in this region for the '
                          'quarter. Set the region on the employee, then Prepare Quarter.</div>')
        return out + Markup('</div>')

    # ── manual calculation + team sheet buttons ────────────────
    def action_recalculate(self):
        """Manual calculation (works even when auto-calculate is off)."""
        Engine = self.env['kprl.territory.engine'].sudo()
        done = 0
        for rec in self:
            if rec.state in ('approved', 'paid'):
                continue
            if rec.is_walkin:
                continue
            engine = Engine.search([('period_id', '=', rec.period_id.id)], limit=1)
            if not engine:
                raise UserError('There is no Sales Engine for %s yet. Create it '
                                'under Sales Engine (by Territory) first.'
                                % rec.period_id.display_name)
            engine = engine.with_context(force_refresh=True)
            lines = engine.kprl_employee_engine_line_ids.filtered(
                lambda l: l.territory_id == rec.territory_id)
            emps = rec.territory_id._team_rows(rec.period_id)
            missing = [r['emp'] for r in emps]
            have = lines.mapped('employee_id')
            for emp in [e for e in missing if e not in have]:
                self.env['kprl.territory.engine.lines'].sudo().with_context(
                    kprl_skip_payout_refresh=True).create(
                    {'territory_engine_id': engine.id, 'employee_id': emp.id})
            engine.kprl_employee_engine_line_ids.filtered(
                lambda l: l.territory_id == rec.territory_id).action_refresh_inputs()
            self.sudo()._refresh_for(engine, rec.territory_id)
            done += 1
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': 'Recalculated', 'type': 'success',
                       'message': '%s region payout(s) recalculated.' % done,
                       'sticky': False},
        }

    def action_open_team_sheet(self):
        self.ensure_one()
        return self.territory_id.with_context(
            team_period_id=self.period_id.id).action_open_team_sheet()

    def action_prepare_quarter(self):
        self.ensure_one()
        return self.territory_id.with_context(
            team_period_id=self.period_id.id).action_prepare_quarter()

    def action_add_member(self):
        self.ensure_one()
        return self.territory_id.action_add_member()

    def action_export_payouts_xlsx(self):
        """List-header button: open the consolidated payout download (quarter + team + format)."""
        if not self.env.user.has_group('kprl_bonus.group_kprl_finance'):
            raise AccessError(_('Payout export is restricted to Finance / CEO.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Download Payouts'),
            'res_model': 'kprl.payout.consolidated.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'active_domain': self.env.context.get('active_domain') or []},
        }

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
        if territory.is_walkin:
            return False
        if (self.env.context.get('kprl_auto_refresh') and not territory.auto_compute
                and not self.env.context.get('force_refresh')):
            return False
        lines = engine.kprl_employee_engine_line_ids.filtered(
            lambda l: l.territory_id == territory and l.employee_id)
        if not lines:
            return False
        rsm_lines = lines.filtered(lambda l: l.sales_role == 'rsm')
        asm_lines = lines.filtered(lambda l: l.sales_role == 'asm')
        rsm = rsm_lines[:1]
        rsm_target = rsm.own_target if rsm else 0.0
        team_target = sum(lines.mapped('own_target'))
        source = territory.target_source or 'team'
        effective = rsm_target if source == 'rsm' else team_target
        # Same basis as the commissions (_territory_actuals): includes staff
        # who have a Performance Input but no engine line.
        sales, retr = lines[:1]._territory_actuals(engine, territory)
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
        order = {'rsm': 0, 'asm': 1}
        for ln in lines.sorted(lambda l: (order.get(l.sales_role, 2), l.id)):
            self.env['kprl.territory.payout.line'].create({
                'payout_id': rec.id,
                'employee_id': ln.employee_id.id,
                'role': ln.sales_role,
                'own_target': ln.own_target,
                'own_sales': ln.own_sales,
                'attainment_pct': (ln.sales_attain or 0.0) * 100.0,
                'sales_gate': ln.sales_gate,
                'own_retrival': ln.own_retrival,
                'retrival_rate_pct': (ln.retrival_rate or 0.0) * 100.0,
                'retrival_gate': ln.retrival_gate,
                'commission_sales': ln.commission_sales,
                'commission_retrival': ln.commission_retrival,
                'commission': ln.sales_payout,
                'winner': ln.winner or '',
                'unspent': ln.unspent,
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
        ('rsm', 'RSM'), ('asm', 'ASM')],
        string='Role')
    own_target = fields.Float(digits='Product Price')
    own_sales = fields.Float(digits='Product Price')
    attainment_pct = fields.Float(string='Attainment (%)', digits=(5, 2))
    sales_gate = fields.Float(string='Sales Gate', digits=(5, 2))
    own_retrival = fields.Float(string='Retrievals', digits='Product Price')
    retrival_rate_pct = fields.Float(string='Retrieval Rate (%)', digits=(5, 2))
    retrival_gate = fields.Float(string='Retrieval Gate', digits=(5, 2))
    commission_sales = fields.Float(string='Sales Commission', digits='Product Price')
    commission_retrival = fields.Float(string='Retrieval Commission', digits='Product Price')
    commission = fields.Float(string='Payout', digits='Product Price')
    winner = fields.Char(string='Decided By')
    unspent = fields.Float(string='Unspent', digits='Product Price',
                           help='What an ineligible person would have been paid; KPRL keeps it.')
