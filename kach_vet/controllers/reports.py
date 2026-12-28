"""Phase 1 report as a spreadsheet (plan "Reports: all exportable to XLSX")."""
import io

from odoo import http
from odoo.http import content_disposition, request
from odoo.tools.misc import xlsxwriter


class ReportController(http.Controller):

    @http.route("/kach_vet/report.xlsx", type="http", auth="user", methods=["GET"])
    def report(self, **params):
        if not request.env.user.has_group("kach_vet.group_kach_vet_manager"):
            return request.not_found()
        request.env["kach_vet.audit"].sudo()._kach_vet_log("report_exported", request.env.user)
        data = request.env["kach_vet.dashboard"].kach_vet_dashboard(full=True)
        buffer = io.BytesIO()
        # strings_to_formulas off: search text typed by the public must stay text
        book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
        bold = book.add_format({"bold": True})

        def sheet(title, head, rows):
            page = book.add_worksheet(title)
            page.write_row(0, 0, head, bold)
            for number, row in enumerate(rows, 1):
                page.write_row(number, 0, row)
            page.set_column(0, 0, 44)
            page.set_column(1, len(head) - 1, 18)

        def listing(title, label, key):
            sheet(title, [label, "Count"], [(r["label"], r["value"]) for r in data[key]])

        service, kpis = data["service"], data["kpis"]
        sheet("Summary", ["Measure", "Value"], [
            ("Registered customers", kpis["customers"]), ("Animals (profiles)", kpis["animals"]),
            ("Farms", kpis["farms"]), ("Head on farms", kpis["headcount"]),
            ("Weekly active users", service["weekly_active"]), ("Open cases", kpis["open_cases"]),
            ("Average first reply, hours (30 days)", service["first_reply_hours"]),
            ("Average resolution, hours (30 days)", service["resolution_hours"]),
            ("Average rating (30 days)", service["rating"]), ("Ratings (30 days)", service["rated"])])
        listing("Customers by type", "Type", "by_type")
        listing("Customers by state", "State", "by_state")
        listing("Animals by species", "Species", "species")
        listing("Cases per month", "Month", "trend")
        listing("Top products", "Product (views, 30 days)", "top_products")
        listing("Top articles", "Article (views, 30 days)", "top_articles")
        listing("Top searches", "Search (30 days)", "searches")
        listing("Screens", "Screen (views, 30 days)", "screens")
        listing("Unmet product needs", "Vet recommendation outside KPRL (30 days)", "unmet_needs")
        sheet("Searches with no result", ["Search (30 days)", "Count"],
              [(r["label"], r["value"]) for r in service["zero_searches"]])
        book.close()
        return request.make_response(buffer.getvalue(), headers=[
            ("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("Content-Disposition", content_disposition("kachcare-report.xlsx"))])
