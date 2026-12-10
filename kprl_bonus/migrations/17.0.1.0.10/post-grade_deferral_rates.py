import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Quarterly deferral per the workbook (CONTROL PANEL B44:B46).

    Senior Management 15%, Tier 1 15%, Tier 2 10% (was 20% for all three; the
    20% in the workbook is the separate annual AIP deferral). Also aligns the
    parameter sets that still hold the old 20% default.
    """
    if not version:
        return
    for code, rate in (("SENMGT", 15), ("TIER1", 15), ("TIER2", 10)):
        cr.execute("UPDATE kprl_grade SET deferral_rate = %s WHERE code = %s AND deferral_rate = 20",
                   (rate, code))
    for col, rate in (("senior_mgmt_deferred_rate", 15), ("tier1_deferred_rate", 15),
                      ("tier2_deferred_rate", 10)):
        cr.execute("UPDATE kprl_bonus_parameter SET %s = %%s WHERE %s = 20" % (col, col), (rate,))
    _logger.info("kprl_bonus: grade/parameter quarterly deferral set to 15/15/10")
