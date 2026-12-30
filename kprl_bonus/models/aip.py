from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError, ValidationError
import datetime
from .kprl_math import score_to_multiplier, normalize_score
from .compensation import aip as AIP


class AipPool(models.Model):
    """Annual Management Incentive of one year.

    Nothing is typed here: every input is read from the screen of the person
    who owns it when Compute is pressed (Annual Inputs, the four Closed
    quarters, the Employee Master, the quarterly Performance Inputs)."""
    _name = 'kprl.aip.pool'
    _description = 'AIP Annual Pool (Sec J)'
    _order = 'year desc'

    name = fields.Char(string='Year', required=True)
    year = fields.Char(string='Year Label', required=True)
    # -- inputs, copied at Compute (read-only on the form) --
    annual_revenue_target = fields.Float(string='Annual Revenue Target', digits='Product Price', readonly=True,
                                         help='From Annual Inputs (Finance Director).')
    pool_rate = fields.Float(string='AIP Pool Rate', digits=(6, 5), default=0.002, readonly=True,
                             help='From Annual Inputs. 0.002 = 0.2%, the maximum.')
    full_year_ebitda = fields.Float(string='Full-Year EBITDA Margin (%)', digits=(5, 2), readonly=True,
                                    help='Average of the four Closed quarters. Never typed.')
    gate_threshold = fields.Float(string='Gate EBITDA Threshold (%)', digits=(5, 2), default=30.0, readonly=True,
                                  help='From Annual Inputs. Never below 30.')
    q1_kpi = fields.Float(string='Q1 Company Score', digits=(7, 6), readonly=True)
    q2_kpi = fields.Float(string='Q2 Company Score', digits=(7, 6), readonly=True)
    q3_kpi = fields.Float(string='Q3 Company Score', digits=(7, 6), readonly=True)
    q4_kpi = fields.Float(string='Q4 Company Score', digits=(7, 6), readonly=True)
    strategic_score = fields.Float(string='Board Strategic Score', digits=(5, 4), readonly=True,
                                   help='From Annual Inputs (CEO office, with the Board minute reference).')
    quarters_used = fields.Char(string='Quarters Used', readonly=True, copy=False)
    # -- results --
    gross_pool = fields.Float(string='AIP Gross Pool', digits='Product Price', readonly=True)
    gate_factor = fields.Float(string='AIP Gate Factor', digits=(5, 2), readonly=True)
    funded_pool = fields.Float(string='AIP Funded Pool', digits='Product Price', readonly=True)
    avg_kpi = fields.Float(string='Average Company Score', digits=(7, 6), readonly=True)
    composite = fields.Float(string='Annual Score', digits=(7, 6), readonly=True)
    aip_mult = fields.Float(string='AIP Multiplier', digits=(7, 6), readonly=True)
    effective_pool = fields.Float(string='AIP Effective Pool', digits='Product Price', readonly=True)
    total_allocated = fields.Float(string='Total Allocated', digits='Product Price', readonly=True)
    deferral_rate = fields.Float(
        string='AIP Deferred Rate', digits=(5, 4), default=0.20,
        help='Fraction held back for two years (0.20 = 20%). Set on the Control Panel of the '
             "year's latest period (AIP Deferred Rate %) and copied here when Compute is pressed.")
    deferral_source = fields.Char(string='Deferred Rate From', readonly=True, copy=False)
    completeness = fields.Text(string='What Is Missing', readonly=True, copy=False)
    state = fields.Selection([
        ('draft', 'Draft'), ('incomplete', 'Incomplete'), ('provisional', 'Provisional'),
        ('approved', 'Approved'), ('paid', 'Paid')], string='Status', default='draft', copy=False)
    approved_by = fields.Many2one('res.users', string='Approved By (CEO/MD)', readonly=True, copy=False)
    approved_on = fields.Datetime(string='Approved On', readonly=True, copy=False)
    computed_by = fields.Many2one('res.users', string='Computed By', readonly=True, copy=False)
    computed_on = fields.Datetime(string='Computed On', readonly=True, copy=False)
    # kept for history of the old parameter-approval flow (no longer used)
    param_state = fields.Selection([('approved', 'Approved'), ('pending_approval', 'Pending CEO Approval')], string='Parameter Approval', default='approved')
    param_submitted_by = fields.Many2one('res.users', string='Parameters Submitted By', readonly=True)
    param_approver_id = fields.Many2one('res.users', string='Parameters Approved By', readonly=True)
    param_approval_date = fields.Datetime(string='Parameter Approval Date', readonly=True)
    param_request_event_id = fields.Many2one('kprl.governance.event', string='Parameter Change Request', readonly=True)
    line_ids = fields.One2many('kprl.aip.line', 'pool_id', string='Allocations')
    accrual_ids = fields.One2many('kprl.aip.accrual', 'pool_id', string='Accrual Tracker')

    # ------------------------------------------------------------------
    # where every number comes from
    # ------------------------------------------------------------------
    def _year(self):
        self.ensure_one()
        return (self.year or self.name or '')[:4]

    def _annual_inputs(self):
        self.ensure_one()
        return self.env['kprl.annual.input'].search([('year', '=', self._year())], limit=1)

    def _closed_quarters(self):
        """({1: period, ..}, problems). One Closed period per quarter of the year."""
        self.ensure_one()
        year = self._year()
        problems, found = [], {}
        if not year.isdigit():
            return found, ['The AIP year must be four digits, e.g. 2026.']
        periods = self.env['kprl.bonus.period'].search([
            ('date_start', '>=', '%d-12-01' % (int(year) - 1)), ('date_start', '<=', '%s-12-31' % year)])
        periods = periods.filtered(lambda p: p.aip_year() == int(year))
        for q in (1, 2, 3, 4):
            of_q = periods.filtered(lambda p, q=q: p.quarter_number() == q)
            closed = of_q.filtered(lambda p: p.state == 'closed')
            if len(closed) > 1:
                problems.append('Q%d has more than one Closed period (%s): keep only one.' % (
                    q, ', '.join(closed.mapped('name'))))
            elif not closed:
                problems.append('Q%d is not locked: %s.' % (q, (
                    'close period %s' % ', '.join(of_q.mapped('name'))) if of_q else 'no period exists'))
            elif not closed.parameter_ids:
                problems.append('Q%d (%s) has no Control Panel, so no company score was stored.' % (q, closed.name))
            else:
                found[q] = closed
        return found, problems

    def _check_complete(self):
        """(annual inputs, quarters, problems). Rule 2: locked quarters only."""
        self.ensure_one()
        annual = self._annual_inputs()
        quarters, problems = self._closed_quarters()
        if not annual:
            problems.insert(0, 'There is no Annual Inputs record for %s (Configuration > Annual Inputs).' % self._year())
        else:
            if not annual.annual_revenue_target:
                problems.append('The Annual Revenue Target is not entered (Annual Inputs).')
            elif not annual.budget_approved:
                problems.append('The budget approval is not recorded, so the Annual Revenue Target is not locked (Annual Inputs).')
            if not (annual.board_minute_ref or '').strip():
                problems.append("The Board strategic score and its Board minute reference are not entered (Annual Inputs).")
        return annual, quarters, problems

    def _manager_inputs(self, quarters):
        """Eligible people with their points and four quarterly appraisals."""
        Perf = self.env['kprl.performance.input']
        managers, employees = [], self.env['kprl.employee'].search(
            [('aip_eligible', '=', True), ('status', '=', 'active')])
        period_ids = [quarters[q].id for q in (1, 2, 3, 4)]
        perfs = Perf.search([('employee_id', 'in', employees.ids), ('period_id', 'in', period_ids)])
        by_key = {(p.employee_id.id, p.period_id.id): p for p in perfs}
        for emp in employees:
            scores = []
            for pid in period_ids:
                perf = by_key.get((emp.id, pid))
                # no record, or a record with no score: the quarter is left out
                scores.append(perf.appraisal_score if perf and perf.appraisal_score else None)
            managers.append({'id': emp.id, 'points': emp.total_points or 0.0, 'quarter_appraisals': scores})
        return managers

    # deferral_rate is owned by the Control Panel.
    def _control_panel_deferral(self):
        """(rate as a fraction, period) from the Control Panel of the latest
        period of this AIP year (workbook CONTROL PANEL B43). (None, False)
        when the year has no Control Panel; 0 is a valid rate."""
        self.ensure_one()
        year = self._year()
        if not year.isdigit():
            return None, False
        periods = self.env['kprl.bonus.period'].search([
            ('date_end', '>=', '%s-01-01' % year), ('date_end', '<=', '%s-12-31' % year),
            ('parameter_ids', '!=', False)], order='date_end desc, id desc', limit=1)
        if not periods:
            return None, False
        pct = periods.parameter_ids[:1].aip_deferred_rate_param or 0.0
        return max(0.0, min(1.0, pct / 100.0)), periods

    def _apply_inputs(self, annual, quarters):
        self.ensure_one()
        vals = {}
        if annual:
            vals.update({'annual_revenue_target': annual.annual_revenue_target,
                         'pool_rate': annual.aip_pool_rate,
                         'gate_threshold': annual.aip_gate_threshold,
                         'strategic_score': annual.board_score})
        for q in (1, 2, 3, 4):
            vals['q%d_kpi' % q] = quarters[q].locked_company_score if q in quarters else 0.0
        vals['quarters_used'] = ', '.join(
            'Q%d %s' % (q, quarters[q].name) for q in (1, 2, 3, 4) if q in quarters) or False
        self.write(vals)

    def action_compute(self):
        self.ensure_one()
        if self.state in ('approved', 'paid'):
            raise UserError(_('This AIP is %s. The CEO must reset it before it can be recomputed.') % self.state)
        annual, quarters, problems = self._check_complete()
        self._apply_inputs(annual, quarters)
        stamp = {'computed_by': self.env.user.id, 'computed_on': fields.Datetime.now()}
        if problems:
            # Rule 2: an incomplete AIP calculates nothing.
            self.line_ids.unlink()
            self.write(dict(stamp, state='incomplete', completeness='\n'.join('- ' + p for p in problems),
                            full_year_ebitda=0.0, gross_pool=0.0, gate_factor=0.0, funded_pool=0.0,
                            avg_kpi=0.0, composite=0.0, aip_mult=0.0, effective_pool=0.0,
                            total_allocated=0.0))
            return True
        managers = self._manager_inputs(quarters)
        res = AIP.compute_aip(
            annual.annual_revenue_target, annual.aip_pool_rate,
            [(quarters[q].locked_ebitda_margin or 0.0) / 100.0 for q in (1, 2, 3, 4)],
            (annual.aip_gate_threshold or 30.0) / 100.0,
            [quarters[q].locked_company_score or 0.0 for q in (1, 2, 3, 4)],
            annual.board_score, managers)
        rate, source_period = self._control_panel_deferral()
        if rate is None:
            rate, source = self.deferral_rate or 0.0, 'No Control Panel for this year - rate kept'
        else:
            source = 'Control Panel %s' % source_period.name
        self.line_ids.unlink()
        by_id = {m['id']: m for m in managers}
        for line in res['lines']:
            amount = float(line['amount'])
            deferred = round(amount * rate, 2)
            self.env['kprl.aip.line'].create({
                'pool_id': self.id, 'employee_id': line['id'],
                'aip_points': float(line['points']),
                'quarter_appraisals': ' / '.join(
                    '-' if s is None else ('%.2f%%' % (float(AIP.fraction(s)) * 100.0))
                    for s in by_id[line['id']]['quarter_appraisals']),
                'annual_appraisal': float(line['annual_appraisal']),
                'appraisal_multiplier': float(line['appraisal_multiplier']),
                'weighted_score': float(line['score']),
                'amount': amount, 'deferred_amount': deferred,
                'immediate_amount': round(amount - deferred, 2),
            })
        self.write(dict(
            stamp, state='provisional', completeness=False,
            full_year_ebitda=float(res['full_year_ebitda']) * 100.0,
            gross_pool=float(res['pool']), gate_factor=float(res['gate_factor']),
            funded_pool=float(res['funded_pool']), avg_kpi=float(res['average_company_score']),
            composite=float(res['annual_score']), aip_mult=float(res['aip_multiplier']),
            effective_pool=float(res['effective_pool']), total_allocated=float(res['total_paid']),
            deferral_rate=rate, deferral_source=source))
        return True

    def action_approve(self):
        """Rule 5: provisional until the CEO/MD approves."""
        self.ensure_one()
        if not self.env.user.has_group('kprl_bonus.group_kprl_ceo'):
            raise AccessError(_('Only the CEO/MD may approve the AIP.'))
        if self.state != 'provisional':
            raise UserError(_('Only a provisional AIP can be approved. Press Compute first.'))
        self.write({'state': 'approved', 'approved_by': self.env.user.id,
                    'approved_on': fields.Datetime.now()})
        return True

    def action_reset(self):
        self.ensure_one()
        if not self.env.user.has_group('kprl_bonus.group_kprl_ceo'):
            raise AccessError(_('Only the CEO/MD may reset an AIP.'))
        self.write({'state': 'draft', 'approved_by': False, 'approved_on': False})
        return True

    def action_build_accruals_from_periods(self):
        """Section K accrual tracker: build quarterly accrual rows straight
        from the kprl.bonus.period records of this AIP year."""
        self.ensure_one()
        annual = self._annual_inputs()
        if annual:
            self.write({'annual_revenue_target': annual.annual_revenue_target,
                        'pool_rate': annual.aip_pool_rate,
                        'gate_threshold': annual.aip_gate_threshold,
                        'strategic_score': annual.board_score})
        year = (self.year or '')[:4]
        domain = []
        periods = self.env['kprl.bonus.period'].search(
            [('name', 'ilike', year)] if year else [], order='date_start asc')
        quarters = []
        for i, p in enumerate(periods[:4], start=1):
            quarters.append({
                'n': i,
                'label': p.name,
                'ebitda': p.ebitda_margin or 0.0,
                'kpi': p.company_kpi or 0.0,
                # YTD approximations: average of quarters seen so far
                'ytd_ebitda': sum(q['ebitda'] for q in quarters) / i,
                'ytd_kpi': sum(q['kpi'] for q in quarters) / i,
            })
        if not quarters:
            raise ValidationError('No periods found for year %s.' % year)
        self.action_accrue(quarters)

    def action_accrue(self, quarters):
        self.ensure_one()
        self.accrual_ids.unlink()
        cumul = 0.0
        for q in quarters:
            ytd_ebitda = q.get('ytd_ebitda') or 0.0
            ytd_kpi = q.get('ytd_kpi') or 0.0
            gate = 1.0 if ytd_ebitda >= (self.gate_threshold or 30.0) else 0.0
            comp = 0.60 * normalize_score(ytd_kpi) + 0.40 * normalize_score(self.strategic_score or 0.0)
            mult = score_to_multiplier(comp)
            projected = (self.annual_revenue_target or 0.0) * (self.pool_rate or 0.0) * gate * mult
            nq = q.get('n') or 1
            target_cumul = projected * nq / 4.0
            this_q = max(target_cumul - cumul, 0.0)
            cumul = target_cumul
            self.env['kprl.aip.accrual'].create({
                'pool_id': self.id,
                'quarter': nq,
                'period_label': q.get('label') or '',
                'qtr_ebitda': q.get('ebitda') or 0.0,
                'qtr_kpi': q.get('kpi') or 0.0,
                'ytd_ebitda': ytd_ebitda,
                'ytd_kpi': ytd_kpi,
                'gate': gate,
                'mult': mult,
                'projected_annual': projected,
                'cumulative_accrued': cumul,
                'this_qtr_accrual': this_q,
                'status': 'accrued' if q.get('actual') else 'pending',
            })
    def action_post_deferred(self):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_('The AIP is provisional until the CEO/MD approves it. Nothing can be posted or paid before that.'))
        Ledger = self.env['kprl.deferred.ledger']
        for line in self.line_ids:
            if not line.deferred_amount:
                # Nothing deferred any more (rate set to 0): drop the open entry.
                Ledger.search([('employee_id', '=', line.employee_id.id), ('aip_pool_id', '=', self.id),
                               ('status', '=', 'deferred'), ('clawback_event_id', '=', False)]).unlink()
                continue
            exists = Ledger.search([('employee_id', '=', line.employee_id.id), ('aip_pool_id', '=', self.id)], limit=1)
            vals = {'employee_id': line.employee_id.id, 'calculated_bonus': line.amount, 'deferral_rate': (self.deferral_rate or 0.0) * 100.0, 'deferred_amount': line.deferred_amount, 'vest_date': datetime.date(int(self.year[:4]) + 2, 3, 31) if self.year and self.year[:4].isdigit() else datetime.date(2028, 3, 31), 'note': 'AIP ' + (self.year or ''), 'aip_pool_id': self.id, 'source': 'aip'}
            if exists:
                exists.write(vals)
            else:
                self.env['kprl.deferred.ledger'].create(vals)
        self.state = 'paid'


