from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError


class PayoutExportWizard(models.TransientModel):
    _name = 'kprl.payout.export.wizard'
    _description = 'Download Staff Payouts by Quarter'

    period_id = fields.Many2one('kprl.bonus.period', string='Quarter', required=True)
    staff_count = fields.Integer(string='Staff in this quarter', compute='_compute_staff_count')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        period_id = False
        # period the list was filtered to, if any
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
    def _compute_staff_count(self):
        Payout = self.env['kprl.bonus.payout']
        for wiz in self:
            wiz.staff_count = Payout.search_count([('period_id', '=', wiz.period_id.id)]) if wiz.period_id else 0

    def action_download(self):
        self.ensure_one()
        if not self.env.user.has_group('kprl_bonus.group_kprl_finance'):
            raise AccessError(_('Staff payout export is restricted to Finance / CEO.'))
        if not self.staff_count:
            raise UserError(_('There are no staff payouts for %s yet.') % self.period_id.display_name)
        return {'type': 'ir.actions.act_url',
                'url': '/kprl/payouts/xlsx?period_id=%d' % self.period_id.id,
                'target': 'self'}
