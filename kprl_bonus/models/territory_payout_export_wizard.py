from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class TerritoryPayoutExportWizard(models.TransientModel):
    _name = 'kprl.territory.payout.export.wizard'
    _description = 'Download Territory Payouts by Quarter'

    # No default on purpose: the user must pick the quarter to download.
    period_id = fields.Many2one('kprl.bonus.period', string='Quarter', required=True)
    region_count = fields.Integer(string='Regions in this quarter',
                                  compute='_compute_region_count')

    @api.depends('period_id')
    def _compute_region_count(self):
        Payout = self.env['kprl.territory.payout']
        for wiz in self:
            wiz.region_count = (Payout.search_count([('period_id', '=', wiz.period_id.id)])
                                if wiz.period_id else 0)

    def action_download(self):
        self.ensure_one()
        if not self.env.user.has_group('kprl_bonus.group_kprl_finance'):
            raise AccessError(_('Territory payout export is restricted to Finance / CEO.'))
        if not self.period_id:
            raise UserError(_('Select the quarter you want to download.'))
        if not self.region_count:
            raise UserError(_('There are no territory payouts for %s yet.')
                            % self.period_id.display_name)
        return {'type': 'ir.actions.act_url',
                'url': '/kprl/territory-payouts/xlsx?period_id=%d' % self.period_id.id,
                'target': 'self'}
