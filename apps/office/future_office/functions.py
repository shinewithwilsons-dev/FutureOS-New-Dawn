# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""More spreadsheet functions for Future Sheets: looking up, dates, money, statistics, text. Added to formula.FUNCS."""
from __future__ import annotations

import calendar
import datetime as _dt
import math
import random
import re
import statistics
from typing import Any

from . import formula as F
from .formula import FormulaError, _criteria, _nums, _serial, flatten, numbers, to_bool, to_num, to_str
from .i18n import tr

DAY0 = _dt.date(1899, 12, 30)


def bad(code: str = "#VALUE!"):
    raise FormulaError(code)


def day(v) -> _dt.date:
    if isinstance(v, str):
        from .workbook import parse_literal
        v = parse_literal(v)
        if not isinstance(v, float):
            bad()
    try:
        return DAY0 + _dt.timedelta(days=math.floor(to_num(v)))
    except (OverflowError, ValueError):
        bad("#NUM!")


def secs(v) -> int:
    x = to_num(v)
    return round((x - math.floor(x)) * 86400) % 86400


def block(v) -> list[list]:
    return v if isinstance(v, list) else [[v]]


def same(a, b) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and a == b


def less(a, b) -> bool | None:
    """a <= b when both are numbers or both are text."""
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    if num(a) and num(b):
        return a <= b
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() <= b.lower()
    return None


def match(key, area, kind=1.0) -> float:
    b = block(area)
    line = b[0] if len(b) == 1 else [r[0] for r in b]
    kind = to_num(kind)
    if kind == 0:
        test = _criteria("=" + key) if isinstance(key, str) and re.search(r"[*?]", key) else lambda v: same(v, key)
        for i, v in enumerate(line):
            if test(v):
                return float(i + 1)
        bad("#N/A")
    best = None
    for i, v in enumerate(line):
        ok = less(v, key) if kind > 0 else less(key, v)
        if ok is False:
            break
        if ok:
            best = i
    return float(best + 1) if best is not None else bad("#N/A")


def index(area, r=0, c=None) -> Any:
    b = block(area)
    r = int(to_num(r))
    if c is None:
        if len(b) == 1:
            r, c = 1, r
        else:
            c = 1 if len(b[0]) == 1 else 0
    c = int(to_num(c))
    if r < 0 or c < 0 or r > len(b) or c > len(b[0]):
        bad("#REF!")
    if r and c:
        return b[r - 1][c - 1]
    return [b[r - 1]] if r else [[x[c - 1]] for x in b] if c else b


def hlookup(key, area, row, approx=True):
    return F._vlookup(key, [list(x) for x in zip(*block(area))], row, approx)


def lookup(key, area, out=None):
    b = block(area)
    if out is None:
        rows = b if len(b) >= len(b[0]) else [list(x) for x in zip(*b)]
        return rows[int(match(key, [[r[0]] for r in rows])) - 1][-1]
    i = int(match(key, area)) - 1
    o = flatten([out])
    return o[i] if i < len(o) else bad("#N/A")


def xlookup(key, area, out, missing=None):
    look, o = flatten([area]), flatten([out])
    for i, v in enumerate(look):
        if same(v, key) and i < len(o):
            return o[i]
    return missing if missing is not None else bad("#N/A")


def ifs(rng, pairs) -> list:
    if len(pairs) % 2:
        bad()
    vals = flatten([rng])
    keep = [True] * len(vals)
    for a, crit in zip(pairs[::2], pairs[1::2]):
        t = _criteria(crit)
        area = flatten([a])
        if len(area) != len(vals):
            bad()
        keep = [k and t(v) for k, v in zip(keep, area)]
    return [v for v, k in zip(vals, keep) if k]


def sumproduct(*a) -> float:
    cols = [flatten([x]) for x in a]
    if len({len(c) for c in cols}) != 1:
        bad()
    n = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0
    return sum(math.prod(n(v) for v in row) for row in zip(*cols))


