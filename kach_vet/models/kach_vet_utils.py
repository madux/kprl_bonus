"""Small Markup helpers for the 'Live preview' cards (Html fields, sanitize=False).

Every value passed in is escaped by Markup.format, so record data can never inject HTML.
"""
import os

import certifi
from markupsafe import Markup

EMPTY = Markup("")


def tag(label, colour=""):
    if not label:
        return EMPTY
    return Markup('<span class="kach_vet_tag {}">{}</span>').format(
        ("kach_vet_" + colour) if colour else "", label)


def status(label, colour="grey"):
    if not label:
        return EMPTY
    return Markup('<span class="kach_vet_status kach_vet_{}">{}</span>').format(colour, label)


def head(title, right=EMPTY, sub=""):
    out = Markup('<div class="kach_vet_row kach_vet_between"><b style="font-size:15px">{}</b>{}</div>').format(
        title or "New", right)
    if sub:
        out += Markup('<div class="kach_vet_small kach_vet_muted kach_vet_mt6">{}</div>').format(sub)
    return out


def lines(rows, total=None):
    """rows: [(label, value)]; total: (label, value) drawn bold under a rule."""
    body = EMPTY
    for label, value in rows:
        if value in (None, False, ""):
            value = "—"
        body += Markup('<div class="kach_vet_ln"><span>{}</span><b>{}</b></div>').format(label, value)
    if total:
        body += Markup('<div class="kach_vet_ln kach_vet_tot"><span>{}</span><b class="kach_vet_newval">{}</b></div>').format(*total)
    return Markup('<div class="kach_vet_lines kach_vet_mt">{}</div>').format(body)


def section(title):
    return Markup('<div class="kach_vet_hr"></div><div class="kach_vet_up" style="margin-bottom:8px">{}</div>').format(title)


def tags_row(items):
    if not items:
        return EMPTY
    return Markup('<div class="kach_vet_meta kach_vet_mt6">{}</div>').format(Markup("").join(items))


def banner(text, colour="amber"):
    return Markup('<div class="kach_vet_banner kach_vet_{}">{}</div>').format(colour, text)


def timeline(steps):
    """steps: [(label, sub, state)] with state in ok / cur / no / ''."""
    out = EMPTY
    for i, (label, sub, state) in enumerate(steps):
        mark = {"ok": "✓", "no": "✕"}.get(state, str(i + 1))
        out += Markup(
            '<div class="kach_vet_tl {}"><div class="kach_vet_dt">{}</div><div style="padding-top:4px">'
            '<div class="kach_vet_small kach_vet_b">{}</div><div class="kach_vet_tiny kach_vet_muted">{}</div></div></div>'
        ).format(("kach_vet_" + state) if state else "", mark, label, sub or "")
    return Markup('<div class="kach_vet_timeline">{}</div>').format(out)


def bullets(items, empty="Nothing yet"):
    if not items:
        return Markup('<div class="kach_vet_small kach_vet_muted">{}</div>').format(empty)
    return Markup('<ul class="kach_vet_small kach_vet_list">{}</ul>').format(
        Markup("").join(Markup("<li>{}</li>").format(i) for i in items))


def money(amount, currency):
    return "%s%s" % (currency.symbol or "", "{:,.2f}".format(amount or 0))


def ca_bundle():
    """Certificates for calls over https. A CURL_CA_BUNDLE or REQUESTS_CA_BUNDLE that points at a
    missing file (left by another program) would make every call fail, so it is ignored."""
    named = os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get("CURL_CA_BUNDLE")
    return certifi.where() if named and not os.path.exists(named) else True
