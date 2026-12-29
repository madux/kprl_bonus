"""Quarterly deferral now comes from the period's Control Panel (Section D).

Until now the three Deferred Rate fields were not connected: every payout
used 15% (Senior Management), 15% (Tier 1) and 10% (Tier 2) by grade name.
So that no payout changes on upgrade, every existing period is given exactly
those rates; whatever the fields held before was never applied. Finance then
changes a period on its Control Panel (0 = nothing deferred) and re-runs the
Bonus Engine.
"""


def migrate(cr, version):
    cr.execute("""UPDATE kprl_bonus_parameter
                  SET senior_mgmt_deferred_rate = 15.0, tier1_deferred_rate = 15.0,
                      tier2_deferred_rate = 10.0""")
