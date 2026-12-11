import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Department KPI is now computed from staff KPIs.

    Scores that already exist were typed in or imported, so mark them manual to
    keep them. Select rows in Dept KPI Multipliers and press Compute from Staff
    KPI to hand them to the automatic average.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_dept_kpi_multiplier SET kpi_manual = true "
               "WHERE COALESCE(kpi_score, 0) > 0 AND kpi_manual IS DISTINCT FROM true")
    _logger.info("kprl_bonus: %d existing department KPI scores marked manual", cr.rowcount)
