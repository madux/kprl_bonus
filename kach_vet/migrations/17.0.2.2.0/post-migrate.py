"""Reminders gain times and offsets; in-app notifications move onto Odoo's mail.notification."""
from markupsafe import Markup

from odoo import SUPERUSER_ID, api

KINDS = {"reminder": "reminder", "consultation": "case", "content": "content"}


def _exists(cr, table, column):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, column))
    return bool(cr.fetchone())


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref("kach_vet.cron_kach_vet_reminders", raise_if_not_found=False)
    if cron:
        cron.write({"interval_number": 15, "interval_type": "minutes"})

    Reminder = env["kach_vet.reminder"]
    if _exists(cr, "kach_vet_reminder", "notify_days_before"):
        cr.execute("""UPDATE kach_vet_reminder SET remind_1d = coalesce(notify_days_before, 0) IN (1, 2),
                                                   remind_3d = coalesce(notify_days_before, 0) >= 3""")
    cr.execute("UPDATE kach_vet_reminder SET last_notified_at = sent_on WHERE sent_on IS NOT NULL")  # never resend
    Reminder.invalidate_model()
    reminders = Reminder.search([])
    env.add_to_compute(Reminder._fields["next_notify_at"], reminders)
    reminders.flush_recordset(["next_notify_at"])

    if not _exists(cr, "kach_vet_notification", "partner_id"):
        return
    cr.execute("""SELECT partner_id, title, body, notification_type, res_model, res_id, is_read, create_date
                    FROM kach_vet_notification ORDER BY id""")
    for partner_id, title, body, kind, res_model, res_id, is_read, created in cr.fetchall():
        record = env[res_model].browse(res_id).exists() if res_model in env and res_id else None
        message = env["res.partner"].browse(partner_id)._kach_vet_notify(
            title, Markup.escape(body or ""), record or None, KINDS.get(kind, "system"))
        if message:
            message.date = created
            message.notification_ids.write({"is_read": bool(is_read)})
