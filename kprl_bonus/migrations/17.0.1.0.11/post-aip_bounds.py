import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Reset the AIP governance bounds to the workbook ranges (fractions).

    CONTROL PANEL B42 range 0.0005-0.003, B43 range 0.20-0.40. Some records kept
    whole-percent bounds (15-35) so a valid 0.20 deferral was rejected.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_bonus_parameter SET aip_annual_rate_min = 0.0005, "
               "aip_annual_rate_max = 0.003")
    cr.execute("UPDATE kprl_bonus_parameter SET aip_deferral_rate_min = 0.20, "
               "aip_deferral_rate_max = 0.40")
    # rates entered before the fix as whole percentages
    cr.execute("UPDATE kprl_bonus_parameter SET aip_deferral_rate = aip_deferral_rate / 100.0 "
               "WHERE aip_deferral_rate > 1")
    cr.execute("UPDATE kprl_bonus_parameter SET aip_annual_rate = aip_annual_rate / 100.0 "
               "WHERE aip_annual_rate > 1")
    # RSM+ASM dual factor range (B31): 0.55-0.85
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor_min = 0.55, "
               "rsm_asm_dual_factor_max = 0.85 "
               "WHERE rsm_asm_dual_factor_min = 0.20 AND rsm_asm_dual_factor_max = 1.00")
    _logger.info("kprl_bonus: AIP governance bounds reset to workbook ranges")
