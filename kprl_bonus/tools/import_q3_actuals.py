"""2026-Q3 targets / actual sales / retrievals import (dry-run by default).

Source: "Q3 TARGET, ACTUAL SALES & RETRIEVALS.xlsx", sheet
"Q3 INDIVIDUAL SALES & TARGET" (one row per sales manager: TARGET, SALES,
CASH COLLECTIONS) and "Q3 REGION SALES & TARGET" (used only to reconcile).

Run in odoo-bin shell (env is provided):
    odoo-bin shell -d DB < tools/import_q3_actuals.py                  # dry run
    KPRL_IMPORT_MODE=apply odoo-bin shell -d DB < tools/import_q3_actuals.py

Env knobs:
    KPRL_IMPORT_MODE  dry (default) | apply
    KPRL_Q3_FILE      path to the xlsx (default: sibling of custom/kprl)
    KPRL_PERIOD       period name (default 2026-Q3)
    KPRL_NATIONAL_TARGET  period national sales target (default 965500000)
    KPRL_BACKUP       backup JSON path (apply writes before-images first)

What it does (Excel wins on apply):
  * Performance Input (target, sales, retrievals) per manager for the period.
    Names are matched to Employee Master sales staff by name tokens; anything
    not matched is listed and skipped, nothing is guessed.
  * OFFICE row -> the walk-in territory payout (territory sales / retrieval).
  * Every region that has sales staff -> Source = Team Targets, so the region
    target is the sum of the team (NORTH 274M ...), not the RSM's own target.
  * Period national sales target.
Prints a reconciliation against the "Q3 REGION SALES & TARGET" sheet.
"""
import json
import os
import tempfile

import importlib.util

def _find_tools_dir():
    """Folder holding xlsx_min.py. Under `odoo-bin shell < script` there is no
    __file__, so: KPRL_TOOLS_DIR, then __file__, then known install paths."""
    candidates = [os.environ.get("KPRL_TOOLS_DIR", "").strip()]
    try:
        candidates.append(os.path.dirname(os.path.abspath(__file__)))
    except NameError:
        pass
    candidates += [
        "/opt/odoo17/odoo17/custom-addons/kprl_bonus/kprl_bonus/tools",
        "C:/Program Files/Odoo 17.0.20260507/server/custom/kprl/kprl_bonus/tools",
    ]
    for c in candidates:
        if c and os.path.isfile(os.path.join(c, "xlsx_min.py")):
            return c
    raise RuntimeError("xlsx_min.py not found; set KPRL_TOOLS_DIR to the tools folder")


HERE = _find_tools_dir()

# Odoo's bundled Python has no working openpyxl: use the stdlib reader.
_spec = importlib.util.spec_from_file_location("kprl_xlsx_min", os.path.join(HERE, "xlsx_min.py"))
xlsx_min = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(xlsx_min)


def get_sheet(wb, name):
    """Sheet names in the source file carry trailing spaces."""
    for n in wb.sheetnames:
        if n.strip().upper() == name.strip().upper():
            return wb[n]
    raise KeyError("sheet %r not found; have %s" % (name, wb.sheetnames))


def sheet_rows(ws, min_row, max_row=60, ncols=11):
    for r in range(min_row, max_row + 1):
        row = tuple(ws.cell(r, c).value for c in range(1, ncols + 1))
        if any(v is not None for v in row):
            yield row


MODE = os.environ.get("KPRL_IMPORT_MODE", "dry").strip().lower()
PERIOD_NAME = os.environ.get("KPRL_PERIOD", "2026-Q3").strip()
NATIONAL_TARGET = float(os.environ.get("KPRL_NATIONAL_TARGET", "965500000"))
XLSX = os.environ.get(
    "KPRL_Q3_FILE",
    os.path.join(os.path.dirname(os.path.dirname(HERE)),
                 "Q3 TARGET, ACTUAL SALES & RETRIEVALS.xlsx"))
BACKUP = os.environ.get("KPRL_BACKUP",
                        os.path.join(tempfile.gettempdir(), "kprl_q3_backup.json"))

# Source name -> tokens that must all be (prefixes of) tokens of the employee name.
# Misspellings in the source (LESILE, MUDASHIR, UEGENE, ISIAH) are handled here.
ALIASES = {
    "MR. FIDELIS": ["fidelis"],
    "DR. AMOO": ["amoo"],
    "MR. ADEWUSI": ["adewusi"],
    "DR. KEHINDE": ["kehinde"],
    "DR. MUDASHIR": ["mudashir"],
    "MR. DAVID": ["david"],
    "DR. SODIPO": ["sodipo"],
    "MR. LESILE": ["leslie"],
    "DR. UDAH": ["udah"],
    "DR. AMAKA": ["amaka"],
    "DR. IBE UEGENE": ["ibe"],
    "DR. AGU ISIAH": ["agu"],
}

FILL, OVERWRITE, MATCH, SKIP = [], [], [], []
BACKUP_ROWS = []


def note(kind, label, details=""):
    {"fill": FILL, "overwrite": OVERWRITE, "match": MATCH, "skip": SKIP}[kind].append((label, details))


def same(old, new, tol=0.005):
    if old is None or new is None:
        return old == new
    if isinstance(new, (int, float)) and isinstance(old, (int, float)):
        return abs(float(old) - float(new)) <= tol
    return old == new


