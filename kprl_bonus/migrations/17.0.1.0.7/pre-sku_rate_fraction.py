import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """SKU rate is now stored as a fraction (0.005 = 0.50%), like the workbook.

    Previously it was a percent number (0.5 = 0.50%). Runs once on upgrade
    from any version below 17.0.1.0.7.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_product SET sku_rate = sku_rate / 100.0 "
               "WHERE sku_rate IS NOT NULL")
    cr.execute("UPDATE kprl_product_pool SET sku_rate = sku_rate / 100.0 "
               "WHERE sku_rate IS NOT NULL")
    _logger.info("kprl_bonus: converted SKU rates from percent to fraction")
