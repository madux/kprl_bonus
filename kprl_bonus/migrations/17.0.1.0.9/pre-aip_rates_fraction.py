import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """AIP Pool Rate is now a fraction like the workbook (0.002 = 0.2%).

    Previously stored as a percent number (0.2) with bounds 0-12. Runs once on
    upgrade from < 17.0.1.0.9. The deferral rate was already a fraction.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_bonus_parameter SET aip_annual_rate = aip_annual_rate / 100.0 "
               "WHERE aip_annual_rate > 0.01")
    cr.execute("UPDATE kprl_bonus_parameter SET aip_annual_rate_min = 0.0005, "
               "aip_annual_rate_max = 0.003")
    cr.execute("UPDATE kprl_bonus_parameter SET aip_deferral_rate = aip_deferral_rate / 100.0 "
               "WHERE aip_deferral_rate > 1")
    _logger.info("kprl_bonus: converted AIP pool rate to fraction and reset bounds")
