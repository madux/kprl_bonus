from odoo import models, fields, api


class Product(models.Model):
    _name = 'kprl.product'
    _description = 'Product SKU for Bonus Pool'
    _order = 'period_id, name'

    period_id = fields.Many2one(
        'kprl.bonus.period', string='Period', index=True,
        help='Quarter these SKU defaults apply to (Configuration > Bonus Periods). '
             'Leave empty only for legacy defaults that apply to every period.')
    category_id = fields.Many2one('product.category', string='Product Category')
    name = fields.Char(string='Product Name', required=True)
    code = fields.Char(string='SKU Code')
    category = fields.Char(string='Category')
    unit_price = fields.Float(
        string='Unit Price', digits='Product Price',
        help='Default used when this SKU is added to a Product Pool; editable per quarter.')
    sku_rate = fields.Float(
        string='SKU Rate (%)', digits=(8, 6),
        help='Share of revenue contributing to the bonus pool, stored as a fraction '
             '(0.005 = 0.50%). Default used when this SKU is added to a Product Pool; '
             'editable per quarter.')
    margin_pct = fields.Float(
        string='Margin (%)', digits=(8, 6),
        help='Gross margin as a fraction (0.38 = 38%). Informational, like the '
             'workbook PRODUCT POOL margin column; it does not change payouts.')
    is_active = fields.Boolean(string='Active', default=True)

    _sql_constraints = [
        ('name_period_unique', 'UNIQUE(name, period_id)',
         'This SKU already exists for the selected period!'),
    ]

    name_hint = fields.Char(compute='_compute_name_hint')

    @api.depends('name', 'period_id')
    def _compute_name_hint(self):
        """As the user types a SKU name, show matching existing SKUs so they
        reuse a name instead of creating a duplicate."""
        for rec in self:
            hint = False
            clean = ' '.join((rec.name or '').split())
            if len(clean) >= 2:
                origin = rec._origin.id
                domain = [('name', 'ilike', clean)]
                if origin:
                    domain.append(('id', '!=', origin))
                similar = self.search(domain, limit=8)
                if similar:
                    exact = similar.filtered(
                        lambda s: s.name.strip().lower() == clean.lower()
                        and s.period_id == rec.period_id)
                    names = ', '.join(
                        '%s (%s)' % (s.name, s.period_id.display_name or 'no period')
                        for s in similar)
                    if exact:
                        hint = ('"%s" already exists for this period. Open the '
                                'existing SKU instead of creating a new one.' % clean)
                    else:
                        hint = 'Similar SKUs already exist: %s' % names
            rec.name_hint = hint

    def action_copy_to_period(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Copy SKUs to Period',
            'res_model': 'kprl.product.copy.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_product_ids': [(6, 0, self.ids)]},
        }


class ProductCopyWizard(models.TransientModel):
    _name = 'kprl.product.copy.wizard'
    _description = 'Copy Product SKUs to another period'

    product_ids = fields.Many2many('kprl.product', string='SKUs to copy')
    period_id = fields.Many2one('kprl.bonus.period', string='Copy To Period',
                                required=True)

    def action_copy(self):
        self.ensure_one()
        Product = self.env['kprl.product']
        created = skipped = 0
        for sku in self.product_ids:
            exists = Product.search_count([
                ('name', '=', sku.name), ('period_id', '=', self.period_id.id)])
            if exists:
                skipped += 1
                continue
            sku.copy({'period_id': self.period_id.id})
            created += 1
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': 'SKUs copied',
                'message': '%d copied to %s, %d already existed.' % (
                    created, self.period_id.display_name, skipped),
                'type': 'success' if created else 'warning',
                'next': {'type': 'ir.actions.act_window_close'}},
        }
