"""Fail on any style or template name that is not prefixed with kach_vet.

Run:  python tools/check_names.py

SCSS: variables, custom properties, mixins, functions, placeholders and keyframes must start with
kach_vet; every selector must contain a kach_vet name; unprefixed classes are only allowed when they
belong to Odoo or Bootstrap (and are then scoped by the kach_vet one).
XML: every t-name starts with "kach_vet.".
The /app bundle: a class gets its own style in one file only, or the file loaded last silently wins.
"""
import os
import re
import sys

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "src")
# Bootstrap requires its own variable names in this one file (only loaded by the /app bundle).
EXEMPT = {"kach_vet_bootstrap_overrides.scss"}
# This file restyles Odoo's own screens, so it names Odoo's classes and properties; every rule must still be scoped.
RESTYLES_ODOO = {"kach_vet_desk.scss"}
FOREIGN = re.compile(r"^(o_|o-|oe_|oi$|oi-|d-|tab-|fa$|fa-|modal|btn|form-|dropdown|popover|nav|table|badge|input-group"
                     r"|accordion|alert($|-)|active$|show$|disabled$|focus$|collapsed$|text-|row$|col)")


def strip(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(?<![:\w])//.*", "", text)
    text = re.sub(r"#\{[^}]*\}", "kach_vet", text)  # interpolation: names built from our own variables
    return re.sub(r"(\"[^\"]*\"|'[^']*')", '""', text)


def check_scope(name, stack, errors):
    """A rule that writes CSS must be reachable only through a kach_vet name."""
    chains = [""]
    for selector in stack:
        if not selector.startswith("@"):
            chains = [chain + " " + part.strip() for chain in chains for part in selector.split(",")]
    for chain in chains:
        if chain and "kach_vet" not in chain and chain.strip() not in (":root", "from", "to") and "%" not in chain:
            message = "%s: unscoped selector '%s'" % (name, chain.strip())
            if message not in errors:
                errors.append(message)


def check_scss(name, raw, errors):
    text = strip(raw)
    for pattern, what in ((r"(?<![\w-])\$([\w-]+)\s*:", "variable"), (r"(?<![\w-])--([\w-]+)\s*:", "custom property"),
                          (r"@(?:mixin|function)\s+([\w-]+)", "mixin"), (r"@keyframes\s+([\w-]+)", "keyframes"),
                          (r"(?<![\w-])%([a-zA-Z][\w-]*)\s*\{", "placeholder")):
        for found in re.findall(pattern, text):
            if not found.startswith("kach_vet") and not (what == "custom property" and name in RESTYLES_ODOO):
                errors.append("%s: %s '%s'" % (name, what, found))
    stack, buf = [], ""
    for char in text:
        if char == "{":
            selector = buf.strip()
            if not selector.startswith("@") and not any(s.startswith("@keyframes") for s in stack):
                for cls in re.findall(r"(?<![\w&.-])\.([a-zA-Z][\w-]*)|&\.([a-zA-Z][\w-]*)", selector):
                    cls = cls[0] or cls[1]
                    if not cls.startswith("kach_vet") and not FOREIGN.match(cls) and name not in RESTYLES_ODOO:
                        errors.append("%s: class '.%s'" % (name, cls))
            stack.append(selector)
            buf = ""
        elif char == "}":
            if stack:
                stack.pop()
            buf = ""
        elif char == ";":
            declaration = buf.strip()
            if ":" in declaration and not declaration.startswith(("@", "$")):
                check_scope(name, stack, errors)
            buf = ""
        else:
            buf += char


def base_classes(raw):
    """Classes styled directly at the top level of a file (".kach_vet_x {"), not inside a context or media query."""
    depth, buf, found = 0, "", set()
    for char in strip(raw):
        if char == "{":
            if not depth:
                found |= {part.strip() for part in buf.split(",") if re.fullmatch(r"\.[\w-]+", part.strip())}
            depth, buf = depth + 1, ""
        elif char in "};":
            depth, buf = depth - (char == "}"), ""
        else:
            buf += char
    return found


def main():
    errors, owners = [], {}
    for root, _dirs, files in os.walk(STATIC):
        for name in files:
            path = os.path.join(root, name)
            if name.endswith(".scss") and name not in EXEMPT:
                with open(path, encoding="utf-8") as handle:
                    raw = handle.read()
                check_scss(name, raw, errors)
                if os.path.join("app", "scss") in root:
                    for cls in base_classes(raw):
                        owners.setdefault(cls, []).append(name)
            elif name.endswith(".xml"):
                with open(path, encoding="utf-8") as handle:
                    for found in re.findall(r"\st-name=\"([^\"]+)\"", handle.read()):
                        if not found.startswith("kach_vet."):
                            errors.append("%s: template '%s'" % (name, found))
    errors += ["%s: styled in %s" % (cls, ", ".join(sorted(names))) for cls, names in sorted(owners.items()) if len(names) > 1]
    for error in errors:
        print(error)
    print("%d naming problem(s)" % len(errors))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
