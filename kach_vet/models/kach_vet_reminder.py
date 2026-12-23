from datetime import timedelta

from odoo import _, api, fields, models

REMINDER_TYPES = [
    ("vaccination", "Vaccination"), ("deworming", "Deworming"), ("medication", "Medication"),
    ("follow_up", "Follow-up consultation"), ("appointment", "Appointment"), ("care", "Care activity"),
    ("other", "Other"),
]
NOTIFICATION_TYPES = [
    ("reminder", "Reminder"), ("consultation", "Consultation"), ("content", "New technical content"),
    ("product", "Product information"), ("order", "Order / delivery"), ("system", "Account"),
]


class KachVetReminder(models.Model):
    _name = "kach_vet.reminder"
    _description = "Care reminder"
    _order = "due_date, id"

    name = fields.Char(required=True)
    reminder_type = fields.Selection(REMINDER_TYPES, string="Type", required=True, default="care")
    due_date = fields.Date(required=True, index=True)
    notify_days_before = fields.Integer("Notify days before", default=2)
    partner_id = fields.Many2one("res.partner", "Owner", required=True, index=True)
    animal_id = fields.Many2one("kach_vet.animal", ondelete="cascade")
    farm_id = fields.Many2one("kach_vet.farm", ondelete="cascade")
    product_id = fields.Many2one("product.template", "Product")
    record_id = fields.Many2one("kach_vet.health.record", "From record", ondelete="set null")
    consultation_id = fields.Many2one("kach_vet.consultation", ondelete="set null")
    note = fields.Text()
    state = fields.Selection(
        [("scheduled", "Scheduled"), ("sent", "Sent"), ("done", "Done"), ("cancelled", "Cancelled")],
        default="scheduled", required=True, index=True)
    sent_on = fields.Datetime(readonly=True)
    done_on = fields.Date(readonly=True)
    overdue = fields.Boolean(compute="_compute_overdue", search="_search_overdue")

    @api.onchange("animal_id", "farm_id")
    def _onchange_subject(self):
        subject = self.animal_id or self.farm_id
        if subject:
            self.partner_id = subject.partner_id

    @api.depends("due_date", "state")
    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.overdue = rec.state in ("scheduled", "sent") and rec.due_date and rec.due_date < today

    def _search_overdue(self, operator, value):
        today = fields.Date.context_today(self)
        domain = [("state", "in", ("scheduled", "sent")), ("due_date", "<", today)]
        positive = (operator == "=" and value) or (operator == "!=" and not value)
        return domain if positive else ["!", "&"] + domain[:1] + domain[1:]

    def action_done(self):
        self.write({"state": "done", "done_on": fields.Date.context_today(self)})

    def action_cancel(self):
        self.write({"state": "cancelled"})

    def action_reset(self):
        self.write({"state": "scheduled", "sent_on": False, "done_on": False})

    def action_send_now(self):
        self._kach_vet_notify()

    def _kach_vet_notify(self):
        Notification = self.env["kach_vet.notification"].sudo()
        for rec in self:
            Notification.create({
                "partner_id": rec.partner_id.id,
                "title": rec.name,
                "body": _("Due on %s.") % fields.Date.to_string(rec.due_date) + (" " + rec.note if rec.note else ""),
                "notification_type": "reminder",
                "res_model": rec._name,
                "res_id": rec.id,
            })
        self.write({"state": "sent", "sent_on": fields.Datetime.now()})

    @api.model
    def _cron_kach_vet_reminders(self):
        """Daily: send every scheduled reminder whose notice window has opened."""
        today = fields.Date.context_today(self)
        todo = self.search([("state", "=", "scheduled"), ("due_date", "<=", today + timedelta(days=60))])
        todo.filtered(lambda r: r.due_date - timedelta(days=max(r.notify_days_before, 0)) <= today)._kach_vet_notify()


class KachVetNotification(models.Model):
    _name = "kach_vet.notification"
    _description = "App notification"
    _order = "create_date desc, id desc"

    partner_id = fields.Many2one("res.partner", "Customer", required=True, index=True, ondelete="cascade")
    title = fields.Char(required=True)
    body = fields.Text()
    notification_type = fields.Selection(NOTIFICATION_TYPES, string="Type", required=True, default="system")
    res_model = fields.Char("Related model", readonly=True)
    res_id = fields.Integer("Related record", readonly=True)
    is_read = fields.Boolean("Read", default=False, index=True)
    read_on = fields.Datetime(readonly=True)

    def action_mark_read(self):
        self.filtered(lambda n: not n.is_read).write({"is_read": True, "read_on": fields.Datetime.now()})
