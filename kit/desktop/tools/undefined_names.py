# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Finds names a program uses but never makes or imports: they only fail when that line runs. undefined_names.py FOLDER…"""
import builtins, pathlib, symtable, sys

KNOWN = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__path__", "__package__", "__spec__", "__class__"}


def tables(t):
    yield t
    for c in t.get_children():
        yield from tables(c)


def missing(text: str, name: str) -> set:
    top = symtable.symtable(text, name, "exec")
    if "import *" in text:
        return set()
    made = {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}
    for t in tables(top):
        made |= {s.get_name() for s in t.get_symbols() if s.is_declared_global() and s.is_assigned()}
    used = {s.get_name() for t in tables(top) for s in t.get_symbols() if s.is_referenced() and (s.is_global() or t is top)
            and (t is top or not (s.is_assigned() or s.is_parameter()))}
    return used - made - KNOWN


if __name__ == "__main__":
    bad = n = 0
    for root in sys.argv[1:]:
        for f in sorted(pathlib.Path(root).rglob("*.py")):
            n += 1
            for x in sorted(missing(f.read_text(encoding="utf-8"), str(f))):
                bad += 1
                print(f"{f}: {x} is never made or imported")
    print(f"{n} programs looked at, {bad} missing names")
    sys.exit(bool(bad))
