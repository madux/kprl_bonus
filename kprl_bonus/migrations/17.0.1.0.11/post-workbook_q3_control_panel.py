import logging

_logger = logging.getLogger(__name__)

# Q3 workbook CONTROL PANEL (whole-percent units the app stores).
Q3_VALUES = {
    "min_pool_rate": 0.8, "max_pool_rate": 1.8,
    "ebitda_scaling_start": 15.0, "ebitda_max_rate_threshold": 40.0,
    "partial_gate_floor": 20.0, "full_gate_floor": 30.0,
    "gm_poolshare_rate": 9.0,
    "b34_top_mgmt_min_sales_attainment": 75.0,
    "b35_top_mgmt_min_retrieval_rate": 80.0,
    "b36_rsm_min_territory_sales_attainment": 80.0,
    "b37_rsm_min_territory_retrieval_rate": 80.0,
    "b38_asm_min_personal_sales_attainment": 80.0,
    "b39_asm_min_personal_retrieval_rate": 85.0,
}


def migrate(cr, version):
    """Workbook wins: align the Q3 parameter set and the gate bounds.

    Only Q3 periods are touched (Q2 keeps its own imported values) and locked /
    approved sets are skipped. Gate bounds follow CONTROL PANEL rows 12-13:
    partial 15-25, full 25-40.
    """
    if not version:
        return
    sets = ", ".join("%s = %%s" % col for col in Q3_VALUES)
    cr.execute(
        "UPDATE kprl_bonus_parameter p SET " + sets + " FROM kprl_bonus_period per "
        "WHERE p.period_id = per.id AND per.name ILIKE 'Q3%%' "
        "AND COALESCE(p.is_locked, false) = false",
        tuple(Q3_VALUES.values()))
    _logger.info("kprl_bonus: aligned %d Q3 parameter set(s) to the workbook", cr.rowcount)
    cr.execute("UPDATE kprl_bonus_parameter SET partial_gate_floor_max = 25, "
               "full_gate_floor_min = 25, full_gate_floor_max = 40")
