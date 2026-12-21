"""Eligible commission now pays the sales and retrieval parts independently.
Recompute the stored chain and rebuild the territory payout rows (which now
also carry retrievals)."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Line = env['kprl.territory.engine.lines']
    lines = Line.search([])
    for fname in ('eligible_commission', 'sub_base', 'sales_payout'):
        env.add_to_compute(Line._fields[fname], lines)
    lines.flush_recordset()
    env['kprl.territory.engine'].search([]).with_context(
        force_refresh=True).action_refresh_territory_payouts()
