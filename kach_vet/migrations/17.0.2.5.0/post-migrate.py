"""Move Ask a Vet cases to the plan's lifecycle and the new case numbers."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    cr.execute("""
        UPDATE kach_vet_consultation
           SET state = CASE state WHEN 'new' THEN 'submitted' WHEN 'waiting' THEN 'awaiting' WHEN 'done' THEN 'closed' ELSE state END,
               urgency = CASE urgency WHEN 'normal' THEN 'routine' WHEN 'emergency' THEN 'urgent' ELSE urgency END,
               submitted_on = COALESCE(submitted_on, create_date),
               resolved_on = CASE WHEN state = 'done' THEN closed_on ELSE resolved_on END,
               awaiting_since = CASE WHEN state = 'waiting' THEN write_date ELSE awaiting_since END,
               outcome_summary = COALESCE(outcome_summary, CASE WHEN state = 'done' THEN COALESCE(recommendation, findings) END)
    """)
    cr.execute("UPDATE kach_vet_consultation SET urgency_user = urgency")
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["ir.sequence"].search([("code", "=", "kach_vet.consultation")]).write({"prefix": "KC-C-", "padding": 6})
