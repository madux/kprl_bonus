from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.http import request

from . import kach_vet_utils as u

# the plan's case lifecycle
STATES = [
    ("draft", "Draft"), ("submitted", "Submitted"), ("triaged", "Triaged"), ("assigned", "Assigned"),
    ("in_progress", "In progress"), ("awaiting", "Awaiting customer"), ("resolved", "Resolved"), ("closed", "Closed"),
    ("cancelled", "Cancelled"),
]
OPEN = ("submitted", "triaged", "assigned", "in_progress", "awaiting")
DONE = ("resolved", "closed", "cancelled")
STATE_COLOUR = {"draft": "grey", "submitted": "violet", "triaged": "violet", "assigned": "blue", "in_progress": "blue",
                "awaiting": "amber", "resolved": "green", "closed": "green", "cancelled": "grey"}
URGENCY = [("routine", "Routine"), ("soon", "Within 24 hours"), ("urgent", "Urgent")]
URGENCY_COLOUR = {"routine": "grey", "soon": "amber", "urgent": "red"}
CATEGORY = [("sick", "Sick animal"), ("vaccination", "Vaccination advice"), ("product", "Product use"),
            ("nutrition", "Nutrition"), ("reproduction", "Reproduction"), ("farm", "Farm management"), ("other", "Other")]
ONSET = [("today", "Today"), ("days_1_3", "1–3 days ago"), ("days_4_7", "4–7 days ago"), ("week_plus", "Over a week ago")]
OUTCOMES = [("advice", "Advice given"), ("treatment", "Treatment recommended"), ("farm_visit", "Farm visit needed"),
            ("local_vet", "Referred to local vet"), ("no_action", "No action"), ("out_of_scope", "Out of scope"),
            ("no_reply", "No reply received")]
QUEUES = [("poultry", "Poultry"), ("ruminants", "Ruminants"), ("pigs", "Pigs"), ("companion", "Companion animals"),
          ("products", "Products")]
SPECIES_QUEUE = {"poultry": "poultry", "cattle": "ruminants", "goat": "ruminants", "sheep": "ruminants", "pig": "pigs",
                 "dog": "companion", "cat": "companion", "rabbit": "companion"}
OUTCOME_LENGTH = 30
MESSAGE_LENGTH = 4000
REOPEN_DAYS = 7
NUDGE_HOURS = (24, 48)
NO_REPLY_HOURS = 72
# first-response targets; each can be changed with a kach_vet.sla_* system parameter
SLA = {"urgent_hours": 1.0, "soon_hours": 4.0, "routine_days": 1.0}
# when an unclaimed case is escalated
CLAIM = {"urgent_minutes": 30.0, "soon_hours": 3.0}


