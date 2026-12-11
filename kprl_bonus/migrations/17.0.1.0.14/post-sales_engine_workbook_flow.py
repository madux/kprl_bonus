"""Backfill role/territory on engine lines, refresh inputs and build the
computed Territory Payout rows (workbook SALES ENGINE / DASHBOARD flow)."""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for engine in env['kprl.territory.engine'].search([]):
        engine.action_load_role_shares()
        engine.kprl_employee_engine_line_ids.action_refresh_inputs()
        engine.action_refresh_territory_payouts()