def upsert(model, domain, vals, label):
    Model = env[model]  # noqa: F821  (odoo shell provides env)
    rec = Model.search(domain, limit=1)
    if not rec:
        note("fill", label, "create %s" % vals)
        if MODE == "apply":
            rec = Model.create(dict(vals, **{k: v for d in domain for k, v in [(d[0], d[2])]
                                             if d[1] == "="}))
        return rec
    diffs, before = [], {}
    for k, v in vals.items():
        old = rec[k]
        if hasattr(old, "ids"):
            old = old.id or False
        before[k] = old
        if not same(old, v):
            diffs.append("%s: %r -> %r" % (k, old, v))
    if not diffs:
        note("match", label)
        return rec
    note("overwrite", label, "; ".join(diffs))
    if MODE == "apply":
        BACKUP_ROWS.append({"model": model, "id": rec.id, "before": before})
        rec.write(vals)
    return rec


def tokens(name):
    return [t for t in "".join(c.lower() if c.isalnum() else " " for c in (name or "")).split()]


def find_employee(source_name):
    want = ALIASES.get(source_name.strip().upper())
    if not want:
        return env["kprl.employee"], "no alias defined"  # noqa: F821
    Emp = env["kprl.employee"].with_context(active_test=False)  # noqa: F821
    hits = Emp.search([("sales_role", "in", ("rsm", "asm", "rsm_asm"))]).filtered(
        lambda e: all(any(tok.startswith(w) for tok in tokens(e.name)) for w in want))
    if len(hits) == 1:
        return hits, ""
    return Emp, ("%d matches (%s)" % (len(hits), ", ".join(hits.mapped("name")))
                 if hits else "no sales employee matches %s" % want)


def main():
    wb = xlsx_min.load_workbook(XLSX, data_only=True)
    period = env["kprl.bonus.period"].search([("name", "=", PERIOD_NAME)], limit=1)  # noqa: F821
    if not period:
        print("Period %s not found." % PERIOD_NAME)
        return
    print("mode=%s period=%s file=%s" % (MODE, PERIOD_NAME, XLSX))

    ws = get_sheet(wb, "Q3 INDIVIDUAL SALES & TARGET")
    region_actual = {}
    for row in sheet_rows(ws, 3):
        name, target, sales, cash = row[0], row[1], row[5], row[7]
        if not name or str(name).strip().upper() == "TOTAL":
            continue
        name = str(name).strip()
        if name.upper() == "OFFICE":
            terr = env["kprl.territory"].search([("is_walkin", "=", True)], limit=1)  # noqa: F821
            if not terr:
                note("skip", "OFFICE", "no walk-in territory defined")
                continue
            upsert("kprl.territory.payout",
                   [("territory_id", "=", terr.id), ("period_id", "=", period.id)],
                   {"territory_sales": float(sales or 0), "territory_retrival": float(cash or 0)},
                   "walk-in %s" % terr.name)
            continue
        emp, why = find_employee(name)
        if not emp:
            note("skip", name, why)
            continue
        upsert("kprl.performance.input",
               [("employee_id", "=", emp.id), ("period_id", "=", period.id)],
               {"own_target": float(target or 0), "own_sales": float(sales or 0),
                "own_retrievals": float(cash or 0)},
               "%s -> %s" % (name, emp.name))
        if emp.territory_id:
            a = region_actual.setdefault(emp.territory_id.name, [0.0, 0.0, 0.0])
            a[0] += float(target or 0)
            a[1] += float(sales or 0)
            a[2] += float(cash or 0)

    # Regions: team targets, not the RSM's own target.
    for terr in env["kprl.territory"].search([("is_walkin", "=", False)]):  # noqa: F821
        if terr.target_source != "team":
            note("overwrite", "territory %s" % terr.name,
                 "target_source: %r -> 'team'" % terr.target_source)
            if MODE == "apply":
                BACKUP_ROWS.append({"model": "kprl.territory", "id": terr.id,
                                    "before": {"target_source": terr.target_source}})
                terr.write({"target_source": "team"})

    upsert("kprl.bonus.period", [("id", "=", period.id)],
           {"national_sales_target": NATIONAL_TARGET}, "period national target")

    if MODE == "apply" and BACKUP_ROWS:
        with open(BACKUP, "w") as fh:
            json.dump(BACKUP_ROWS, fh, default=str, indent=1)
        print("backup written to", BACKUP)

    for title, rows in (("FILL (will create)", FILL), ("OVERWRITE (Excel wins)", OVERWRITE),
                        ("SKIPPED / UNMAPPED", SKIP)):
        print("\n== %s: %d" % (title, len(rows)))
        for label, details in rows:
            print("  %s  %s" % (label, details))
    print("\n== MATCH (already equal): %d" % len(MATCH))

    print("\n== Reconciliation vs 'Q3 REGION SALES & TARGET' (matched staff only)")
    wr = get_sheet(wb, "Q3 REGION SALES & TARGET")
    for row in sheet_rows(wr, 3):
        reg = row[0]
        if not reg or str(reg).upper() in ("TOTAL", "OFFICE"):
            continue
        got = None
        for k, v in region_actual.items():
            if k.replace(" ", "").upper() == str(reg).replace(" ", "").upper() or \
                    (k.upper() in str(reg).upper() or str(reg).upper() in k.upper()):
                got = v
        print("  %-26s source target %14s sales %14s | matched target %14s sales %14s" % (
            reg, "{:,.0f}".format(row[1] or 0), "{:,.0f}".format(row[2] or 0),
            "{:,.0f}".format(got[0]) if got else "-", "{:,.0f}".format(got[1]) if got else "-"))
    if MODE == "apply":
        env.cr.commit()  # noqa: F821  (odoo shell rolls back unless committed)
        print("\ntransaction committed")
    else:
        print("\nDRY RUN: nothing was changed. Re-run with KPRL_IMPORT_MODE=apply.")


main()
