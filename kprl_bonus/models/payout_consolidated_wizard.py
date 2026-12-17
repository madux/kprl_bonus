from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

from . import payout_sheets


class PayoutConsolidatedWizard(models.TransientModel):
    _name = 'kprl.payout.consolidated.wizard'
    _description = 'Download Consolidated Payouts'

    period_id = fields.Many2one('kprl.bonus.period', string='Quarter', required=True)
    team = fields.Selection(
        [('ops', 'Ops team (Staff Payouts)'),
         ('sales', 'Sales team (Regions, RSM / ASM, GM / NSM / Head Tech)'),
         ('combined', 'Combined (Ops + Sales)')],
        string='Payouts', required=True, default='combined')
    staff_count = fields.Integer(string='Ops staff payouts', compute='_compute_counts')
    region_count = fields.Integer(string='Sales regions', compute='_compute_counts')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        period_id = False
        for term in self.env.context.get('active_domain') or []:
            if (isinstance(term, (list, tuple)) and len(term) == 3
                    and term[0] == 'period_id' and term[1] in ('=', 'in')):
                val = term[2]
                period_id = val[0] if isinstance(val, (list, tuple)) and val else val
                break
        if not period_id:
            last = self.env['kprl.bonus.payout'].search([], order='period_id desc', limit=1)
            period_id = last.period_id.id
        if period_id and 'period_id' in fields_list:
            res['period_id'] = period_id
        return res

    @api.depends('period_id')
    def _compute_counts(self):
        Staff = self.env['kprl.bonus.payout']
        Terr = self.env['kprl.territory.payout']
        for wiz in self:
            dom = [('period_id', '=', wiz.period_id.id)]
            wiz.staff_count = Staff.search_count(dom) if wiz.period_id else 0
            wiz.region_count = Terr.search_count(dom) if wiz.period_id else 0

    def _check_finance(self):
        if not self.env.user.has_group('kprl_bonus.group_kprl_finance'):
            raise AccessError(_('Payout export is restricted to Finance / CEO.'))

    def _check_data(self):
        self.ensure_one()
        self._check_finance()
        has = {'ops': self.staff_count, 'sales': self.region_count,
               'combined': self.staff_count or self.region_count}[self.team]
        if not has:
            raise UserError(_('There are no %(team)s payouts for %(period)s yet.') % {
                'team': payout_sheets.TEAM_LABELS[self.team], 'period': self.period_id.display_name})

    def _download(self, fmt):
        self._check_data()
        return {'type': 'ir.actions.act_url',
                'url': '/kprl/payouts/consolidated/%s?period_id=%d&team=%s' % (
                    fmt, self.period_id.id, self.team),
                'target': 'self'}

    def action_download_xlsx(self):
        return self._download('xlsx')

    def action_download_pdf(self):
        return self._download('pdf')

    # -- used by the PDF report template ----------------------------------
    def _get_sheets(self):
        self.ensure_one()
        self._check_finance()
        sheets = payout_sheets.sheets_for_team(self.env, self.period_id, self.team)
        for sh in sheets:
            sh['totals'] = payout_sheets.sheet_totals(sh)
        return sheets

    def _team_label(self):
        return payout_sheets.TEAM_LABELS.get(self.team, '')
