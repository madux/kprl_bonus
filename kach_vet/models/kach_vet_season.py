"""Seasons: the recurring pattern (template) and the dates a season actually had (period)."""
from datetime import date, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

MONTHS = [("1", "January"), ("2", "February"), ("3", "March"), ("4", "April"), ("5", "May"), ("6", "June"),
          ("7", "July"), ("8", "August"), ("9", "September"), ("10", "October"), ("11", "November"), ("12", "December")]


class KachVetSeason(models.Model):
    _name = "kach_vet.season"
    _description = "Season"
    _order = "from_month, name"

    name = fields.Char(required=True)
    from_month = fields.Selection(MONTHS, "From month", required=True)
    to_month = fields.Selection(MONTHS, "To month", required=True,
                                help="Before the first month: the season runs into the next year. The same month: one month.")
    active = fields.Boolean(default=True)
    period_ids = fields.One2many("kach_vet.season.period", "season_id", "Actual dates")

    def _kach_vet_window(self, day):
        """First and last day of the usual occurrence containing `day`, or None."""
        self.ensure_one()
        start, end = int(self.from_month), int(self.to_month)
        if not (start <= day.month <= end if start <= end else day.month >= start or day.month <= end):
            return None
        year = day.year if day.month >= start else day.year - 1
        last_year = year if start <= end else year + 1
        following = date(last_year + 1, 1, 1) if end == 12 else date(last_year, end + 1, 1)
        return date(year, start, 1), following - timedelta(days=1)

    def _kach_vet_in_force(self, day):
        """Recorded dates win over the usual months for the occurrence they belong to."""
        self.ensure_one()
        if self.period_ids.filtered(lambda p: p.date_start <= day <= p.date_end):
            return True
        window = self._kach_vet_window(day)
        return bool(window) and not self.period_ids.filtered(
            lambda p: p.date_start <= window[1] and p.date_end >= window[0])


class KachVetSeasonPeriod(models.Model):
    _name = "kach_vet.season.period"
    _description = "Season period"
    _order = "date_start desc"

    season_id = fields.Many2one("kach_vet.season", required=True, ondelete="cascade")
    name = fields.Char(required=True)
    date_start = fields.Date("Starts", required=True)
    date_end = fields.Date("Ends", required=True)
    status = fields.Selection([("upcoming", "Upcoming"), ("active", "Active"), ("completed", "Completed")],
                              compute="_compute_status")

    @api.depends("date_start", "date_end")
    def _compute_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.date_start and rec.date_start > today:
                rec.status = "upcoming"
            elif rec.date_end and rec.date_end < today:
                rec.status = "completed"
            else:
                rec.status = "active"

    @api.constrains("date_start", "date_end", "season_id")
    def _check_dates(self):
        for rec in self:
            if rec.date_end < rec.date_start:
                raise ValidationError(_("A season cannot end before it starts."))
            # different seasons may overlap; two records of the same season may not
            if self.search_count([("id", "!=", rec.id), ("season_id", "=", rec.season_id.id),
                                  ("date_start", "<=", rec.date_end), ("date_end", ">=", rec.date_start)]):
                raise ValidationError(_("These dates overlap another period of %s.") % rec.season_id.name)
