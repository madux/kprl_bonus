"""Option D rollout, step 2.

* The Q3-2026 period (the first quarter the CEO-approved rules apply to) is
  switched to Option D with the approved values: RSM / ASM sales gate starts
  at 55%, collection pot gated separately, 70% minimum collection, RSM
  own-sales credit 0.5 x ASM share, walk-in sales not added to national, and
  the approved rates (0.4% / 0.6%), role shares (9/8/5/22/56) and caps.
  Finance / CEO can change any of these on the period Control Panel; other
  periods stay on v31.
* (RSM+ASM people were already converted to RSM in the pre-migration and logged.)
* Sales Years per period is seeded from the Employee Master tenure for
  performance inputs that have none, so finance only corrects exceptions.
* All stored figures are rebuilt (approved / paid payouts untouched).
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Period = env['kprl.bonus.period']
    periods = Period.search([('name', 'ilike', 'Q3-2026')]) or Period.search(
        [('name', 'ilike', '2026-Q3')]) or Period.search([('name', 'ilike', 'Q3 2026')])
    for period in periods:
        for p in period.parameter_ids:
            vals = {
                'sales_rule_set': 'option_d', 'retrieval_leg': 'separate_after_floor',
                'retrieval_leg_sales_floor': 0.0, 'min_collection_for_any_bonus': 70.0,
                'rsm_own_sales_credit': 0.5, 'payout_round_places': 2,
                'include_walkin_in_national': False,
                # approved rates and role shares (spec A1)
                'sales_commission_rate': 0.4, 'retrieval_commission_rate': 0.6,
                'gm_poolshare_rate': 9.0, 'national_sm_pool': 8.0, 'head_technical_poolshare': 5.0,
                'rsm_pool_share': 22.0, 'asm_pool_share': 56.0,
                'g_leadership_premium': 1.2, 'g_individual_quarterly_cap': 2000000.0,
                'i4_stretch_individual_cap': 5000000.0,
                # approved gate thresholds (start / full) per role class
                'h1_top_mgmt_sales_floor': 50.0, 'b34_top_mgmt_min_sales_attainment': 75.0,
                'h4_top_mgmt_retrieval_floor': 65.0, 'b35_top_mgmt_min_retrieval_rate': 80.0,
                'h2_rsm_sales_floor': 55.0, 'b36_rsm_min_territory_sales_attainment': 80.0,
                'h5_rsm_retrieval_floor': 70.0, 'b37_rsm_min_territory_retrieval_rate': 80.0,
                'h3_asm_sales_floor': 55.0, 'b38_asm_min_personal_sales_attainment': 80.0,
                'h6_asm_retrieval_floor': 70.0, 'b39_asm_min_personal_retrieval_rate': 85.0,
            }
            _force_write(cr, p, vals)  # raw SQL: also works on locked (approved) configs
        _logger.info('Option D enabled for period %s', period.display_name)
    if not periods:
        _logger.warning('No Q3-2026 period found: set "Sales Rule Set" = Option D on the '
                        'period Control Panel by hand.')

    cr.execute("""UPDATE kprl_performance_input pi
                  SET sales_years = FLOOR(COALESCE(e.tenure_years, 0))
                  FROM kprl_employee e
                  WHERE e.id = pi.employee_id AND COALESCE(pi.sales_years, 0) = 0
                    AND e.sales_role IS NOT NULL AND e.sales_role <> 'none'""")
    cr.execute("""UPDATE kprl_territory_engine_lines l
                  SET sales_years = pi.sales_years, eligible_in_period = pi.eligible_in_period
                  FROM kprl_performance_input pi, kprl_territory_engine e
                  WHERE e.id = l.territory_engine_id AND pi.employee_id = l.employee_id
                    AND pi.period_id = e.period_id""")
    env.invalidate_all()
    engines = env['kprl.territory.engine'].search([])
    engines._sync_rates()  # engine commission rates follow the period Control Panel
    engines._rebuild_stored()
    engines.with_context(force_refresh=True).action_refresh_territory_payouts()


def _force_write(cr, rec, vals):
    cols = ', '.join('%s = %%s' % k for k in vals)
    cr.execute('UPDATE kprl_bonus_parameter SET %s WHERE id = %%s' % cols, list(vals.values()) + [rec.id])
    rec.invalidate_recordset()
