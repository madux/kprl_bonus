import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Product SKU margin is now a fraction (0.38 = 38%) like the workbook.

    Previously a percent number (38.0). Runs once on upgrade from < 17.0.1.0.8.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_product SET margin_pct = margin_pct / 100.0 "
               "WHERE margin_pct IS NOT NULL")
    _logger.info("kprl_bonus: converted SKU margin from percent to fraction")
