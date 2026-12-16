from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    """Revenue and GMP scorecard scores are now automatic; recompute the
    stored values (and the scorecard total / GMP gate) for existing periods."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    params = env['kprl.bonus.parameter'].search([])
    if not params:
        return
    fields = params._fields
    for name in ('l_score_rev_score', 'l_score_gmp_score',
                 'company_scorecard_total', 'base_bonus_pool',
                 'profitability_gate_factor', 'gmp_gate_factor',
                 'funded_pool_after_both_gate'):
        env.add_to_compute(fields[name], params)
    env.flush_all()
