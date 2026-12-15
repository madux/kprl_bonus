from odoo import models, fields, api
from odoo.exceptions import UserError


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
    auto_compute = fields.Boolean(
        string='Auto-calculate payouts', default=True,
        help='On: saving a Performance Input or the hourly job refreshes this '
             "region's engine lines and Territory Payout. Off: only the manual "
             'Recalculate button does (freeze a region while Finance reviews).')
    is_walkin = fields.Boolean(
        string='Walk-in / Office (no sales staff)',
        help='Customers who buy directly (the OFFICE row of the regional report). '
             'Has no RSM/ASM and no target; sales and cash are typed on its '
             'quarterly row and are excluded from commission.')

    payout_ids = fields.One2many('kprl.territory.payout', 'territory_id',
                                 string='Payouts')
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
        lines = engine.kprl_employee_engine_line_ids.filtered(
            lambda l: l.territory_id == self and l.employee_id)
        if self.target_source == 'rsm':
            rsm = lines.filtered(lambda l: l.sales_role in ('rsm', 'rsm_asm'))[:1]
            return rsm.own_target if rsm else 0.0
        return sum(lines.mapped('own_target'))

    # ── Team Sheet helpers ─────────────────────────────────────
    @api.model
    def _default_team_period(self):
        Period = self.env['kprl.bonus.period']
        return (Period.search([('state', '=', 'active')], limit=1)
                or Period.search([], limit=1))

    def _team_rows(self, period):
        """RSM first, then ASMs: one dict per sales person of the region for
        the period (Performance Input) with the engine line's gate/commission."""
        self.ensure_one()
        Emp = self.env['kprl.employee']
        Perf = self.env['kprl.performance.input']
        perfs = Perf.search([('period_id', '=', period.id),
                             ('employee_id.territory_id', '=', self.id)])
        emps = Emp.search([('territory_id', '=', self.id),
                           ('sales_role', 'in', ('rsm', 'rsm_asm', 'asm')),
                           ('is_active', '=', True)]) | perfs.mapped('employee_id').filtered(
            lambda e: e.sales_role in ('rsm', 'rsm_asm', 'asm'))
        pmap = {p.employee_id.id: p for p in perfs}
        engine = self.env['kprl.territory.engine'].sudo().search(
            [('period_id', '=', period.id)], limit=1)
        lmap = {}
        if engine:
            for l in engine.kprl_employee_engine_line_ids:
                lmap[l.employee_id.id] = l
        order = {'rsm': 0, 'rsm_asm': 0, 'asm': 1}
        rows = []
        for emp in emps.sorted(lambda e: (order.get(e.sales_role, 2), e.name or '')):
            p = pmap.get(emp.id)
            line = lmap.get(emp.id)
            target = p.own_target if p else 0.0
            sales = p.own_sales if p else 0.0
            cash = p.own_retrievals if p else 0.0
            rows.append({
                'emp': emp, 'role': emp.sales_role,
                'has_input': bool(p), 'perf_id': p.id if p else False,
                'target': target, 'sales': sales, 'cash': cash,
                'sales_pct': (sales / target * 100.0) if target else 0.0,
                'retr_pct': (cash / sales * 100.0) if sales else 0.0,
                'gate': line.sales_gate if line else None,
                'commission': line.sales_payout if line else None,
            })
        return rows

    def _sheet_figures(self, period):
        """Region totals derived from its people (workbook DASHBOARD H18:N22)."""
        self.ensure_one()
        rows = self._team_rows(period)
        if self.target_source == 'rsm':
            rsm = [r for r in rows if r['role'] in ('rsm', 'rsm_asm')][:1]
            target = rsm[0]['target'] if rsm else 0.0
        else:
            target = sum(r['target'] for r in rows)
        sales = sum(r['sales'] for r in rows)
        cash = sum(r['cash'] for r in rows)
        rsm_count = len([r for r in rows if r['role'] in ('rsm', 'rsm_asm')])
        warnings = []
        if not self.is_walkin:
            if not rsm_count:
                warnings.append('No RSM assigned to this region - click Add RSM / ASM')
            elif rsm_count > 1:
                warnings.append('More than one RSM in this region')
            missing = [r['emp'].name for r in rows if not r['has_input']]
            if missing:
                warnings.append('No Performance Input yet: %s' % ', '.join(missing))
            no_target = [r['emp'].name for r in rows if r['has_input'] and not r['target']]
            if no_target:
                warnings.append('No target set: %s' % ', '.join(no_target))
        return {'rows': rows, 'target': target, 'sales': sales, 'cash': cash,
                'warnings': warnings}

    def action_open_team_sheet(self):
        """Editable Performance Input list of this region for the period."""
        self.ensure_one()
        period = (self.env['kprl.bonus.period'].browse(
            self.env.context.get('team_period_id'))
            or self._default_team_period())
        return {
            'type': 'ir.actions.act_window',
            'name': 'Team Sheet - %s' % self.name,
            'res_model': 'kprl.performance.input',
            'view_mode': 'tree,form',
            'views': [(self.env.ref('kprl_bonus.view_kprl_team_sheet_tree').id, 'tree'),
                      (False, 'form')],
            'domain': [('employee_id.territory_id', '=', self.id)],
            'context': {'default_period_id': period.id if period else False,
                        'team_territory_id': self.id,
                        'search_default_group_period': 0},
        }

    def action_prepare_quarter(self):
        """One Performance Input row per sales person of the region for the
        quarter (last quarter's target copied), plus the team's payout row."""
        Perf = self.env['kprl.performance.input']
        Payout = self.env['kprl.territory.payout'].sudo()
        period = (self.env['kprl.bonus.period'].browse(
            self.env.context.get('team_period_id'))
            or self._default_team_period())
        if not period:
            raise UserError('There is no bonus period yet. Create one first.')
        created = filled = existing_n = 0
        empty_regions = []
        for terr in self:
            emps = self.env['kprl.employee'].search([
                ('territory_id', '=', terr.id),
                ('sales_role', 'in', ('rsm', 'rsm_asm', 'asm')),
                ('is_active', '=', True)])
            if not emps and not terr.is_walkin:
                empty_regions.append(terr.name)
            for emp in emps:
                # 'Push to Performance' (PMS) may already have created the row
                # with only Appraisal / Behaviour; never touch those, just add
                # the sales target when it is still empty.
                existing = Perf.search([('employee_id', '=', emp.id),
                                        ('period_id', '=', period.id)], limit=1)
                prev = Perf.search([('employee_id', '=', emp.id),
                                    ('period_end', '<', period.date_end)],
                                   order='period_end desc', limit=1)
                if existing:
                    existing_n += 1
                    if not existing.own_target and prev.own_target:
                        existing.own_target = prev.own_target
                        filled += 1
                    continue
                Perf.create({'employee_id': emp.id, 'period_id': period.id,
                             'own_target': prev.own_target if prev else 0.0})
                created += 1
            if not Payout.search_count([('territory_id', '=', terr.id),
                                        ('period_id', '=', period.id)]):
                Payout.create({'territory_id': terr.id, 'period_id': period.id})
        if empty_regions:
            kind = 'warning'
            msg = ('No sales staff in %s. Use "Add RSM / ASM" on the region to '
                   'assign people (region + sales role), then Prepare Quarter again.'
                   % ', '.join(empty_regions))
        else:
            kind = 'success'
            msg = '%s: %d row(s) created, %d already existed%s.' % (
                period.name, created, existing_n,
                ', %d target(s) copied from last quarter' % filled if filled else '')
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': 'Prepare Quarter', 'message': msg, 'type': kind,
                       'sticky': kind == 'warning',
                       'next': {'type': 'ir.actions.client', 'tag': 'reload'}},
        }

    def action_add_walkin_quarter(self):
        """Walk-in / Office region: make sure the quarter's payout row exists and
        open it so the quarter's sales and cash retrievals can be typed."""
        self.ensure_one()
        if not self.is_walkin:
            raise UserError('Only a Walk-in / Office region has typed sales and cash.')
        period = (self.env['kprl.bonus.period'].browse(
            self.env.context.get('team_period_id'))
            or self._default_team_period())
        if not period:
            raise UserError('There is no bonus period yet. Create one first.')
        Payout = self.env['kprl.territory.payout'].sudo()
        rec = Payout.search([('territory_id', '=', self.id),
                             ('period_id', '=', period.id)], limit=1)
        if not rec:
            rec = Payout.create({'territory_id': self.id, 'period_id': period.id})
        return {
            'type': 'ir.actions.act_window',
            'name': '%s - %s' % (self.name, period.name),
            'res_model': 'kprl.territory.payout',
            'res_id': rec.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def action_add_member(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': 'Add RSM / ASM - %s' % self.name,
            'res_model': 'kprl.territory.add.member', 'view_mode': 'form',
            'target': 'new',
            'context': {'default_territory_id': self.id},
        }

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
