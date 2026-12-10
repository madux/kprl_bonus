import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Make sure every saved dual factor is a whole percent (55 = 55%).

    Some records kept the fraction 0.55 while their bounds were already 55-85,
    so saving failed with 'must be between 55.0 and 85.0. Current value: 0.55'.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor = 55 "
               "WHERE rsm_asm_dual_factor IS NULL OR rsm_asm_dual_factor = 0")
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor = rsm_asm_dual_factor * 100 "
               "WHERE rsm_asm_dual_factor <= 1")
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor_min = 55, "
               "rsm_asm_dual_factor_max = 85")
    _logger.info("kprl_bonus: dual factor normalised to whole percent")
