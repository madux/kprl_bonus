from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import kach_vet_utils as u

STATES = [
    ("new", "New"), ("assigned", "Assigned"), ("in_progress", "In progress"),
    ("waiting", "Waiting customer"), ("done", "Done"), ("cancelled", "Cancelled"),
]
STATE_COLOUR = {"new": "violet", "assigned": "blue", "in_progress": "blue", "waiting": "amber", "done": "green",
                "cancelled": "grey"}
URGENCY = [("normal", "Normal"), ("urgent", "Urgent"), ("emergency", "Emergency")]
URGENCY_COLOUR = {"normal": "grey", "urgent": "amber", "emergency": "red"}


class KachVetConsultation(models.Model):
    _name = "kach_vet.consultation"
    _description = "Ask a Vet consultation"
    _order = "create_date desc, id desc"

    name = fields.Char("Reference", default="New", readonly=True, copy=False)
    partner_id = fields.Many2one("res.partner", "Customer", required=True, index=True,
                                 domain="[('kach_vet_type', '!=', False)]")
    request_type = fields.Selection([("vet", "Veterinary advice"), ("technical", "Technical / product support")],
                                    default="vet", required=True)
    animal_id = fields.Many2one("kach_vet.animal", domain="[('partner_id', '=', partner_id)]")
    farm_id = fields.Many2one("kach_vet.farm", domain="[('partner_id', '=', partner_id)]")
    species_id = fields.Many2one("kach_vet.species", compute="_compute_species", store=True)
    subject = fields.Char(required=True)
    description = fields.Text("Problem described", required=True)
    urgency = fields.Selection(URGENCY, default="normal", required=True, index=True)
    channel = fields.Selection([("chat", "Chat"), ("voice", "Voice call"), ("video", "Video call"), ("visit", "Farm visit")],
                               default="chat", required=True)
    source = fields.Selection([("app", "Mobile app"), ("backoffice", "Back office"), ("phone", "Phone"),
                               ("ai_escalation", "Escalated from AI assistant")], default="backoffice", required=True)
    product_id = fields.Many2one("product.template", "About product", domain="[('kach_vet_is_vet_product', '=', True)]",
                                 help="Set when the customer asked from a product page.")
    state = fields.Selection(STATES, default="new", required=True, index=True, copy=False, group_expand="_expand_states")
    vet_id = fields.Many2one("hr.employee", "Assigned professional", domain="[('kach_vet_is_vet', '=', True)]", index=True)
    assigned_on = fields.Datetime(readonly=True, copy=False)
    first_reply_on = fields.Datetime(readonly=True, copy=False)
    closed_on = fields.Datetime(readonly=True, copy=False)
    response_hours = fields.Float("First reply (hours)", compute="_compute_response", store=True)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_consultation_attachment_rel",
                                      string="Photos / videos / documents")
    message_ids = fields.One2many("kach_vet.consultation.message", "consultation_id", "Conversation")
    reply_text = fields.Text("Reply")
    findings = fields.Text("Findings")
    diagnosis = fields.Char("Diagnosis / conclusion")
    recommendation = fields.Text("Recommendation")
    prescription_ids = fields.One2many("kach_vet.prescription", "consultation_id", "Prescription / products")
    follow_up_date = fields.Date("Follow-up on")
    record_id = fields.Many2one("kach_vet.health.record", "History entry", readonly=True, copy=False)
    message_count = fields.Integer(compute="_compute_message_count")
    preview = fields.Html(compute="_compute_preview", sanitize=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = self.env["ir.sequence"].next_by_code("kach_vet.consultation") or "New"
            if vals.get("vet_id") and not vals.get("state"):
                vals.update(state="assigned", assigned_on=fields.Datetime.now())
        recs = super().create(vals_list)
        for rec in recs:
            rec._post("system", _("Request received. A KPRL professional will review it."))
        return recs

    def write(self, vals):
        if vals.get("vet_id"):
            for rec in self.filtered(lambda c: c.state == "new"):
                super(KachVetConsultation, rec).write({"state": "assigned", "assigned_on": fields.Datetime.now()})
        return super().write(vals)

    def _expand_states(self, states, domain, order):
        return [key for key, _label in STATES]

    @api.depends("animal_id.species_id", "farm_id.species_id")
    def _compute_species(self):
        for rec in self:
            rec.species_id = (rec.animal_id or rec.farm_id).species_id

    @api.depends("create_date", "first_reply_on")
    def _compute_response(self):
        for rec in self:
            if rec.create_date and rec.first_reply_on:
                rec.response_hours = (rec.first_reply_on - rec.create_date).total_seconds() / 3600.0
            else:
                rec.response_hours = 0.0

    def _compute_message_count(self):
        for rec in self:
            rec.message_count = len(rec.message_ids)

    # ------------------------------------------------------------------ messages
    def _post(self, author_kind, body, attachments=None, notify=False):
        self.ensure_one()
        msg = self.env["kach_vet.consultation.message"].sudo().create({
            "consultation_id": self.id, "author_kind": author_kind, "body": body,
            "employee_id": self.env.user.employee_id.id if author_kind == "professional" else False,
            "attachment_ids": [(6, 0, attachments.ids)] if attachments else False,
        })
        if notify:
            self.env["kach_vet.notification"].sudo().create({
                "partner_id": self.partner_id.id, "title": _("%s: new reply") % self.name, "body": body[:240],
                "notification_type": "consultation", "res_model": self._name, "res_id": self.id,
            })
        return msg

    def action_send_reply(self):
        for rec in self:
            if not (rec.reply_text or "").strip():
                raise UserError(_("Write a reply first."))
            if rec.state in ("done", "cancelled"):
                raise UserError(_("Reopen the consultation before replying."))
            rec._post("professional", rec.reply_text.strip(), notify=True)
            vals = {"reply_text": False}
            if not rec.first_reply_on:
                vals["first_reply_on"] = fields.Datetime.now()
            if rec.state in ("new", "assigned"):
                vals["state"] = "in_progress"
            rec.write(vals)

    def _kach_vet_customer_message(self, body, attachments=None):
        """Called by the API when the customer writes."""
        self.ensure_one()
        msg = self._post("customer", body, attachments)
        if self.state == "waiting":
            self.state = "in_progress"
        return msg

    # ------------------------------------------------------------------ workflow
    def action_take(self):
        emp = self.env.user.employee_id
        if not emp or not emp.kach_vet_is_vet:
            raise UserError(_("Your employee record is not marked as a VetCare professional."))
        self.write({"vet_id": emp.id})

    def action_start(self):
        self.filtered(lambda c: c.state in ("new", "assigned", "waiting")).write({"state": "in_progress"})

    def action_wait(self):
        self.write({"state": "waiting"})

    def action_done(self):
        for rec in self:
            if not rec.vet_id:
                raise UserError(_("Assign a professional before closing %s.") % rec.name)
            if not (rec.findings or rec.recommendation):
                raise UserError(_("Record the findings or recommendation before closing %s.") % rec.name)
            rec._kach_vet_to_history()
            rec.write({"state": "done", "closed_on": fields.Datetime.now()})
            rec._post("system", _("Consultation closed. The outcome is saved in the health history."), notify=True)

    def action_cancel(self):
        self.write({"state": "cancelled", "closed_on": fields.Datetime.now()})

    def action_reopen(self):
        self.write({"state": "in_progress", "closed_on": False})

    def _kach_vet_to_history(self):
        """The case becomes part of the animal / farm history; follow-up becomes a reminder."""
        self.ensure_one()
        if not (self.animal_id or self.farm_id):
            return
        vals = {
            "record_type": "consultation", "date": fields.Date.context_today(self),
            "animal_id": self.animal_id.id, "farm_id": self.farm_id.id if not self.animal_id else False,
            "condition": self.diagnosis or self.subject,
            "notes": "\n\n".join(x for x in (self.findings, self.recommendation) if x),
            "product_id": self.prescription_ids[:1].product_id.id,
            "done_by_id": self.vet_id.id, "consultation_id": self.id,
            "next_due_date": self.follow_up_date,
        }
        if self.record_id:
            self.record_id.write(vals)
        else:
            self.record_id = self.env["kach_vet.health.record"].create(vals)
        if self.record_id.reminder_id:
            self.record_id.reminder_id.consultation_id = self.id

    @api.depends("name", "partner_id", "subject", "description", "urgency", "state", "vet_id", "animal_id", "farm_id",
                 "message_ids", "create_date", "assigned_on", "first_reply_on", "closed_on", "diagnosis", "follow_up_date")
    def _compute_preview(self):
        states, urg = dict(STATES), dict(URGENCY)
        for rec in self:
            subject = rec.animal_id or rec.farm_id
            out = u.head(rec.name, u.status(states.get(rec.state), STATE_COLOUR.get(rec.state)), rec.partner_id.name)
            out += u.tags_row([u.tag(urg.get(rec.urgency), URGENCY_COLOUR.get(rec.urgency)),
                               u.tag(subject.species_id.name, "rose"), u.tag(subject.name)])
            if rec.urgency == "emergency" and rec.state not in ("done", "cancelled"):
                out += u.banner("Emergency: reply or call the customer now.", "red")
            if subject._name == "kach_vet.animal" and subject.allergies:
                out += u.banner("Allergies: %s" % subject.allergies, "amber")
            out += u.lines([
                ("Assigned to", rec.vet_id.name),
                ("Messages", len(rec.message_ids)),
                ("Diagnosis", rec.diagnosis),
                ("Follow-up", rec.follow_up_date and fields.Date.to_string(rec.follow_up_date)),
            ])
            s = rec.state
            dt = lambda v: fields.Datetime.to_string(v)[:16] if v else ""
            out += u.section("Progress")
            out += u.timeline([
                ("Submitted", dt(rec.create_date), "ok"),
                ("Assigned", dt(rec.assigned_on), "ok" if rec.assigned_on else "cur" if s == "new" else ""),
                ("First reply", dt(rec.first_reply_on), "ok" if rec.first_reply_on else "cur" if s == "assigned" else ""),
                ("Closed" if s != "cancelled" else "Cancelled", dt(rec.closed_on),
                 "ok" if s == "done" else "no" if s == "cancelled" else ""),
            ])
            if subject:
                out += u.section("Recent history")
                out += u.bullets(["%s · %s" % (fields.Date.to_string(r.date), r.summary)
                                  for r in subject.record_ids.sorted("date", reverse=True)[:5]], "No history yet")
            out += u.Markup('<div class="kach_vet_tiny kach_vet_muted kach_vet_mt">{}</div>').format(
                "Professional advice is given by KPRL veterinarians and technical staff, never by the AI assistant.")
            rec.preview = out


class KachVetConsultationMessage(models.Model):
    _name = "kach_vet.consultation.message"
    _description = "Consultation message"
    _order = "create_date, id"

    consultation_id = fields.Many2one("kach_vet.consultation", required=True, ondelete="cascade", index=True)
    author_kind = fields.Selection([("customer", "Customer"), ("professional", "KPRL professional"),
                                    ("system", "System")], required=True, default="professional")
    employee_id = fields.Many2one("hr.employee", "Professional")
    body = fields.Text(required=True)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_message_attachment_rel", string="Attachments")


class KachVetPrescription(models.Model):
    _name = "kach_vet.prescription"
    _description = "Consultation prescription / product line"
    _order = "sequence, id"

    consultation_id = fields.Many2one("kach_vet.consultation", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.template", "Product", domain="[('kach_vet_is_vet_product', '=', True)]")
    description = fields.Char("Medicine / instruction", required=True)
    dose = fields.Char()
    frequency = fields.Char()
    duration = fields.Char()

    @api.onchange("product_id")
    def _onchange_product(self):
        if self.product_id:
            self.description = self.product_id.name
            self.dose = (self.product_id.kach_vet_dosage or "")[:120]