class AipLine(models.Model):
    _name = 'kprl.aip.line'
    _description = 'AIP Allocation Line'

    pool_id = fields.Many2one('kprl.aip.pool', string='AIP Pool', required=True, ondelete='cascade')
    employee_id = fields.Many2one('kprl.employee', string='Employee', required=True)
    aip_points = fields.Float(string='AIP Points', digits=(5, 2), help='Grade points + skill points (Employee Master).')
    quarter_appraisals = fields.Char(string='Quarterly Appraisals (Q1 / Q2 / Q3 / Q4)')
    annual_appraisal = fields.Float(string='Annual Appraisal (average)', digits=(7, 6),
                                    help='Average of the quarterly appraisals (0-1). A quarter with no score is left out.')
    appraisal_multiplier = fields.Float(string='Appraisal Multiplier', digits=(7, 6))
    weighted_score = fields.Float(string='Score (points x multiplier)', digits=(9, 6))
    amount = fields.Float(string='AIP Amount', digits='Product Price')
    deferred_amount = fields.Float(string='Deferred', digits='Product Price')
    immediate_amount = fields.Float(string='Immediate Cash', digits='Product Price')


class AipAccrual(models.Model):
    _name = 'kprl.aip.accrual'
    _description = 'AIP Quarterly Accrual'
    _order = 'quarter'

    pool_id = fields.Many2one('kprl.aip.pool', string='AIP Pool', required=True, ondelete='cascade')
    quarter = fields.Integer(string='Quarter')
    period_label = fields.Char(string='Period')
    qtr_ebitda = fields.Float(string='Qtr EBITDA (%)', digits=(5, 2))
    qtr_kpi = fields.Float(string='Qtr KPI', digits=(5, 4))
    ytd_ebitda = fields.Float(string='YTD EBITDA (%)', digits=(5, 2))
    ytd_kpi = fields.Float(string='YTD KPI', digits=(5, 4))
    gate = fields.Float(string='Gate', digits=(5, 2))
    mult = fields.Float(string='Multiplier', digits=(5, 4))
    projected_annual = fields.Float(string='Projected Annual AIP', digits='Product Price')
    cumulative_accrued = fields.Float(string='Cumulative Accrued', digits='Product Price')
    this_qtr_accrual = fields.Float(string='This-Qtr Accrual', digits='Product Price')
    status = fields.Selection([('accrued', 'Accrued YTD'), ('pending', 'Pending')], string='Status', default='pending')