def months(d: _dt.date, n: int) -> _dt.date:
    m = d.year * 12 + d.month - 1 + n
    y, m = divmod(m, 12)
    if not 1 <= y <= 9999:
        bad("#NUM!")
    return _dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def workdays(a, z, off=None) -> float:
    a, z = day(a), day(z)
    sign = 1 if a <= z else -1
    a, z = min(a, z), max(a, z)
    free = {day(x) for x in flatten([off]) if x not in (None, "")}
    whole, rest = divmod((z - a).days + 1, 7)
    n = whole * 5 + sum((a + _dt.timedelta(days=i)).weekday() < 5 for i in range(rest))
    return float(sign * (n - sum(a <= x <= z and x.weekday() < 5 for x in free)))


def workday(a, n, off=None) -> float:
    d, n = day(a), int(to_num(n))
    free = {day(x) for x in flatten([off]) if x not in (None, "")}
    step = _dt.timedelta(days=1 if n > 0 else -1)
    if abs(n) > 200_000:
        bad("#NUM!")
    while n:
        d += step
        if d.weekday() < 5 and d not in free:
            n -= 1 if n > 0 else -1
    return _serial(d)


def datedif(a, z, unit) -> float:
    a, z, unit = day(a), day(z), to_str(unit).upper()
    if a > z:
        bad("#NUM!")
    m = (z.year - a.year) * 12 + z.month - a.month - (z.day < a.day)
    if unit == "D":
        return float((z - a).days)
    if unit in ("M", "Y", "YM"):
        return float({"M": m, "Y": m // 12, "YM": m % 12}[unit])
    return bad("#NUM!")


def weekday(d, kind=1) -> float:
    w, kind = day(d).weekday(), int(to_num(kind))       # Monday is 0
    if kind == 1:
        return float((w + 1) % 7 + 1)
    if kind == 2:
        return float(w + 1)
    return float(w) if kind == 3 else bad("#NUM!")


# ---- money ----------------------------------------------------------------------------
def grow(rate, n):
    return (1 + rate) ** n


def pmt(rate, n, pv, fv=0, when=0) -> float:
    rate, n, pv, fv, when = map(to_num, (rate, n, pv, fv, when))
    if not n:
        bad("#NUM!")
    if not rate:
        return -(pv + fv) / n
    g = grow(rate, n)
    return -(pv * g + fv) * rate / ((g - 1) * (1 + rate * bool(when)))


def fv(rate, n, pay, pv=0, when=0) -> float:
    rate, n, pay, pv, when = map(to_num, (rate, n, pay, pv, when))
    if not rate:
        return -(pv + pay * n)
    g = grow(rate, n)
    return -(pv * g + pay * (1 + rate * bool(when)) * (g - 1) / rate)


def pv(rate, n, pay, end=0, when=0) -> float:
    rate, n, pay, end, when = map(to_num, (rate, n, pay, end, when))
    if not rate:
        return -(end + pay * n)
    g = grow(rate, n)
    return -(end + pay * (1 + rate * bool(when)) * (g - 1) / rate) / g


def nper(rate, pay, now, end=0, when=0) -> float:
    rate, pay, now, end, when = map(to_num, (rate, pay, now, end, when))
    if not rate:
        return -(now + end) / pay if pay else bad("#NUM!")
    p = pay * (1 + rate * bool(when)) / rate
    try:
        return math.log((p - end) / (p + now)) / math.log(1 + rate)
    except (ValueError, ZeroDivisionError):
        bad("#NUM!")


def ipmt(rate, per, n, now, end=0, when=0) -> float:
    r, k, w = to_num(rate), to_num(per), bool(to_num(when))
    if not 1 <= k <= to_num(n):
        bad("#NUM!")
    if w and k == 1:
        return 0.0
    owed = fv(r, k - 1 - w, pmt(rate, n, now, end, when), now if not w else to_num(now) + pmt(rate, n, now, end, when))
    return owed * r


def root(f, lo=-0.99, hi=10.0) -> float:
    """Where f crosses nothing, by looking for a change of sign and halving."""
    pts = [lo + (hi - lo) * (i / 400) ** 2 for i in range(401)]
    prev = None
    for x in pts:
        try:
            y = f(x)
        except (OverflowError, ZeroDivisionError):
            prev = None
            continue
        if y == 0:
            return x
        if prev and prev[1] * y < 0:
            a, b, fa = prev[0], x, prev[1]
            for _ in range(200):
                m = (a + b) / 2
                fm = f(m)
                if fa * fm <= 0:
                    b = m
                else:
                    a, fa = m, fm
            return (a + b) / 2
        prev = (x, y)
    return bad("#NUM!")


def rate(n, pay, now, end=0, when=0, _guess=0.1) -> float:
    n, pay, now, end, when = map(to_num, (n, pay, now, end, when))

    def f(r):
        if abs(r) < 1e-12:
            return now + pay * n + end
        g = grow(r, n)
        return now * g + pay * (1 + r * bool(when)) * (g - 1) / r + end
    return root(f)


def npv(r, *flows) -> float:
    r = to_num(r)
    return sum(v / (1 + r) ** (i + 1) for i, v in enumerate(numbers(flows)))


def irr(flows, _guess=0.1) -> float:
    v = numbers([block(flows)])
    if not (any(x > 0 for x in v) and any(x < 0 for x in v)):
        bad("#NUM!")
    return root(lambda r: sum(x / (1 + r) ** i for i, x in enumerate(v)))


# ---- statistics --------------------------------------------------------------------------
def percentile(area, p) -> float:
    v, p = sorted(numbers([block(area)])), to_num(p)
    if not v or not 0 <= p <= 1:
        bad("#NUM!")
    k = (len(v) - 1) * p
    i = int(k)
    return v[i] + (v[min(i + 1, len(v) - 1)] - v[i]) * (k - i)


def nth(area, k, big) -> float:
    v, k = sorted(numbers([block(area)]), reverse=big), int(to_num(k))
    return v[k - 1] if 1 <= k <= len(v) else bad("#NUM!")


def rank(x, area, up=0) -> float:
    v, x = numbers([block(area)]), to_num(x)
    if x not in v:
        bad("#N/A")
    return 1.0 + sum(y < x if to_num(up) else y > x for y in v)


def mode(*a) -> float:
    v = numbers(a)
    m = statistics.mode(v) if v else bad("#N/A")
    return m if v.count(m) > 1 else bad("#N/A")


def stat(f, least):
    def g(*a):
        v = numbers(a)
        return f(v) if len(v) >= least else bad("#DIV/0!")
    return g


def subtotal(kind, *a) -> float:
    k = int(to_num(kind)) % 100
    name = {1: "AVERAGE", 2: "COUNT", 3: "COUNTA", 4: "MAX", 5: "MIN", 6: "PRODUCT", 7: "STDEV", 8: "STDEVP", 9: "SUM", 10: "VAR", 11: "VARP"}.get(k)
    return F.FUNCS[name](*a) if name else bad()


# ---- text and numbers -------------------------------------------------------------------------
def text(v, fmt) -> str:
    fmt = to_str(fmt)
    if isinstance(v, str):
        return v
    n = to_num(v)
    if re.search(r"[dyhs]|m{1,4}", re.sub(r'"[^"]*"', "", fmt), re.I) and not re.search(r"[0#]", fmt):
        d, s = day(n), secs(n)
        half = re.search(r"am/pm", fmt, re.I)
        h = s // 3600
        out, last = [], ""
        for m in re.finditer(r'"([^"]*)"|\\(.)|(am/pm)|(d{1,4}|m{1,4}|y{2,4}|h{1,2}|s{1,2})|(.)', fmt, re.I | re.S):
            t = (m[4] or "").lower()
            if m[1] is not None or m[2]:
                out.append(m[1] or m[2] or "")
            elif m[3]:
                out.append(tr("AM") if h < 12 else tr("PM"))
            elif t:
                minute = t[0] == "m" and len(t) < 3 and (last == "h" or re.match(r"[^a-z]*s", fmt[m.end():], re.I))
                hh = (h % 12 or 12) if half else h
                out.append({"d": f"{d.day}", "dd": f"{d.day:02}", "ddd": d.strftime("%a"), "dddd": d.strftime("%A"), "m": f"{s // 60 % 60}" if minute else f"{d.month}",
                            "mm": f"{s // 60 % 60:02}" if minute else f"{d.month:02}", "mmm": d.strftime("%b"), "mmmm": d.strftime("%B"), "yy": f"{d.year % 100:02}",
                            "h": f"{hh}", "hh": f"{hh:02}", "s": f"{s % 60}", "ss": f"{s % 60:02}"}.get(t, f"{d.year}"))
                last = t[0]
            else:
                out.append(m[5])
        return "".join(out)
    part = fmt.split(";")
    if n < 0 and len(part) > 1:
        fmt, n = part[1], -n
    elif n == 0 and len(part) > 2:
        fmt = part[2]
    else:
        fmt = part[0]
    m = re.search(r"[#0?][#0?,]*(?:\.([#0?]+))?", fmt)
    if not m:
        return fmt.replace('"', "")
    pct = "%" in fmt
    x = F._round(n * 100 if pct else n, len(m[1] or ""))
    whole = m[0].split(".")[0]
    s = f"{abs(x):{',' if ',' in whole else ''}.{len(m[1] or '')}f}"
    if m[1]:
        a, b = s.split(".")
        least = len(m[1].rstrip("#?"))
        while len(b) > least and b.endswith("0"):
            b = b[:-1]
        s = a + ("." + b if b else ".")
    least = whole.replace(",", "").count("0")
    a, dot, b = s.partition(".")
    if len(a.replace(",", "")) < least:
        a = a.zfill(least)
    if not least and a == "0":
        a = ""
    return ("-" if x < 0 else "") + (fmt[:m.start()] + a + dot + b + fmt[m.end():]).replace('"', "").replace("\\", "")


def substitute(s, old, new, which=None) -> str:
    s, old, new = to_str(s), to_str(old), to_str(new)
    if which is None or not old:
        return s.replace(old, new) if old else s
    parts, k = s.split(old), int(to_num(which))
    return old.join(parts[:k]) + new + old.join(parts[k:]) if 1 <= k < len(parts) else s


def find(what, where, start=1, fold=False) -> float:
    a, b, i = to_str(what), to_str(where), int(to_num(start)) - 1
    if i < 0:
        bad()
    if fold:
        rx = "".join({"*": ".*?", "?": "."}.get(c, re.escape(c)) for c in a)
        m = re.compile(rx, re.I | re.S).search(b, i)
        return float(m.start() + 1) if m else bad()
    k = b.find(a, i)
    return float(k + 1) if k >= 0 else bad()


def value(s) -> float:
    from .workbook import parse_literal
    v = parse_literal(to_str(s)) if isinstance(s, str) else to_num(s)
    return v if isinstance(v, float) else bad()


def step(x, m, up) -> float:
    x, m = to_num(x), to_num(m)
    if not m:
        return 0.0 if up else bad("#DIV/0!")
    if x > 0 > m:
        bad("#NUM!")
    k = x / m
    r = round(k)
    k = r if abs(k - r) < 1e-9 * max(1, abs(k)) else (math.ceil(k) if up else math.floor(k))
    return k * m


def even(x, odd=0) -> float:
    x = to_num(x)
    n = math.ceil(abs(x) - 1e-12)
    n += (n % 2) != odd
    return float(math.copysign(n, x)) if n else 0.0


def choose(i, *a):
    i = int(to_num(i))
    return a[i - 1] if 1 <= i <= len(a) else bad()


def switch(v, *a):
    for k, out in zip(a[::2], a[1::2]):
        if same(v, k):
            return out
    return a[-1] if len(a) % 2 else bad("#N/A")


def first_true(*a):
    for c, out in zip(a[::2], a[1::2]):
        if to_bool(c):
            return out
    return bad("#N/A")


def mod(x, y) -> float:
    x, y = to_num(x), to_num(y)
    return x - y * math.floor(x / y) if y else bad("#DIV/0!")


def error(v) -> bool:
    return isinstance(v, str) and v in F.ERRORS


def one(f):
    return lambda x: f(to_num(x))


def comb(n, k):
    n, k = int(to_num(n)), int(to_num(k))
    return math.comb(n, k) if n >= k >= 0 else bad("#NUM!")


def join(gap, skip, *a) -> str:
    return to_str(gap).join(to_str(v) for v in flatten(a) if not (to_bool(skip) and v in (None, "")))


def averageifs(rng, *p) -> float:
    v = _nums(ifs(rng, p))
    return sum(v) / len(v) if v else bad("#DIV/0!")


num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
MORE = {
    "MOD": mod, "TRUNC": lambda x, d=0: F._round(x, d, -1), "SIGN": one(lambda x: float((x > 0) - (x < 0))), "EXP": one(math.exp), "LN": one(math.log), "LOG10": one(math.log10),
    "LOG": lambda x, b=10: math.log(to_num(x)) / math.log(to_num(b)) if to_num(b) != 10 else math.log10(to_num(x)), "SIN": one(math.sin), "COS": one(math.cos), "TAN": one(math.tan),
    "ASIN": one(math.asin), "ACOS": one(math.acos), "ATAN": one(math.atan), "ATAN2": lambda x, y: math.atan2(to_num(y), to_num(x)), "SINH": one(math.sinh), "COSH": one(math.cosh),
    "TANH": one(math.tanh), "RADIANS": one(math.radians), "DEGREES": one(math.degrees), "FACT": lambda x: math.factorial(int(to_num(x))) if 0 <= to_num(x) <= 170 else bad("#NUM!"),
    "COMBIN": comb, "PERMUT": lambda n, k: math.perm(int(to_num(n)), int(to_num(k))), "GCD": lambda *a: math.gcd(*(int(x) for x in numbers(a))), "LCM": lambda *a: math.lcm(*(int(x) for x in numbers(a))),
    "CEILING": lambda x, m=1: step(x, m, True), "FLOOR": lambda x, m=1: step(x, m, False), "MROUND": lambda x, m: F._round(to_num(x) / to_num(m)) * to_num(m) if to_num(m) else 0.0,
    "EVEN": even, "ODD": lambda x: even(x, 1), "RAND": lambda: random.random(), "RANDBETWEEN": lambda a, b: float(random.randint(math.ceil(to_num(a)), math.floor(to_num(b)))),
    "QUOTIENT": lambda x, y: float(math.trunc(to_num(x) / to_num(y))), "SUMSQ": lambda *a: sum(x * x for x in numbers(a)), "SUMPRODUCT": sumproduct, "SUBTOTAL": subtotal,
    "SUMIFS": lambda r, *p: sum(_nums(ifs(r, p))), "COUNTIFS": lambda r, c, *p: float(len(ifs(r, (r, c) + p))), "AVERAGEIFS": averageifs,
    "MAXIFS": lambda r, *p: max(_nums(ifs(r, p)), default=0.0), "MINIFS": lambda r, *p: min(_nums(ifs(r, p)), default=0.0),
    "MATCH": match, "INDEX": index, "HLOOKUP": hlookup, "LOOKUP": lookup, "XLOOKUP": xlookup, "CHOOSE": choose, "SWITCH": switch, "IFS": first_true,
    "ROWS": lambda a: float(len(block(a))), "COLUMNS": lambda a: float(len(block(a)[0])),
    "YEAR": lambda d: float(day(d).year), "MONTH": lambda d: float(day(d).month), "DAY": lambda d: float(day(d).day), "WEEKDAY": weekday,
    "WEEKNUM": lambda d, k=1: float(((day(d) - _dt.date(day(d).year, 1, 1)).days + (_dt.date(day(d).year, 1, 1).weekday() + (1 if to_num(k) == 1 else 0)) % 7) // 7 + 1),
    "ISOWEEKNUM": lambda d: float(day(d).isocalendar()[1]), "HOUR": lambda d: float(secs(d) // 3600), "MINUTE": lambda d: float(secs(d) // 60 % 60), "SECOND": lambda d: float(secs(d) % 60),
    "TIME": lambda h, m, s: (to_num(h) * 3600 + to_num(m) * 60 + to_num(s)) / 86400 % 1, "EDATE": lambda d, n: _serial(months(day(d), int(to_num(n)))),
    "EOMONTH": lambda d, n: _serial(months(day(d).replace(day=1), int(to_num(n)) + 1)) - 1, "DAYS": lambda z, a: float((day(z) - day(a)).days), "DATEDIF": datedif,
    "NETWORKDAYS": workdays, "WORKDAY": workday, "DATEVALUE": lambda s: _serial(day(s)),
    "PMT": pmt, "FV": fv, "PV": pv, "NPER": nper, "IPMT": ipmt, "PPMT": lambda r, k, n, p, e=0, w=0: pmt(r, n, p, e, w) - ipmt(r, k, n, p, e, w), "RATE": rate, "NPV": npv, "IRR": irr,
    "SLN": lambda c, s, n: (to_num(c) - to_num(s)) / to_num(n),
    "STDEVP": stat(statistics.pstdev, 1), "VAR": stat(statistics.variance, 2), "VARP": stat(statistics.pvariance, 1), "MODE": mode, "GEOMEAN": stat(statistics.geometric_mean, 1),
    "HARMEAN": stat(statistics.harmonic_mean, 1), "LARGE": lambda a, k: nth(a, k, True), "SMALL": lambda a, k: nth(a, k, False), "RANK": rank, "PERCENTILE": percentile,
    "QUARTILE": lambda a, q: percentile(a, int(to_num(q)) / 4), "AVEDEV": stat(lambda v: sum(abs(x - sum(v) / len(v)) for x in v) / len(v), 1),
    "TEXT": text, "SUBSTITUTE": substitute, "REPLACE": lambda s, i, n, new: to_str(s)[:int(to_num(i)) - 1] + to_str(new) + to_str(s)[int(to_num(i)) - 1 + int(to_num(n)):],
    "FIND": find, "SEARCH": lambda a, b, i=1: find(a, b, i, True), "REPT": lambda s, n: to_str(s) * min(32767, max(0, int(to_num(n)))), "EXACT": lambda a, b: to_str(a) == to_str(b),
    "VALUE": value, "CHAR": lambda n: bytes([int(to_num(n)) & 255]).decode("cp1252", "replace"), "CODE": lambda s: float((to_str(s)[:1] or bad()).encode("cp1252", "replace")[0]),
    "CLEAN": lambda s: re.sub(r"[\x00-\x1f]", "", to_str(s)), "T": lambda v: v if isinstance(v, str) else "", "N": lambda v: to_num(v) if num(v) or isinstance(v, bool) else 0.0,
    "TEXTJOIN": join, "FIXED": lambda x, d=2, plain=False: f"{F._round(x, d):{'' if to_bool(plain) else ','}.{max(0, int(to_num(d)))}f}", "TRUE": lambda: True, "FALSE": lambda: False, "NA": lambda: bad("#N/A"),
    "ISBLANK": lambda v: v is None, "ISNUMBER": num, "ISTEXT": lambda v: isinstance(v, str) and not error(v), "ISNONTEXT": lambda v: not isinstance(v, str), "ISLOGICAL": lambda v: isinstance(v, bool),
    "ISEVEN": lambda x: int(to_num(x)) % 2 == 0, "ISODD": lambda x: int(to_num(x)) % 2 == 1, "XOR": lambda *a: sum(to_bool(v) for v in flatten(a) if v not in (None, "")) % 2 == 1,
}
MORE["STDEV.S"], MORE["STDEV.P"], MORE["VAR.S"], MORE["VAR.P"] = F.FUNCS["STDEV"], MORE["STDEVP"], MORE["VAR"], MORE["VARP"]
MORE["RANK.EQ"], MORE["MODE.SNGL"], MORE["PERCENTILE.INC"], MORE["QUARTILE.INC"] = rank, mode, percentile, MORE["QUARTILE"]

HELP = {
    "SUMIFS": "SUMIFS(sum_range, range, criteria, ...)", "COUNTIFS": "COUNTIFS(range, criteria, ...)", "AVERAGEIFS": "AVERAGEIFS(range, range, criteria, ...)", "SUMPRODUCT": "SUMPRODUCT(range1, range2, ...)",
    "INDEX": "INDEX(range, row, [column])", "MATCH": "MATCH(key, range, 0 for exact)", "XLOOKUP": "XLOOKUP(key, look_in, give_back, [if_missing])", "HLOOKUP": "HLOOKUP(key, table, row, [approximate])",
    "IFS": "IFS(test1, value1, test2, value2, ...)", "SWITCH": "SWITCH(value, case1, result1, ..., [otherwise])", "CHOOSE": "CHOOSE(number, first, second, ...)",
    "YEAR": "YEAR(date)", "MONTH": "MONTH(date)", "DAY": "DAY(date)", "WEEKDAY": "WEEKDAY(date, 2 for Monday first)", "EDATE": "EDATE(date, months)", "EOMONTH": "EOMONTH(date, months) last day of a month",
    "NETWORKDAYS": "NETWORKDAYS(from, to, [holidays])", "WORKDAY": "WORKDAY(from, days, [holidays])", "DATEDIF": 'DATEDIF(from, to, "D", "M" or "Y")',
    "PMT": "PMT(rate, payments, loan) payment on a loan", "FV": "FV(rate, periods, payment, [start]) savings at the end", "PV": "PV(rate, periods, payment)", "NPER": "NPER(rate, payment, loan)",
    "RATE": "RATE(payments, payment, loan)", "IPMT": "IPMT(rate, which, payments, loan) interest part", "PPMT": "PPMT(rate, which, payments, loan) loan part", "NPV": "NPV(rate, amounts)", "IRR": "IRR(amounts)",
    "LARGE": "LARGE(range, n) nth largest", "SMALL": "SMALL(range, n) nth smallest", "RANK": "RANK(number, range)", "MODE": "MODE(range) most common", "PERCENTILE": "PERCENTILE(range, 0 to 1)",
    "TEXT": 'TEXT(number, "0.00" or "dd mmm yyyy")', "SUBSTITUTE": "SUBSTITUTE(text, old, new)", "FIND": "FIND(what, text)", "TEXTJOIN": "TEXTJOIN(between, skip_blank, range)", "TRIM": "TRIM(text)",
    "CEILING": "CEILING(number, step) round up", "FLOOR": "FLOOR(number, step) round down", "ROUNDUP": "ROUNDUP(number, digits)", "ROUNDDOWN": "ROUNDDOWN(number, digits)", "DATE": "DATE(year, month, day)",
}


def guard(f):
    def g(*a):
        try:
            return f(*a)
        except (OverflowError, statistics.StatisticsError):
            raise FormulaError("#NUM!") from None
        except (ValueError, IndexError):
            raise FormulaError("#VALUE!") from None
    return g


def install() -> None:
    F.FUNCS.update({k: guard(v) for k, v in MORE.items()})
    F.FUNCTION_HELP.update(HELP)
