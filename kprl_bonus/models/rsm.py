from odoo import models, fields, api


class Rsm(models.Model):
    _name = 'kprl.rsm'
    _description = 'Regional Sales Manager'
    _rec_name = 'employee_id'

    employee_id = fields.Many2one('kprl.employee', string='RSM',
                                  help='Any employee can be chosen.',
                                  required=True)
    territory_ids = fields.Many2many('kprl.territory', string='Territories',
                                     compute='_compute_territories')
    total_target = fields.Float(string='Total Target', digits='Product Price',
                                compute='_compute_territories')
    is_active = fields.Boolean(string='Active', default=True)

    def _compute_territories(self):
        Payout = self.env['kprl.territory.payout'].sudo()
        for rec in self:
            terrs = Payout.search([('rsm_id', '=', rec.employee_id.id)]).mapped('territory_id')
            rec.territory_ids = terrs
            rec.total_target = sum(t.rsm_target for t in terrs)
