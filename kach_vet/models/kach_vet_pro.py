"""What the professional dashboard needs beyond the case itself (plan "Professional dashboard"):
canned replies, KPRL's list of notifiable diseases, and flagging a case for reporting."""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .kach_vet_consultation import MESSAGE_LENGTH, URGENCY

MAX_REMIND_DAYS = 60


class KachVetCannedReply(models.Model):
    _name = "kach_vet.canned.reply"
    _description = "Canned reply"
    _order = "shortcut"

    shortcut = fields.Char(required=True, help="What a professional types after / in the reply box.")
    body = fields.Text("Reply", required=True)
    active = fields.Boolean(default=True)

    _sql_constraints = [("shortcut_uniq", "unique(shortcut)", "This shortcut is already used.")]

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._kach_vet_tidy(vals) for vals in vals_list])

    def write(self, vals):
        return super().write(self._kach_vet_tidy(vals))

    @api.model
    def _kach_vet_tidy(self, vals):
        if vals.get("shortcut"):
            vals = dict(vals, shortcut="-".join(vals["shortcut"].strip().lstrip("/").lower().split()))
        return vals


class KachVetDisease(models.Model):
    _name = "kach_vet.disease"
    _description = "Notifiable disease"
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_disease_species_rel", string="Species",
                                   help="Empty: shown for every species.")
    checks = fields.Text("Checklist", help="One check per line. Shown to the professional on a case.")
    active = fields.Boolean(default=True)

    def _kach_vet_checks(self):
        self.ensure_one()
        return [line.strip() for line in (self.checks or "").splitlines() if line.strip()]


class KachVetConsultation(models.Model):
    _inherit = "kach_vet.consultation"

    disease_id = fields.Many2one("kach_vet.disease", "Suspected notifiable disease", readonly=True, copy=False, ondelete="restrict")
    flagged_on = fields.Datetime("Flagged for reporting", readonly=True, copy=False)
    flagged_by_id = fields.Many2one("res.users", "Flagged by", readonly=True, copy=False)

    def _kach_vet_managers(self):
        return self.env.ref("kach_vet.group_kach_vet_manager").sudo().users

    def _kach_vet_note(self, body):
        return self._post("professional", body[:MESSAGE_LENGTH], is_internal=True)

    def _kach_vet_assign(self, employee, reason=""):
        """Hand the case to a professional. A case that already has one needs a reason."""
        self.ensure_one()
        before = self.vet_id
        if before == employee:
            raise UserError(_("%s already has this case.") % employee.name)
        if before and not reason:
            raise UserError(_("Give a reason for reassigning the case."))
        self.write({"vet_id": employee.id})
        text = _("Reassigned from %(old)s to %(new)s.", old=before.name, new=employee.name) if before \
            else _("Assigned to %s.") % employee.name
        self._kach_vet_note("%s %s" % (text, reason) if reason else text)

    def _kach_vet_set_urgency(self, urgency):
        self.ensure_one()
        labels = dict(URGENCY)
        if urgency == self.urgency:
            return
        text = _("Urgency changed from %(old)s to %(new)s.", old=labels[self.urgency], new=labels[urgency])
        self.write({"urgency": urgency})
        self._kach_vet_note(text)

    def _kach_vet_escalate(self, reason):
        self.ensure_one()
        self.write({"escalated_on": fields.Datetime.now()})
        self._kach_vet_note(_("Escalated to senior. %s") % reason)
        (self._kach_vet_managers() - self.env.user).partner_id._kach_vet_notify(
            _("Case %s needs a senior") % self.name, reason, self, "case")

    def _kach_vet_flag(self, disease, checks):
        """Tell the technical managers that a notifiable disease is suspected."""
        self.ensure_one()
        self.write({"disease_id": disease.id, "flagged_on": fields.Datetime.now(), "flagged_by_id": self.env.uid})
        self._kach_vet_note("\n".join([_("Flagged for reporting: suspected %s.") % disease.name] + ["✓ %s" % c for c in checks]))
        self.env["kach_vet.audit"]._kach_vet_log("case_flag", self, {"disease": disease.name})
        self._kach_vet_managers().partner_id._kach_vet_notify(
            _("Suspected %(disease)s: case %(case)s", disease=disease.name, case=self.name), self.subject or "", self, "case")


class KachVetConsultationMessage(models.Model):
    _inherit = "kach_vet.consultation.message"

    product_id = fields.Many2one("product.template", "Product card", readonly=True)


class KachVetPrescription(models.Model):
    _inherit = "kach_vet.prescription"

    remind_days = fields.Integer("Remind daily (days)", help="0: no reminders. Otherwise the customer gets one reminder a day, "
                                 "for this many days, from the day after it is sent.")

    @api.constrains("remind_days")
    def _check_remind_days(self):
        if any(not 0 <= line.remind_days <= MAX_REMIND_DAYS for line in self):
            raise UserError(_("Reminders can run for up to %s days.") % MAX_REMIND_DAYS)

    def _kach_vet_remind(self):
        """One reminder a day, so a missed day does not stop the ones after it."""
        today = fields.Date.context_today(self.with_context(tz="Africa/Lagos"))
        rows = []
        for line in self.filtered("remind_days"):
            case = line.consultation_id
            name = line.product_id.name or line.description
            about = case.animal_id.name or case.unit_id.name
            text = [line.description if line.description != name else "", line.dose, line.frequency]
            rows += [{
                "name": "%s · %s" % (name, about) if about else name, "reminder_type": "medication", "source": "vet",
                "due_date": today + timedelta(days=day), "remind_1d": False, "partner_id": case.partner_id.id,
                "animal_id": case.animal_id.id, "farm_id": case.farm_id.id if not case.animal_id else False,
                "unit_id": case.unit_id.id, "consultation_id": case.id, "product_id": line.product_id.id,
                "note": "\n".join(t for t in text if t) or False,
            } for day in range(1, line.remind_days + 1)]
        # sudo: the recommendation was permitted; the customer owns the reminders and can change or stop them
        return self.env["kach_vet.reminder"].sudo().create(rows)


