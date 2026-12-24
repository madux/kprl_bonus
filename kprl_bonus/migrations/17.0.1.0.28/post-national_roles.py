"""National roles (GM / NSM / Head Tech) fix.

* Every period's Control Panel is put on the approved rules of the spec
  ("KPRL sales bonus rules: developer specification", CEO/MD approved
  22 Dec 2026): pots gated separately, 70% minimum collection, RSM own-sales
  credit 0.5 x ASM share, and the approved gate thresholds. Rates, shares and
  caps are left as Finance set them. The quarter no longer decides the rules.
* The old all-or-nothing walk-in switch becomes the three per-role boxes the
  CEO owns (switch on -> all three ticked, so results do not change).
* Every Sales Engine is rebuilt in dependency order (the national inputs and
  the payout totals are now separate computes), territory payouts and the
  Staff Payout display values are refreshed. Approved / paid rows are frozen.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

RULES = {
    'sales_rule_set': 'option_d', 'retrieval_leg': 'separate_after_floor',
    'retrieval_leg_sales_floor': 0.0, 'min_collection_for_any_bonus': 70.0,
    'rsm_own_sales_credit': 0.5, 'payout_round_places': 2,
    # approved gate thresholds (start / full), spec A1
    'h1_top_mgmt_sales_floor': 50.0, 'b34_top_mgmt_min_sales_attainment': 75.0,
    'h4_top_mgmt_retrieval_floor': 65.0, 'b35_top_mgmt_min_retrieval_rate': 80.0,
    'h2_rsm_sales_floor': 55.0, 'b36_rsm_min_territory_sales_attainment': 80.0,
    'h5_rsm_retrieval_floor': 70.0, 'b37_rsm_min_territory_retrieval_rate': 80.0,
    'h3_asm_sales_floor': 55.0, 'b38_asm_min_personal_sales_attainment': 80.0,
    'h6_asm_retrieval_floor': 70.0, 'b39_asm_min_personal_retrieval_rate': 85.0,
}


def migrate(cr, version):
    cols = ', '.join('%s = %%s' % k for k in RULES)
    cr.execute('UPDATE kprl_bonus_parameter SET %s' % cols, list(RULES.values()))
    cr.execute("""UPDATE kprl_bonus_parameter
                  SET walkin_benefit_gm = TRUE, walkin_benefit_nsm = TRUE,
                      walkin_benefit_headtech = TRUE
                  WHERE include_walkin_in_national IS TRUE""")
    env = api.Environment(cr, SUPERUSER_ID, {})
    env.invalidate_all()
    engines = env['kprl.territory.engine'].search([])
    engines._sync_rates()
    for engine in engines:
        engine.kprl_employee_engine_line_ids.action_refresh_inputs()
    engines._rebuild_stored()
    engines.with_context(force_refresh=True).action_refresh_territory_payouts()
    _logger.info('Approved sales rules applied to all periods; %d sales engine(s) rebuilt',
                 len(engines))
