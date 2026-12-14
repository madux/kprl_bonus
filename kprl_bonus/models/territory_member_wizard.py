from odoo import models, fields, api
from odoo.exceptions import UserError


class TerritoryAddMember(models.TransientModel):
    """Put an existing employee into a region as RSM / RSM+ASM / ASM
    (sets Region + Sales Role on the Employee Master)."""
    _name = 'kprl.territory.add.member'
    _description = 'Add RSM / ASM to a region'

    territory_id = fields.Many2one('kprl.territory', string='Region', required=True)
    employee_id = fields.Many2one('kprl.employee', string='Employee', required=True)
    sales_role = fields.Selection(
        [('rsm', 'RSM (regional manager)'), ('rsm_asm', 'RSM + ASM (also sells)'),
         ('asm', 'ASM (sales agent)')], string='Role in this region',
        required=True, default='asm')
    current_rsm = fields.Char(string='Current RSM', compute='_compute_current_rsm')

    @api.depends('territory_id')
    def _compute_current_rsm(self):
        for rec in self:
            rsm = self.env['kprl.employee'].search([
                ('territory_id', '=', rec.territory_id.id),
                ('sales_role', 'in', ('rsm', 'rsm_asm')), ('is_active', '=', True)])
            rec.current_rsm = ', '.join(rsm.mapped('name')) or 'None yet'

    def action_add(self):
        self.ensure_one()
        emp = self.employee_id
        if self.sales_role in ('rsm', 'rsm_asm'):
            other = self.env['kprl.employee'].search([
                ('territory_id', '=', self.territory_id.id),
                ('sales_role', 'in', ('rsm', 'rsm_asm')),
                ('is_active', '=', True), ('id', '!=', emp.id)])
            if other:
                raise UserError('%s already has an RSM (%s). A region has one RSM: '
                                'change that person to ASM first.' % (
                                    self.territory_id.name, ', '.join(other.mapped('name'))))
        vals = {'territory_id': self.territory_id.id, 'sales_role': self.sales_role,
                'is_sales': True}
        if not emp.track or emp.track == 'ops':
            vals['track'] = 'sales'
        emp.write(vals)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': 'Team updated', 'type': 'success',
                       'message': '%s is now %s of %s. Click Prepare Quarter to create '
                                  'their quarterly row.' % (
                                      emp.name, dict(self._fields['sales_role'].selection)[self.sales_role].split(' (')[0],
                                      self.territory_id.name),
                       'next': {'type': 'ir.actions.client', 'tag': 'reload'}},
        }
