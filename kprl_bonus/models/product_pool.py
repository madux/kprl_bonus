from odoo import models, fields, api


class ProductPool(models.Model):
    _name = 'kprl.product.pool'
    _description = 'Product Pool Contribution'
    _rec_name = 'product_id'

    product_id = fields.Many2one(
        'kprl.product', string='Product', required=True,
        domain="[('is_active', '=', True), '|', ('period_id', '=', period_id), ('period_id', '=', False)]",
        help='Pick from Configuration > Product SKUs for this period.')
    period_id = fields.Many2one('kprl.bonus.period', string='Period',
                                required=True)
    quantity_units = fields.Float(string='Quantity Units', digits='Product UoM',
                                group_operator=False)
    unit_price = fields.Float(string='Unit Price', digits='Product Price',
                              group_operator=False)
    # Stored as a fraction (0.005 = 0.50%), same as the workbook PRODUCT POOL sheet.
    sku_rate = fields.Float(string='SKU Rate (%)', digits=(8, 6),
                            group_operator=False)
    # Workbook PRODUCT POOL column H: informational, stored as a fraction.
    margin_pct = fields.Float(string='Margin (%)', digits=(8, 6),
                              group_operator=False)
    category = fields.Char(related='product_id.category', string='Category',
                           readonly=True)
    quantity_revenue = fields.Float(string='Quantity Revenue',
                                    digits='Product Price',
                                    compute='_compute_revenue', store=True,
                                    group_operator=False)
    pool_contribution = fields.Float(string='Pool Contribution',
                                     digits='Product Price',
                                     compute='_compute_pool_contrib', store=True)

    quarterly_revenue = fields.Float(string='Quarterly Revenue', digits=(5, 2), compute='_compute_quarterly_revenue')

    _sql_constraints = [
        ('product_period_unique', 'UNIQUE(product_id, period_id)',
         'A product can only have one pool entry per period!'),
    ]

    @api.depends('quantity_units', 'unit_price')
    def _compute_revenue(self):
        for rec in self:
            rec.quantity_revenue = rec.quantity_units * rec.unit_price

    @api.depends('quantity_revenue', 'sku_rate')
    def _compute_pool_contrib(self):
        for rec in self:
            rec.pool_contribution = rec.quantity_revenue * rec.sku_rate

    @api.depends('quantity_units', 'unit_price')
    def _compute_quarterly_revenue(self):
        for record in self:
            record.quarterly_revenue = record.quantity_units * record.unit_price

    @api.onchange('product_id')
    def _onchange_product_id(self):
        # Product SKUs is the master: fill defaults, still editable per quarter.
        if self.product_id:
            self.unit_price = self.product_id.unit_price
            self.sku_rate = self.product_id.sku_rate
            self.margin_pct = self.product_id.margin_pct

    # Keep live engine runs' pool figures in step with the pool rows so the
    # Bonus Engine never shows a stale total after rows are added/edited.
    @api.model
    def _sync_engine_pool(self, periods):
        for period in periods:
            params = period.parameter_ids[:1]
            if params and params.l1_pool_funding_method == 'ebitda':
                continue
            engines = self.env['kprl.bonus.engine'].sudo().search([
                ('period_id', '=', period.id), ('state', '!=', 'finalized')])
            if engines:
                lines = period.product_pool_ids
                engines.write({
                    'pool_contribution': sum(lines.mapped('pool_contribution')),
                    'quarterly_revenue': sum(lines.mapped('quantity_revenue')),
                })

    @api.model_create_multi
    def create(self, vals_list):
        Product = self.env['kprl.product']
        for vals in vals_list:
            product = Product.browse(vals.get('product_id'))
            if product:
                for fname in ('unit_price', 'sku_rate', 'margin_pct'):
                    if fname not in vals:
                        vals[fname] = product[fname]
        records = super().create(vals_list)
        self._sync_engine_pool(records.mapped('period_id'))
        return records

    def write(self, vals):
        periods = self.mapped('period_id')
        res = super().write(vals)
        self._sync_engine_pool(periods | self.mapped('period_id'))
        return res

    def unlink(self):
        periods = self.mapped('period_id')
        res = super().unlink()
        self._sync_engine_pool(periods)
        return res
