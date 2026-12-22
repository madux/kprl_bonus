"""Restore the workbook rule Eligible = SalesGate x (CommSales + RetrGate x
CommRetr) (SALES ENGINE col S; the sales gate is the master gate), and make
every stored figure consistent again: KPI per workbook col X, national totals,
territory sums and territory payout rows are rebuilt in dependency order.
Approved / paid territory payouts are left untouched by the refresh."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    engines = env['kprl.territory.engine'].search([])
    engines._rebuild_stored()
    engines.with_context(force_refresh=True).action_refresh_territory_payouts()
