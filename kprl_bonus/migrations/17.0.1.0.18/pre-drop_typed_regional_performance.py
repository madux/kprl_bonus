"""Regional totals are derived from the team (Performance Inputs), never typed:
remove the short-lived typed table with its views, menu and access rows
(a stale inherited view would otherwise break the Territory form)."""

_XMLIDS = {
    'ir.ui.view': ('view_kprl_territory_performance_tree',
                   'view_kprl_territory_performance_search',
                   'view_kprl_territory_performance_pivot',
                   'view_kprl_territory_form_performance'),
    'ir.actions.act_window': ('action_kprl_territory_performance',),
    'ir.ui.menu': ('menu_kprl_territory_performance',),
}
_TABLES = {'ir.ui.view': 'ir_ui_view', 'ir.actions.act_window': 'ir_act_window',
           'ir.ui.menu': 'ir_ui_menu'}


def migrate(cr, version):
    # the inherited view first, then the rest
    for model, names in _XMLIDS.items():
        cr.execute("SELECT id, res_id FROM ir_model_data WHERE module='kprl_bonus' "
                   "AND model=%s AND name IN %s", (model, tuple(names)))
        for data_id, res_id in cr.fetchall():
            cr.execute('DELETE FROM %s WHERE id=%%s' % _TABLES[model], (res_id,))
            cr.execute("DELETE FROM ir_model_data WHERE id=%s", (data_id,))
    cr.execute("DELETE FROM ir_model_access WHERE model_id IN "
               "(SELECT id FROM ir_model WHERE model='kprl.territory.performance')")
    cr.execute("DROP TABLE IF EXISTS kprl_territory_performance CASCADE")
