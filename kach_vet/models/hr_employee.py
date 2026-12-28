from odoo import api, fields, models


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    kach_vet_is_vet = fields.Boolean("KachCare professional",
                                     help="Can be assigned Ask a Vet consultations.")
    kach_vet_role = fields.Selection(
        [("vet", "Veterinarian"), ("technical", "Technical specialist"), ("rep", "Sales / technical rep")],
        string="KachCare role")
    kach_vet_licence = fields.Char("Licence / registration no.")
    kach_vet_vcn_verified = fields.Boolean("VCN registration checked", help="Shows a verified badge to customers.")
    kach_vet_on_call = fields.Boolean("On call for urgent cases")
    kach_vet_species_ids = fields.Many2many("kach_vet.species", string="Species covered")

    @api.model
    def kach_vet_picker_data(self, domain=None, limit=160):
        """Rows for the kach_vet_people picker dialog, grouped client-side by department."""
        domain = domain or []
        total = self.search_count(domain)
        rows = []
        for emp in self.search(domain, limit=limit, order="department_id, name"):
            rows.append({
                "id": emp.id,
                "name": emp.name,
                "role": emp.job_title or emp.job_id.name or "",
                "level": dict(self._fields["kach_vet_role"].selection).get(emp.kach_vet_role, ""),
                "branch": emp.work_location_id.name or "",
                "dept": emp.department_id.name or "No department",
                "reason": "",
            })
        return {"rows": rows, "total": total}
