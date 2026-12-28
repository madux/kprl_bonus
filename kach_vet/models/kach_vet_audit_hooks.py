"""Which actions reach the audit log (plan kc.audit.log: deletes, exports, record views by vets, content approvals).

Sign-ins and account actions are logged where they happen, in the controllers.
"""
from odoo import models


def _log(records, action):
    log = records.env["kach_vet.audit"]
    for record in records:
        log._kach_vet_log(action, record)


class KachVetAudited(models.AbstractModel):
    """Deletes are logged by id only, so the log never keeps data a customer asked us to erase."""
    _name = "kach_vet.audited"
    _description = "Audited record"

    def unlink(self):
        _log(self, "delete")
        return super().unlink()


class KachVetViewAudited(models.AbstractModel):
    """A vet opening one customer's record form in the back office is logged."""
    _name = "kach_vet.view.audited"
    _description = "Record whose views are audited"

    def _kach_vet_is_customer_record(self):
        return True

    def web_read(self, specification):
        # only a form asks for lines of a record; lists and dropdowns do not
        if (len(self) == 1 and not self.env.su and self.env.user._is_internal()
                and any(name in self._fields and self._fields[name].type == "one2many" for name in specification)
                and self.env.user.employee_id.sudo().kach_vet_is_vet  # sudo: reads the caller's own flag
                and self._kach_vet_is_customer_record()):
            _log(self, "record_view")
        return super().web_read(specification)


class Animal(models.Model):
    _name = "kach_vet.animal"
    _inherit = ["kach_vet.animal", "kach_vet.audited", "kach_vet.view.audited"]

    def export_data(self, fields_to_export):
        _log(self, "record_export")
        return super().export_data(fields_to_export)


class Farm(models.Model):
    _name = "kach_vet.farm"
    _inherit = ["kach_vet.farm", "kach_vet.audited", "kach_vet.view.audited"]

    def export_data(self, fields_to_export):
        _log(self, "record_export")
        return super().export_data(fields_to_export)


class Unit(models.Model):
    _name = "kach_vet.unit"
    _inherit = ["kach_vet.unit", "kach_vet.audited", "kach_vet.view.audited"]


class Partner(models.Model):
    _name = "res.partner"
    _inherit = ["res.partner", "kach_vet.view.audited"]

    def _kach_vet_is_customer_record(self):
        return bool(self.sudo().kach_vet_type)  # sudo: only asks whether it is a customer

    def export_data(self, fields_to_export):
        _log(self.filtered(lambda p: p.sudo().kach_vet_type), "record_export")
        return super().export_data(fields_to_export)


class HealthRecord(models.Model):
    _name = "kach_vet.health.record"
    _inherit = ["kach_vet.health.record", "kach_vet.audited"]


class FarmRecord(models.Model):
    _name = "kach_vet.farm.record"
    _inherit = ["kach_vet.farm.record", "kach_vet.audited"]


class Consultation(models.Model):
    _name = "kach_vet.consultation"
    _inherit = ["kach_vet.consultation", "kach_vet.audited"]


class Article(models.Model):
    _name = "kach_vet.article"
    _inherit = ["kach_vet.article", "kach_vet.audited"]

    def action_publish(self):
        result = super().action_publish()
        _log(self, "content_approval")
        return result


class Product(models.Model):
    _inherit = "product.template"

    def action_kach_vet_approve(self):
        result = super().action_kach_vet_approve()
        _log(self, "content_approval")
        return result


class RecommendationRule(models.Model):
    _inherit = "kach_vet.recommendation.rule"

    def action_approve(self):
        result = super().action_approve()
        _log(self, "content_approval")
        return result


class CareGuideline(models.Model):
    _inherit = "kach_vet.care.guideline"

    def action_approve(self):
        result = super().action_approve()
        _log(self, "content_approval")
        return result


class Programme(models.Model):
    _inherit = "kach_vet.programme"

    def action_approve(self):
        result = super().action_approve()
        _log(self, "content_approval")
        return result


class SeasonAdvice(models.Model):
    _name = "kach_vet.season.advice"
    _inherit = ["kach_vet.season.advice", "kach_vet.audited"]

    def action_approve(self):
        result = super().action_approve()
        _log(self, "content_approval")
        return result


class Broadcast(models.Model):
    _name = "kach_vet.broadcast"
    _inherit = ["kach_vet.broadcast", "kach_vet.audited"]

    def action_approve(self):
        result = super().action_approve()
        _log(self, "content_approval")
        return result
