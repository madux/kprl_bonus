from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class AnnualInput(models.Model):
    """The numbers of a year that people own (AIP inputs A and E, plus the
    pool rate and the profit gate). The AIP record only reads them."""
    _name = 'kprl.annual.input'
    _description = 'Annual Inputs (budget target, Board score, AIP settings)'
    _inherit = ['mail.thread']
    _order = 'year desc'
    _rec_name = 'year'

    year = fields.Char(string='Year', required=True, tracking=True,
                       help='Four digits, e.g. 2026.')
    annual_revenue_target = fields.Float(
        string='Annual Revenue Target', digits='Product Price', tracking=True,
        help='Entered by the Finance Director at the start of the year. It sizes the AIP pool.')
    budget_approved = fields.Boolean(
        string='Budget Approved (target locked)', tracking=True, copy=False,
        help='Set when the Board approves the budget. The target can then only be changed by the CEO.')
    budget_approved_by = fields.Many2one('res.users', string='Budget Approval Recorded By', readonly=True, copy=False)
    budget_approved_on = fields.Datetime(string='Budget Approval Recorded On', readonly=True, copy=False)
    aip_pool_rate = fields.Float(
        string='AIP Pool Rate', digits=(6, 5), default=0.002, tracking=True,
        help='Fraction of the annual revenue target (0.002 = 0.2%). 0.2% is the maximum; '
             'the CEO/MD may set a lower rate at year end.')
    aip_gate_threshold = fields.Float(
        string='AIP Profit Gate (EBITDA %)', digits=(5, 2), default=30.0, tracking=True,
        help='Full-year EBITDA margin needed for any AIP. Set each January; never below 30.')
    board_score = fields.Float(
        string='Board Strategic Score (0-1)', digits=(5, 4), tracking=True,
        help="The Board's score for the year's strategic objectives, entered by the CEO office "
             "after the Board's year-end review.")
    board_minute_ref = fields.Char(
        string='Board Minute Reference', tracking=True,
        help='Reference of the Board minute that records the score. The AIP stays incomplete without it.')

    _sql_constraints = [('year_unique', 'UNIQUE(year)', 'There is already an Annual Inputs record for this year.')]

    @api.constrains('year')
    def _check_year(self):
        for rec in self:
            if not (rec.year or '').isdigit() or len(rec.year) != 4:
                raise ValidationError(_('Year must be four digits, e.g. 2026.'))

    @api.constrains('aip_pool_rate', 'aip_gate_threshold', 'board_score', 'annual_revenue_target')
    def _check_ranges(self):
        for rec in self:
            if rec.aip_pool_rate <= 0.0 or rec.aip_pool_rate > 0.002 + 1e-12:
                raise ValidationError(_(
                    'AIP Pool Rate must be above 0 and at most 0.002 (0.2%%). You entered %s.') % rec.aip_pool_rate)
            if rec.aip_gate_threshold < 30.0:
                raise ValidationError(_('The AIP Profit Gate is never below 30%%. You entered %s.') % rec.aip_gate_threshold)
            if rec.board_score < 0.0 or rec.board_score > 1.0:
                raise ValidationError(_('The Board Strategic Score runs from 0 to 1 (e.g. 0.80). You entered %s.') % rec.board_score)
            if rec.annual_revenue_target < 0.0:
                raise ValidationError(_('The Annual Revenue Target cannot be negative.'))

    def _is_ceo(self):
        return self.env.su or self.env.user.has_group('kprl_bonus.group_kprl_ceo')

    def write(self, vals):
        if not self._is_ceo():
            if {'board_score', 'board_minute_ref', 'aip_pool_rate', 'aip_gate_threshold'} & set(vals):
                raise AccessError(_('Only the CEO office may enter the Board score, the Board minute '
                                    'reference, the AIP pool rate or the AIP profit gate.'))
            if 'annual_revenue_target' in vals and any(self.mapped('budget_approved')):
                raise AccessError(_('The budget is approved, so the Annual Revenue Target is locked. '
                                    'Only the CEO can change it.'))
            if vals.get('budget_approved') is False and any(self.mapped('budget_approved')):
                raise AccessError(_('Only the CEO can unlock an approved budget target.'))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        if not self._is_ceo():
            for vals in vals_list:
                if vals.get('board_score') or vals.get('board_minute_ref'):
                    raise AccessError(_('Only the CEO office may enter the Board score.'))
        return super().create(vals_list)

    def action_approve_budget(self):
        for rec in self:
            if not rec.annual_revenue_target:
                raise ValidationError(_('Enter the Annual Revenue Target before recording the budget approval.'))
            rec.write({'budget_approved': True, 'budget_approved_by': self.env.user.id,
                       'budget_approved_on': fields.Datetime.now()})
        return True

    def action_unlock_budget(self):
        if not self._is_ceo():
            raise AccessError(_('Only the CEO can unlock an approved budget target.'))
        self.write({'budget_approved': False})
        return True
