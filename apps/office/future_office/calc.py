# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Starts Future Calculator. "future-calculator --answer 'what is 15% of 80'" prints the answer without opening a window (Ultron uses it)."""
from __future__ import annotations

import sys


def main() -> int:
    a = sys.argv[1:]
    if a and a[0] in ("--answer", "-a"):
        from .calcmath import CalcError, ask
        try:
            sum_, answer = ask(" ".join(a[1:]))
        except CalcError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(answer)
        return 0
    from .calculator import main as window
    return window()


if __name__ == "__main__":
    sys.exit(main())