class KachVetConsultation(models.Model):
    _name = "kach_vet.consultation"
    _description = "Ask a Vet consultation"
    _order = "create_date desc, id desc"

    name = fields.Char("Reference", default="New", readonly=True, copy=False)
    partner_id = fields.Many2one("res.partner", "Customer", required=True, index=True,
                                 domain="[('kach_vet_type', '!=', False)]")
    request_type = fields.Selection([("vet", "Veterinary advice"), ("technical", "Technical / product support")],
                                    default="vet", required=True)
    category = fields.Selection(CATEGORY)
    animal_id = fields.Many2one("kach_vet.animal", domain="[('partner_id', '=', partner_id)]")
    farm_id = fields.Many2one("kach_vet.farm", domain="[('partner_id', '=', partner_id)]")
    unit_id = fields.Many2one("kach_vet.unit", "Flock / herd", domain="[('farm_id', '=', farm_id)]")
    species_id = fields.Many2one("kach_vet.species", compute="_compute_species", store=True)
    queue = fields.Selection(QUEUES, compute="_compute_queue", store=True, index=True)
    subject = fields.Char("Short title")
    description = fields.Text("Problem described")
    symptom_ids = fields.Many2many("kach_vet.symptom", "kach_vet_consultation_symptom_rel", string="Symptoms")
    onset = fields.Selection(ONSET, "Started")
    affected_count = fields.Integer("Number affected")
    dead_count = fields.Integer("Number dead")
    urgency_user = fields.Selection(URGENCY, "Urgency (customer)", default="routine")
    urgency = fields.Selection(URGENCY, "Urgency", default="routine", required=True, index=True,
                               help="Set by staff at triage; starts as what the customer chose.")
    consent_history = fields.Boolean("Health history shared", readonly=True)
    channel = fields.Selection([("chat", "Chat"), ("voice", "Voice call"), ("video", "Video call"), ("visit", "Farm visit")],
                               default="chat", required=True)
    source = fields.Selection([("app", "App"), ("backoffice", "Back office"), ("phone", "Phone"),
                               ("ai_escalation", "Escalated from AI assistant")], default="backoffice", required=True)
    product_id = fields.Many2one("product.template", "About product", domain="[('kach_vet_is_vet_product', '=', True)]",
                                 help="Set when the customer asked from a product page.")
    article_id = fields.Many2one("kach_vet.article", "Asked from article", readonly=True)
    state = fields.Selection(STATES, default="submitted", required=True, index=True, copy=False, group_expand="_expand_states")
    vet_id = fields.Many2one("hr.employee", "Assigned professional", domain="[('kach_vet_is_vet', '=', True)]", index=True)
    submitted_on = fields.Datetime(readonly=True, copy=False)
    sla_due_at = fields.Datetime("Reply due", readonly=True, copy=False)
    sla_state = fields.Selection([("ok", "On time"), ("warning", "Due soon"), ("breached", "Late"), ("met", "Answered")],
                                 "SLA", compute="_compute_sla_state")
    assigned_on = fields.Datetime(readonly=True, copy=False)
    first_reply_on = fields.Datetime(readonly=True, copy=False)
    awaiting_since = fields.Datetime(readonly=True, copy=False)
    nudges = fields.Integer(copy=False)
    escalated_on = fields.Datetime(readonly=True, copy=False)
    apology_on = fields.Datetime(readonly=True, copy=False)
    resolved_on = fields.Datetime(readonly=True, copy=False)
    closed_on = fields.Datetime(readonly=True, copy=False)
    customer_seen_on = fields.Datetime(readonly=True, copy=False)
    response_hours = fields.Float("First reply (hours)", compute="_compute_response", store=True)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_consultation_attachment_rel",
                                      string="Photos / videos / documents")
    message_ids = fields.One2many("kach_vet.consultation.message", "consultation_id", "Conversation")
    reply_text = fields.Text("Reply")
    findings = fields.Text("Findings")
    diagnosis = fields.Char("Diagnosis / conclusion")
    recommendation = fields.Text("Recommendation")
    outcome_summary = fields.Text("Outcome for the customer")
    outcome_category = fields.Selection(OUTCOMES)
    rating = fields.Integer(readonly=True, copy=False)
    rating_comment = fields.Text(readonly=True, copy=False)
    prescription_ids = fields.One2many("kach_vet.prescription", "consultation_id", "Prescription / products")
    follow_up_date = fields.Date("Follow-up on")
    record_id = fields.Many2one("kach_vet.health.record", "History entry", readonly=True, copy=False)
    message_count = fields.Integer(compute="_compute_message_count")
    preview = fields.Html(compute="_compute_preview", sanitize=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("vet_id") and vals.get("state", "submitted") == "submitted":
                vals.update(state="assigned", assigned_on=fields.Datetime.now())
            if vals.get("urgency_user") and not vals.get("urgency"):
                vals["urgency"] = vals["urgency_user"]
        recs = super().create(vals_list)
        recs.filtered(lambda c: c.state != "draft")._kach_vet_on_submit()
        return recs

    def write(self, vals):
        reassigned = self.browse()
        if vals.get("vet_id"):
            reassigned = self.filtered(lambda c: c.vet_id.id != vals["vet_id"] and c.state != "draft")
            for rec in self.filtered(lambda c: c.state in ("submitted", "triaged")):
                super(KachVetConsultation, rec).write({"state": "assigned", "assigned_on": fields.Datetime.now()})
        res = super().write(vals)
        if vals.get("urgency"):
            for rec in self.filtered(lambda c: c.submitted_on and c.state in OPEN and not c.first_reply_on):
                rec.sla_due_at = self._kach_vet_due(rec.urgency, rec.submitted_on)
        reassigned._kach_vet_alert_vet()
        return res

    # ------------------------------------------------------------------ submitting and timers
    def _kach_vet_on_submit(self):
        managers = self.env.ref("kach_vet.group_kach_vet_manager").sudo().users
        now = fields.Datetime.now()
        for rec in self:
            if any(rec.symptom_ids.mapped("emergency")) and rec.urgency != "urgent":
                rec.urgency = "urgent"
            vals = {"submitted_on": now, "sla_due_at": self._kach_vet_due(rec.urgency, now)}
            if rec.name == "New":
                vals["name"] = self.env["ir.sequence"].sudo().next_by_code("kach_vet.consultation") or "New"
            rec.write(vals)
            rec._post("system", _("Request received. A KPRL professional will review it."))
            (managers - self.env.user).partner_id._kach_vet_notify(_("New case %s") % rec.name, rec.subject or "", rec, "case")
            if rec.urgency == "urgent" and not self._kach_vet_open_now():
                rec._kach_vet_alert_on_call()
        self.filtered("vet_id")._kach_vet_alert_vet()

    @api.model
    def _kach_vet_param(self, name, default):
        return float(self.env["ir.config_parameter"].sudo().get_param("kach_vet.%s" % name, default))

    @api.model
    def _kach_vet_calendar(self):
        """Working hours and public holidays, edited as any Odoo working schedule."""
        return self.env.ref("kach_vet.calendar_vet_hours", raise_if_not_found=False)

    @api.model
    def _kach_vet_add_hours(self, start, hours):
        calendar = self._kach_vet_calendar()
        found = calendar and calendar.sudo().plan_hours(hours, start, compute_leaves=True)
        return found or start + timedelta(hours=hours)

    @api.model
    def _kach_vet_next_open(self, now=None):
        now = now or fields.Datetime.now()
        return self._kach_vet_add_hours(now, 1 / 60) - timedelta(minutes=1)

    @api.model
    def _kach_vet_open_now(self):
        now = fields.Datetime.now()
        return self._kach_vet_next_open(now) - now < timedelta(minutes=1)

    @api.model
    def _kach_vet_due(self, urgency, start):
        if urgency == "urgent":  # urgent timers do not pause
            return start + timedelta(hours=self._kach_vet_param("sla_urgent_hours", SLA["urgent_hours"]))
        if urgency == "soon":
            return self._kach_vet_add_hours(start, self._kach_vet_param("sla_soon_hours", SLA["soon_hours"]))
        calendar = self._kach_vet_calendar()
        day = calendar.sudo().hours_per_day if calendar else 8.0
        return self._kach_vet_add_hours(start, day * self._kach_vet_param("sla_routine_days", SLA["routine_days"]))

    @api.depends("sla_due_at", "submitted_on", "first_reply_on", "state")
    def _compute_sla_state(self):
        now = fields.Datetime.now()
        for rec in self:
            if not rec.sla_due_at or rec.state not in OPEN:
                rec.sla_state = "met" if rec.first_reply_on else False
            elif rec.first_reply_on:
                rec.sla_state = "met"
            elif now >= rec.sla_due_at:
                rec.sla_state = "breached"
            else:  # warn at 75% of the target
                elapsed = (now - rec.submitted_on) / max(rec.sla_due_at - rec.submitted_on, timedelta(seconds=1))
                rec.sla_state = "warning" if elapsed >= 0.75 else "ok"

    def _kach_vet_alert_on_call(self):
        """SMS to the on-call professionals and the technical managers."""
        self.ensure_one()
        on_call = self.env["hr.employee"].sudo().search([("kach_vet_on_call", "=", True)]).user_id
        users = on_call | self.env.ref("kach_vet.group_kach_vet_manager").sudo().users
        text = _("Urgent Ask a Vet case %s is waiting.") % self.name
        users.partner_id._kach_vet_notify(text, self.subject or "", self, "case")
        for user in users:
            number = user.employee_id.sudo().mobile_phone or user.partner_id.mobile or user.partner_id.phone
            if number:
                self.env["sms.sms"].sudo().create({"number": number, "body": "%s – KachCare" % text}).send(raise_exception=False)

    @api.model
    def _cron_kach_vet_cases(self):
        """Escalations, apologies, reminders to the customer, automatic resolving and closing."""
        now = fields.Datetime.now()
        managers = self.env.ref("kach_vet.group_kach_vet_manager").sudo().users.partner_id
        for case in self.search([("state", "in", ("submitted", "triaged")), ("vet_id", "=", False),
                                 ("escalated_on", "=", False), ("urgency", "in", ("urgent", "soon"))]):
            since = case.submitted_on or case.create_date  # one odd case must not stop the timers of all
            if case.urgency == "urgent":
                if now < since + timedelta(minutes=self._kach_vet_param("claim_urgent_minutes", CLAIM["urgent_minutes"])):
                    continue
                case._kach_vet_alert_on_call()
            else:
                if now < self._kach_vet_add_hours(since, self._kach_vet_param("claim_soon_hours", CLAIM["soon_hours"])):
                    continue
                managers._kach_vet_notify(_("Case %s is unclaimed") % case.name, case.subject or "", case, "case")
            case.escalated_on = now
        late = self.search([("state", "in", OPEN), ("first_reply_on", "=", False), ("sla_due_at", "<", now)])
        for case in late.filtered(lambda c: not c.apology_on):
            case._post("system", _("We're still working on your request."), notify=True)
            case.apology_on = now
        self._kach_vet_daily_digest(late.filtered(lambda c: c.urgency == "routine"), managers)
        for case in self.search([("state", "=", "awaiting")]):
            waited = (now - (case.awaiting_since or case.write_date)).total_seconds() / 3600.0
            if waited >= NO_REPLY_HOURS:
                case._kach_vet_resolve(_("No reply received within 72 hours, so this request was closed."), "no_reply")
            elif case.nudges < len(NUDGE_HOURS) and waited >= NUDGE_HOURS[case.nudges]:
                case.partner_id._kach_vet_notify(_("%s: we are waiting for your reply") % case.name, case.subject or "", case, "case")
                case.nudges += 1
        self.search([("state", "=", "resolved"), ("resolved_on", "<", now - timedelta(days=REOPEN_DAYS))]).write(
            {"state": "closed", "closed_on": now})

    def _kach_vet_daily_digest(self, late, managers):
        Config = self.env["ir.config_parameter"].sudo()
        today = fields.Date.to_string(fields.Date.context_today(self))
        if not late or Config.get_param("kach_vet.digest_date") == today:
            return
        Config.set_param("kach_vet.digest_date", today)
        managers._kach_vet_notify(_("%s routine cases are past their reply time") % len(late),
                                  ", ".join(late.mapped("name")), kind="case")

    # ------------------------------------------------------------------ record access
    def web_read(self, specification):
        """Opening a case in the back office: audit the view and mark the customer's messages read."""
        if len(self) == 1 and "message_ids" in specification and not self.env.su and self.env.user._is_internal():
            self.env["kach_vet.audit"]._kach_vet_log("case_view", self)
            self.sudo().message_ids.filtered(lambda m: m.author_kind == "customer" and not m.read_at).write(
                {"read_at": fields.Datetime.now()})
        return super().web_read(specification)

    def _kach_vet_alert_vet(self):
        for rec in self:
            user = rec.vet_id.sudo().user_id
            if user and user != self.env.user:
                user.partner_id._kach_vet_notify(_("Case %s assigned to you") % rec.name, rec.subject or "", rec, "case")

    def _expand_states(self, states, domain, order):
        return [key for key, _label in STATES if key != "draft"]

    @api.depends("animal_id.species_id", "unit_id.species_id", "farm_id.species_id")
    def _compute_species(self):
        for rec in self:
            rec.species_id = (rec.animal_id or rec.unit_id or rec.farm_id).species_id

    @api.depends("category", "species_id")
    def _compute_queue(self):
        for rec in self:
            rec.queue = "products" if rec.category == "product" else SPECIES_QUEUE.get(rec.species_id.code, False)

    @api.depends("submitted_on", "first_reply_on")
    def _compute_response(self):
        for rec in self:
            if rec.submitted_on and rec.first_reply_on:
                rec.response_hours = (rec.first_reply_on - rec.submitted_on).total_seconds() / 3600.0
            else:
                rec.response_hours = 0.0

    def _compute_message_count(self):
        for rec in self:
            rec.message_count = len(rec.message_ids)

    # ------------------------------------------------------------------ messages
    def _post(self, author_kind, body, attachments=None, notify=False, **values):
        self.ensure_one()
        msg = self.env["kach_vet.consultation.message"].sudo().create(dict(values, **{
            "consultation_id": self.id, "author_kind": author_kind, "body": body,
            "employee_id": self.env.user.employee_id.id if author_kind == "professional" else False,
            "attachment_ids": [(6, 0, attachments.ids)] if attachments else False,
        }))
        if notify:
            self.partner_id._kach_vet_notify(_("%s: new reply") % self.name, body[:240], self, "case")
        return msg

    def _kach_vet_replying(self):
        if self.state not in OPEN:
            raise UserError(_("Reopen the case before replying."))
        if not (self.reply_text or "").strip():
            raise UserError(_("Write a reply first."))
        return self.reply_text.strip()[:MESSAGE_LENGTH]

    def _kach_vet_replied(self):
        vals = {"reply_text": False}
        if not self.first_reply_on:
            vals["first_reply_on"] = fields.Datetime.now()
        if self.state in ("submitted", "triaged", "assigned"):
            vals["state"] = "in_progress"
        self.write(vals)

    def action_send_reply(self):
        for rec in self:
            rec._post("professional", rec._kach_vet_replying(), notify=True)
            rec._kach_vet_replied()

    def action_add_note(self):
        """A note only KPRL staff see."""
        for rec in self:
            if not (rec.reply_text or "").strip():
                raise UserError(_("Write the note first."))
            rec._post("professional", rec.reply_text.strip()[:MESSAGE_LENGTH], is_internal=True)
            rec.reply_text = False

    def action_send_recommendation(self):
        for rec in self:
            lines = rec.prescription_ids.filtered(lambda line: not line.sent_on)
            if not lines:
                raise UserError(_("Add a product or medicine line first."))
            if rec.state not in OPEN:
                raise UserError(_("Reopen the case before sending a recommendation."))
            rec._kach_vet_recommend(lines)

    def _kach_vet_recommend(self, lines):
        """Send these lines to the customer as one message, with their daily reminders."""
        self.ensure_one()
        self._post("professional", _("Recommendation"), notify=True, prescription_ids=[(6, 0, lines.ids)])
        lines.sent_on = fields.Datetime.now()
        lines._kach_vet_remind()
        self._kach_vet_replied()

    def _kach_vet_customer_message(self, body, attachments=None, client_uuid=None):
        """Called by the API when the customer writes."""
        self.ensure_one()
        msg = self._post("customer", body, attachments, client_uuid=client_uuid)
        if self.state == "awaiting":
            self.sudo().write({"state": "in_progress", "awaiting_since": False, "nudges": 0})
        users = self.sudo().vet_id.user_id or self.env.ref("kach_vet.group_kach_vet_manager").sudo().users
        users.partner_id._kach_vet_notify(_("%s: the customer replied") % self.name, body[:240], self, "case")
        return msg

    # ------------------------------------------------------------------ workflow
    def action_triage(self):
        self.filtered(lambda c: c.state == "submitted").write({"state": "triaged"})

    def action_take(self):
        emp = self.env.user.employee_id
        if not emp or not emp.kach_vet_is_vet:
            raise UserError(_("Your employee record is not marked as a KachCare professional."))
        self.write({"vet_id": emp.id})

    def action_start(self):
        self.filtered(lambda c: c.state in ("assigned", "awaiting")).write({"state": "in_progress", "awaiting_since": False})

    def action_wait(self):
        self.filtered(lambda c: c.state in ("assigned", "in_progress")).write(
            {"state": "awaiting", "awaiting_since": fields.Datetime.now(), "nudges": 0})

    def action_resolve(self):
        for rec in self:
            if not rec.vet_id:
                raise UserError(_("Assign a professional before resolving %s.") % rec.name)
            if len((rec.outcome_summary or "").strip()) < OUTCOME_LENGTH or not rec.outcome_category:
                raise UserError(_("%(case)s: write an outcome of at least %(count)s characters and choose its category.",
                                  case=rec.name, count=OUTCOME_LENGTH))
            if rec.state not in OPEN:
                raise UserError(_("%s is not open.") % rec.name)
            rec._kach_vet_resolve(rec.outcome_summary.strip(), rec.outcome_category)

    def _kach_vet_resolve(self, summary, category):
        self.ensure_one()
        self.write({"state": "resolved", "resolved_on": fields.Datetime.now(), "outcome_summary": summary,
                    "outcome_category": category, "awaiting_since": False})
        self._kach_vet_to_history()
        self._post("system", _("Case resolved. The outcome is saved in the health history."), notify=True)

    def action_close(self):
        self.filtered(lambda c: c.state == "resolved").write({"state": "closed", "closed_on": fields.Datetime.now()})

    def action_cancel(self):
        self.filtered(lambda c: c.state in OPEN).write({"state": "cancelled", "closed_on": fields.Datetime.now()})

    def action_reopen(self):
        self.write({"state": "in_progress", "closed_on": False, "resolved_on": False, "rating": 0, "rating_comment": False})

    def _kach_vet_can_reopen(self):
        self.ensure_one()
        return bool(self.state in ("resolved", "closed") and self.resolved_on
                    and self.resolved_on > fields.Datetime.now() - timedelta(days=REOPEN_DAYS))

    def _kach_vet_to_history(self):
        """The case becomes part of the animal / farm history; follow-up becomes a reminder."""
        self.ensure_one()
        if not (self.animal_id or self.unit_id or self.farm_id):
            return
        farm = self.unit_id.farm_id or self.farm_id
        vals = {
            "record_type": "consultation", "date": fields.Date.context_today(self),
            "animal_id": self.animal_id.id, "farm_id": farm.id if not self.animal_id else False, "unit_id": self.unit_id.id,
            "condition": self.diagnosis or self.subject, "notes": self.outcome_summary,
            "product_id": self.prescription_ids[:1].product_id.id,
            "done_by_id": self.vet_id.id, "consultation_id": self.id,
            "next_due_date": self.follow_up_date,
        }
        Record = self.env["kach_vet.health.record"].sudo()  # sudo: the resolve itself was permitted
        if self.record_id:
            self.record_id.sudo().write(vals)
        else:
            self.sudo().record_id = Record.create(vals)
        if self.record_id.reminder_id:
            self.record_id.reminder_id.sudo().consultation_id = self.id

    @api.depends("name", "partner_id", "subject", "description", "urgency", "state", "vet_id", "animal_id", "farm_id", "unit_id", "consent_history",
                 "message_ids", "create_date", "assigned_on", "first_reply_on", "closed_on", "diagnosis", "follow_up_date")
    def _compute_preview(self):
        states, urg = dict(STATES), dict(URGENCY)
        for rec in self:
            subject = rec.animal_id or rec.unit_id or rec.farm_id
            out = u.head(rec.name, u.status(states.get(rec.state), STATE_COLOUR.get(rec.state)), rec.partner_id.name)
            out += u.tags_row([u.tag(urg.get(rec.urgency), URGENCY_COLOUR.get(rec.urgency)),
                               u.tag(subject.species_id.name, "blue"), u.tag(subject.name)])
            if rec.urgency == "urgent" and rec.state in OPEN:
                out += u.banner("Urgent: reply or call the customer now.", "red")
            if rec.consent_history and subject._name == "kach_vet.animal" and subject.allergies:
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
                ("Submitted", dt(rec.submitted_on), "ok" if rec.submitted_on else "cur"),
                ("Assigned", dt(rec.assigned_on), "ok" if rec.assigned_on else "cur" if s in ("submitted", "triaged") else ""),
                ("First reply", dt(rec.first_reply_on), "ok" if rec.first_reply_on else "cur" if s == "assigned" else ""),
                ("Resolved" if s != "cancelled" else "Cancelled", dt(rec.resolved_on or rec.closed_on),
                 "ok" if s in ("resolved", "closed") else "no" if s == "cancelled" else ""),
            ])
            if subject and not rec.consent_history:
                out += u.banner("History not shared by the customer.", "amber")
            elif subject:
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
    client_uuid = fields.Char(copy=False)
    read_at = fields.Datetime("Read by the professional", readonly=True)
    is_internal = fields.Boolean("Internal note", readonly=True)
    hidden = fields.Boolean("Hidden from the customer", help="For abusive messages or personal data.")
    prescription_ids = fields.Many2many("kach_vet.prescription", "kach_vet_message_prescription_rel", string="Recommendation")

    _sql_constraints = [("client_uuid_uniq", "unique(consultation_id, client_uuid)", "This message was already sent.")]

    def action_hide(self):
        self.write({"hidden": True})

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
    sent_on = fields.Datetime("Sent to customer", readonly=True, copy=False)

    @api.onchange("product_id")
    def _onchange_product(self):
        if self.product_id:
            self.description = self.product_id.name
            self.dose = (self.product_id.kach_vet_dosage or "")[:120]
