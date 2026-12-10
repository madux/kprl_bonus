import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Workbook Section B (B24-B31): add ASM pool share 56% and dual factor 55%.

    ASM share was previously taken from the RSM+ASM commission rate (55), which
    is really the dual-role factor. Fill the new ASM pool share and any empty
    dual factor on saved parameter sets.
    """
    if not version:
        return
    cr.execute("UPDATE kprl_bonus_parameter SET asm_pool_share = 56 WHERE asm_pool_share IS NULL OR asm_pool_share = 0")
    cr.execute("UPDATE kprl_bonus_parameter SET asm_pool_share_min = 50, asm_pool_share_max = 70 "
               "WHERE asm_pool_share_min IS NULL OR asm_pool_share_max IS NULL "
               "OR (asm_pool_share_min = 0 AND asm_pool_share_max = 0)")
    # Dual factor is a whole percent now (55 = 55%), like the other Section B fields.
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor = 55 "
               "WHERE rsm_asm_dual_factor IS NULL OR rsm_asm_dual_factor = 0")
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor = rsm_asm_dual_factor * 100 "
               "WHERE rsm_asm_dual_factor <= 1")
    cr.execute("UPDATE kprl_bonus_parameter SET rsm_asm_dual_factor_min = 55, rsm_asm_dual_factor_max = 85")
    _logger.info("kprl_bonus: Section B ASM pool share and dual factor filled")
