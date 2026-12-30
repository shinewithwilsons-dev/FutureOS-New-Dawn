# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The maths behind Future Calculator. No window here, so it can be tested on its own.

Whole numbers and decimals are kept as exact fractions, so 0.1 + 0.2 is 0.3 and 1 / 3 * 3 is 1. Roots, logs and angles are
worked out to 50 digits and shown to fewer.
"""
from __future__ import annotations

import math
import random
import re
from decimal import Decimal, DivisionByZero, InvalidOperation, Overflow, getcontext, localcontext
from fractions import Fraction
from .i18n import tr

DIGITS = 50
MOST_BITS = 200_000         # an exact number bigger than this is worked out in decimals instead


class CalcError(ValueError):
    """Shown to the person as it is."""


# ---- numbers --------------------------------------------------------------------------------
def dec(v) -> Decimal:
    if isinstance(v, Decimal):
        return v
    return Decimal(v.numerator) / Decimal(v.denominator)


def tidy(v):
    """A worked-out number that lands on a whole number or short decimal, to 45 digits, becomes exact again."""
    if isinstance(v, Fraction):
        return v
    if not v.is_finite():
        raise CalcError(tr("Too big to work out"))
    if v == 0:
        return Fraction(0)
    if abs(v.adjusted()) < 30:
        with localcontext() as c:
            c.prec = 45
            r = (+v).normalize()
        if len(r.as_tuple().digits) <= 25:
            return Fraction(r)
    return v


def _pair(a, b, op):
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        r = {"+": a.__add__, "-": a.__sub__, "*": a.__mul__}[op](b)
        if r.numerator.bit_length() + r.denominator.bit_length() < MOST_BITS:
            return r
    x, y = dec(a), dec(b)
    return x + y if op == "+" else x - y if op == "-" else x * y


def add(a, b): return _pair(a, b, "+")
def sub(a, b): return tidy_zero(_pair(a, b, "-"), a)
def mul(a, b): return _pair(a, b, "*")


def tidy_zero(r, near):
    """√2 − √2 is nothing, not 1e-50."""
    if isinstance(r, Decimal) and r and near and abs(r) < abs(dec(near)) * Decimal(10) ** -(DIGITS + 2):
        return Fraction(0)
    return r


def div(a, b):
    if not b:
        raise CalcError(tr("Can't divide by zero"))
    if isinstance(a, Fraction) and isinstance(b, Fraction):
        return a / b
    return dec(a) / dec(b)


def whole(v, what="This") -> int:
    v = tidy(v)
    if not isinstance(v, Fraction) or v.denominator != 1:
        raise CalcError(tr("{what} needs whole numbers", what=what))
    return v.numerator


def root(a, n: int):
    if n == 0:
        raise CalcError(tr("There is no 0th root"))
    if n < 0:
        return div(Fraction(1), root(a, -n))
    if a < 0:
        if n % 2 == 0:
            raise CalcError(tr("A negative number has no real root here"))
        return -root(-a, n)
    if isinstance(a, Fraction) and a.numerator.bit_length() < MOST_BITS:
        p, q = iroot(a.numerator, n), iroot(a.denominator, n)
        if p ** n == a.numerator and q ** n == a.denominator:
            return Fraction(p, q)
    d = dec(a)
    return d.sqrt() if n == 2 else (d.ln() / n).exp() if d else Fraction(0)


def iroot(x: int, n: int) -> int:
    if n == 2:
        return math.isqrt(x)
    if x < 2 or n >= x.bit_length():
        return min(x, 1)
    r = 1 << -(-x.bit_length() // n)
    while True:
        s = ((n - 1) * r + x // r ** (n - 1)) // n
        if s >= r:
            return r
        r = s


def power(a, b):
    b = tidy(b)
    if isinstance(b, Fraction):
        if b.denominator == 1:
            n = b.numerator
            if not a:
                if n <= 0:
                    raise CalcError("0 to the power 0 has no answer" if n == 0 else tr("Can't divide by zero"))
                return Fraction(0)
            if isinstance(a, Fraction) and abs(n) * max(a.numerator.bit_length(), a.denominator.bit_length()) < MOST_BITS:
                return a ** n
            if a in (1, -1):
                return Fraction(1 if a == 1 or n % 2 == 0 else -1)
            return dec(a) ** n
        if b.denominator <= 1000 and (a >= 0 or b.denominator % 2) and abs(b.numerator) < 100_000:
            return power(root(a, b.denominator), Fraction(b.numerator))
    if a < 0:
        raise CalcError(tr("That power of a negative number isn't a real number"))
    if not a:
        if b <= 0:
            raise CalcError(tr("Can't divide by zero"))
        return Fraction(0)
    return dec(a) ** dec(b)


# ---- circles ------------------------------------------------------------------------------------
def _atan_inv(n: int) -> Decimal:
    """atan(1/n)"""
    t = Decimal(1) / n
    total, k, n2 = t, 1, n * n
    while True:
        t = -t / n2
        k += 2
        new = total + t / k
        if new == total:
            return total
        total = new


with localcontext() as _c:
    _c.prec = DIGITS + 12
    PI = 4 * (4 * _atan_inv(5) - _atan_inv(239))
    E = Decimal(1).exp()
    PHI = (1 + Decimal(5).sqrt()) / 2


def _sin_series(x: Decimal) -> Decimal:
    t = total = x
    k, x2 = 1, x * x
    while t:
        t = -t * x2 / ((k + 1) * (k + 2))
        k += 2
        new = total + t
        if new == total:
            break
        total = new
    return total


NICE = {0: Fraction(0), 30: Fraction(1, 2), 90: Fraction(1)}


def _sin_turns(q) -> object:
    """sin of q degrees, q exact."""
    q = q % 360
    sign = 1
    if q >= 180:
        q, sign = q - 180, -1
    if q > 90:
        q = 180 - q
    if q in NICE:
        return sign * NICE[q]
    x = dec(q) * PI / 180
    if q > 45:                                      # cos of the small angle is quicker and as exact
        s = _sin_series(dec(90 - q) * PI / 180)
        return sign * (1 - s * s).sqrt()
    return sign * _sin_series(x)


UNITS = {"deg": Fraction(1), "grad": Fraction(9, 10)}


def _sin_rad(x: Decimal) -> Decimal:
    if x.adjusted() > 40:
        raise CalcError(tr("That angle is too big"))
    with localcontext() as c:
        c.prec = DIGITS + 12 + max(0, x.adjusted())
        pi = PI if x.adjusted() <= 0 else _pi(c.prec)
        x = x % (2 * pi)
        if x < 0:
            x += 2 * pi
        sign = 1
        if x > pi:
            x, sign = x - pi, -1
        if x > pi / 2:
            x = pi - x
        x = x / 27                                  # three times: sin 3a = 3 sin a - 4 sin³ a
        s = _sin_series(x)
        for _ in range(3):
            s = 3 * s - 4 * s ** 3
        return sign * s


def _pi(prec: int) -> Decimal:
    return 4 * (4 * _atan_inv(5) - _atan_inv(239))


def _snap(v):
    """Radians only ever come close to a clean answer (sin π), so a difference in the last digits is nothing."""
    if isinstance(v, Decimal):
        if abs(v) < Decimal(10) ** -(DIGITS - 5):
            return Fraction(0)
        for n in (1, -1, Fraction(1, 2), Fraction(-1, 2)):
            if abs(v - dec(Fraction(n))) < Decimal(10) ** -(DIGITS - 5):
                return Fraction(n)
    return v


def sin(x, mode="deg"):
    if mode == "rad":
        return _snap(_sin_rad(dec(x)))
    return _sin_turns(Fraction(tidy(x)) * UNITS[mode])


def cos(x, mode="deg"):
    if mode == "rad":
        return _snap(_sin_rad(PI / 2 - dec(x)))
    return _sin_turns(90 - Fraction(tidy(x)) * UNITS[mode])


def tan(x, mode="deg"):
    c = cos(x, mode)
    if not c:
        raise CalcError("tan has no answer there")
    s = sin(x, mode)
    if isinstance(s, Decimal) and isinstance(c, Decimal) and abs(abs(s) - abs(c)) < Decimal(10) ** -(DIGITS - 5):
        return Fraction(1 if (s > 0) == (c > 0) else -1)
    return div(s, c)


def _atan(x: Decimal) -> Decimal:
    sign = -1 if x < 0 else 1
    x = abs(x)
    flip = x > 1
    if flip:
        x = 1 / x
    for _ in range(3):                              # halve the angle until the series is short
        x = x / (1 + (1 + x * x).sqrt())
    t = total = x
    k, x2 = 1, x * x
    while t:
        t = -t * x2
        k += 2
        new = total + t / k
        if new == total:
            break
        total = new
    total *= 8
    return sign * (PI / 2 - total if flip else total)


def _angle(r: Decimal, mode):
    return r if mode == "rad" else tidy(r * 180 / PI / dec(UNITS[mode]))


def atan(x, mode="deg"):
    return _angle(_atan(dec(x)), mode)


def asin(x, mode="deg"):
    if abs(x) > 1:
        raise CalcError(tr("That only works from −1 to 1"))
    d = dec(x)
    return _angle(PI / 2 * (1 if d > 0 else -1) if abs(d) == 1 else _atan(d / (1 - d * d).sqrt()), mode)


def acos(x, mode="deg"):
    if abs(x) > 1:
        raise CalcError(tr("That only works from −1 to 1"))
    d = dec(x)
    return _angle(PI / 2 - dec(asin(x, "rad")), mode) if d else _angle(PI / 2, mode)


# ---- other functions --------------------------------------------------------------------------------
def ln(x):
    if x <= 0:
        raise CalcError(tr("A log needs a number above zero"))
    return tidy(dec(x).ln())


def log(x, base=None):
    if x <= 0:
        raise CalcError(tr("A log needs a number above zero"))
    if base is None:
        return tidy(dec(x).log10())
    if base <= 0 or base == 1:
        raise CalcError(tr("That can't be the base of a log"))
    return tidy(dec(x).ln() / dec(base).ln())


def exp(x):
    return dec(x).exp() if x else Fraction(1)


def sinh(x):
    d = dec(x)
    if abs(d) < Decimal("0.01"):
        t = total = d
        for k in range(2, 60, 2):
            t = t * d * d / (k * (k + 1))
            total += t
        return total
    return (d.exp() - (-d).exp()) / 2


def cosh(x):
    return (dec(x).exp() + (-dec(x)).exp()) / 2


def tanh(x):
    if abs(x) > 200:
        return Fraction(1 if x > 0 else -1)
    return dec(sinh(x)) / cosh(x)


def asinh(x):
    d = abs(dec(x))
    r = (d + (d * d + 1).sqrt()).ln()
    return r if x >= 0 else -r


def acosh(x):
    if x < 1:
        raise CalcError(tr("That only works from 1 upwards"))
    d = dec(x)
    return (d + (d * d - 1).sqrt()).ln()


def atanh(x):
    if abs(x) >= 1:
        raise CalcError(tr("That only works between −1 and 1"))
    d = dec(x)
    return ((1 + d) / (1 - d)).ln() / 2


def fact(x):
    n = whole(x, "Factorial")
    if n < 0:
        raise CalcError(tr("Factorial needs 0 or more"))
    if n > 10_000:
        raise CalcError(tr("That factorial is too big (10,000 at most)"))
    return Fraction(math.factorial(n))


def rounded(x, n=Fraction(0)):
    n = whole(n, "Rounding")
    if abs(n) > 100:
        raise CalcError(tr("Too many places"))
    k = Fraction(10) ** n
    v = Fraction(tidy(x)) * k
    r = math.floor(abs(v) + Fraction(1, 2))
    return Fraction(r if v >= 0 else -r) / k


def several(f):
    def g(*a):
        if not a:
            raise CalcError(tr("Put some numbers in the brackets"))
        return f(a)
    return g


def total(a):
    r = Fraction(0)
    for x in a:
        r = add(r, x)
    return r


def median(a):
    s = sorted(a)
    m = len(s) // 2
    return s[m] if len(s) % 2 else div(add(s[m - 1], s[m]), Fraction(2))


def spread(a):
    """Standard deviation of a sample."""
    if len(a) < 2:
        raise CalcError(tr("That needs two numbers or more"))
    mean = div(total(a), Fraction(len(a)))
    return root(div(total([mul(sub(x, mean), sub(x, mean)) for x in a]), Fraction(len(a) - 1)), 2)


def choose(n, k):
    n, k = whole(n, "nCr"), whole(k, "nCr")
    if not 0 <= k <= n or n > 100_000:
        raise CalcError("nCr needs 0 ≤ r ≤ n")
    return Fraction(math.comb(n, k))


def arrange(n, k):
    n, k = whole(n, "nPr"), whole(k, "nPr")
    if not 0 <= k <= n or n > 10_000:
        raise CalcError("nPr needs 0 ≤ r ≤ n")
    return Fraction(math.perm(n, k))


def modulo(a, b):
    if not b:
        raise CalcError(tr("Can't divide by zero"))
    a, b = Fraction(tidy(a)), Fraction(tidy(b))
    return a - b * (a // b)


FUNCS = {
    "ln": ln, "log": log, "log2": lambda x: log(x, Fraction(2)), "exp": exp, "sqrt": lambda x: root(x, 2), "cbrt": lambda x: root(x, 3),
    "root": lambda x, n: root(x, whole(n, "root")), "abs": abs, "floor": lambda x: Fraction(math.floor(tidy(x))), "ceil": lambda x: Fraction(math.ceil(tidy(x))),
    "round": rounded, "int": lambda x: Fraction(math.trunc(tidy(x))), "frac": lambda x: sub(x, Fraction(math.trunc(tidy(x)))), "fact": fact,
    "sinh": sinh, "cosh": cosh, "tanh": tanh, "asinh": asinh, "acosh": acosh, "atanh": atanh, "ncr": choose, "npr": arrange, "mod": modulo,
    "gcd": lambda *a: Fraction(math.gcd(*(whole(x, "gcd") for x in a))), "lcm": lambda *a: Fraction(math.lcm(*(whole(x, "lcm") for x in a))),
    "min": several(min), "max": several(max), "sum": several(total), "mean": several(lambda a: div(total(a), Fraction(len(a)))), "median": several(median), "sd": several(spread),
    "sign": lambda x: Fraction((x > 0) - (x < 0)), "rand": lambda: Fraction(random.randrange(10 ** 15), 10 ** 15),
}
ANGLES = {"sin": sin, "cos": cos, "tan": tan, "asin": asin, "acos": acos, "atan": atan}
OTHER_NAMES = {"arcsin": "asin", "arccos": "acos", "arctan": "atan", "average": "mean", "avg": "mean", "log10": "log", "ceiling": "ceil", "factorial": "fact", "stdev": "sd"}
CONST = {"pi": PI, "π": PI, "e": E, "phi": PHI, "φ": PHI, "tau": 2 * PI, "τ": 2 * PI}

# ---- reading what was typed -----------------------------------------------------------------------------
SWAPS = str.maketrans({"×": "*", "·": "*", "✕": "*", "÷": "/", "∕": "/", "−": "-", "–": "-", "—": "-", "²": "\ue002", "³": "\ue003", "√": "\ue000", "∛": "\ue001",
                       "[": "(", "]": ")", "{": "(", "}": ")", "\u00a0": " ", "\u202f": " ", "٫": ".", "٬": ","})
TOKEN = re.compile(r"\s*(?:(?P<num>(?:\d[\d']*\.?\d*|\.\d+)(?:[eE][+-]?\d+(?![\d.]*[A-Za-z(]))?)|(?P<name>[^\W\d_]+\d*(?:⁻¹)?)|(?P<op>\*\*|[-+*/^!%(),;=\ue000-\ue003]))", re.U)


def tokens(text: str) -> list[tuple[str, str]]:
    text = "".join(str(int(c)) if c.isdigit() and not c.isascii() and c not in "²³¹" else c for c in text).translate(SWAPS)
    # 1,234,567 is one number, unless the comma parts two numbers inside a function's brackets
    out, i, stack = [], 0, []
    while i < len(text):
        if not text[i:].strip():
            break
        m = TOKEN.match(text, i)
        if not m:
            raise CalcError(tr("I don't know “{text_i_strip_0}”", text_i_strip_0=text[i:].strip()[0]))
        k = m.lastgroup
        t = m[k]
        if k == "num" and not any(stack):
            g = re.compile(r"\s*\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d*)?").match(text, i)
            if g:
                m, t = g, g.group().strip().replace(",", "")
        if k == "name":
            t = t.lower().replace("⁻¹", "") if t not in ("E",) else "e"
            if m[k].endswith("⁻¹"):
                t = "a" + t
            t = OTHER_NAMES.get(t, t)
        if t == "(":
            stack.append(bool(out) and out[-1][0] == "name" and out[-1][1] in {**FUNCS, **ANGLES})
        elif t == ")" and stack:
            stack.pop()
        out.append((k, t.replace("'", "")))
        i = m.end()
    if len(out) > 5000:
        raise CalcError(tr("That is too long"))
    return out


class Percent:
    """10% on its own is 0.1; after + or - it is a part of what came before (200 + 10% = 220)."""
    def __init__(self, node): self.node = node


class Parser:
    """Makes a tree of tuples: ("num", v), ("name", n), ("call", n, args), (op, a, b), ("neg", a), ("!", a), Percent."""

    def __init__(self, text: str, names=()) -> None:
        self.t = tokens(text)
        self.i = 0
        self.names = set(names)
        self.deep = 0

    def peek(self): return self.t[self.i] if self.i < len(self.t) else ("", "")

    def take(self, what=None) -> str:
        k, t = self.peek()
        if what and t != what:
            raise CalcError(tr("A bracket is missing") if what in "()" else tr("That isn't finished"))
        self.i += 1
        return t

    def all(self):
        if not self.t:
            raise CalcError(tr("Type a sum"))
        if self.t[-1][1] == "=":
            self.t.pop()
        n = self.sum()
        if self.i < len(self.t):
            t = self.peek()[1]
            raise CalcError(tr("There's one bracket too many") if t == ")" else tr("Only one = please") if t == "=" else tr("I don't understand “{t}” there", t=t))
        return n

    def sum(self):
        self.deep += 1
        if self.deep > 150:
            raise CalcError(tr("Too many brackets inside each other"))
        a = self.product()
        while self.peek()[1] in ("+", "-") and self.peek()[0] == "op":
            op = self.take()
            a = (op, a, self.product())
        self.deep -= 1
        return a

    def product(self):
        a = self.sign()
        while True:
            k, t = self.peek()
            if k == "op" and t in "*/" and t:
                self.take()
                a = (t, a, self.sign())
            elif k == "name" and t in ("mod",) and self.t[self.i + 1:self.i + 2] != [("op", "(")]:
                self.take()
                a = ("mod", a, self.sign())
            elif k == "name" and t == "of":
                self.take()
                a = ("*", a, self.sign())
            elif k == "num" and self.t[self.i - 1][0] == "num":
                raise CalcError(tr("I don't understand “{t}” there", t=t))
            elif k in ("num", "name") or t in ("(", "\ue000", "\ue001") and t:       # 2π, 3(4+1)
                a = ("*", a, self.raised())
            else:
                return a

    def sign(self):
        k, t = self.peek()
        if t in ("+", "-") and k == "op":
            self.take()
            self.deep += 1
            if self.deep > 150:
                raise CalcError(tr("Too many signs in a row"))
            n = self.sign()
            self.deep -= 1
            return ("neg", n) if t == "-" else n
        return self.raised()

    def raised(self):
        a = self.after(self.atom())
        if self.peek()[1] in ("^", "**"):
            self.take()
            self.deep += 1
            if self.deep > 150:
                raise CalcError(tr("Too many powers in a row"))
            b = self.sign()                             # 2^-3, and 2^3^2 is 2^(3^2)
            self.deep -= 1
            a = ("^", a, b)
        return a

    def after(self, a):
        while True:
            t = self.peek()[1]
            if t == "!":
                a = ("call", "fact", [a])
            elif t == "%":
                a = Percent(a)
            elif t in ("\ue002", "\ue003") and t:
                a = ("^", a, ("num", Fraction(2 if t == "\ue002" else 3)))
            else:
                return a
            self.take()

    def atom(self):
        k, t = self.peek()
        if k == "num":
            self.take()
            m = re.fullmatch(r"(.*?)(?:[eE]([+-]?\d+))?", t)
            if m[2] and abs(int(m[2])) > 1_000_000 or len(t) > 20_000:
                raise CalcError(tr("Too big to work out"))
            if m[2] and abs(int(m[2])) > 5000:
                return ("num", Decimal(t))
            return ("num", Fraction(t.rstrip(".") if not m[2] else m[1].rstrip(".") + "e" + m[2]))
        if t == "(":
            self.take()
            n = self.sum()
            if self.peek()[1]:                          # brackets left open at the end are closed for you
                self.take(")")
            return n
        if t in ("\ue000", "\ue001") and t:
            self.take()
            return ("call", "sqrt" if t == "\ue000" else "cbrt", [self.raised()])
        if k == "name":
            self.take()
            if t in FUNCS or t in ANGLES:
                if self.peek()[1] in ("^", "\ue002", "\ue003") and t in ANGLES:         # sin²(30)
                    p = self.take()
                    n = ("num", Fraction(2 if p == "\ue002" else 3)) if p != "^" else self.atom()
                    return ("^", ("call", t, self.args()), n)
                return ("call", t, self.args())
            if t in CONST or t in self.names:
                return ("name", t)
            if all(c in "xyπe" or c in self.names for c in t):                             # xy is x × y
                n = ("name", t[0])
                for c in t[1:]:
                    n = ("*", n, ("name", c))
                return n
            raise CalcError(tr("I don't know “{t}”", t=t))
        raise CalcError(tr("That isn't finished") if not t else tr("I don't understand “{t}” there", t=t))

    def args(self) -> list:
        if self.peek()[1] != "(":
            return [self.raised()]                      # sin 30
        self.take()
        out = []
        while self.peek()[1] not in (")", ""):
            out.append(self.sum())
            if self.peek()[1] in (",", ";") and self.peek()[1]:
                self.take()
            elif self.peek()[1] not in (")", ""):
                raise CalcError(tr("A bracket is missing"))
        if self.peek()[1]:
            self.take()
        return out


def value(n, names: dict, mode: str):
    if isinstance(n, Percent):
        return div(value(n.node, names, mode), Fraction(100))
    k = n[0]
    if k == "num":
        return n[1]
    if k == "name":
        if n[1] in names:
            return names[n[1]]
        if n[1] in CONST:
            return CONST[n[1]]
        raise CalcError(tr("“{n_1}” has no value", n_1=n[1]))
    if k == "neg":
        return -value(n[1], names, mode)
    if k == "call":
        a = [value(x, names, mode) for x in n[2]]
        try:
            return ANGLES[n[1]](*a, mode=mode) if n[1] in ANGLES else FUNCS[n[1]](*a)
        except TypeError:
            raise CalcError(tr("{n_1} was given the wrong number of numbers", n_1=n[1])) from None
    a = value(n[1], names, mode)
    if isinstance(n[2], Percent) and k in "+-":
        part = div(mul(a, value(n[2].node, names, mode)), Fraction(100))
        return add(a, part) if k == "+" else sub(a, part)
    b = value(n[2], names, mode)
    return {"+": add, "-": sub, "*": mul, "/": div, "^": power, "mod": modulo}[k](a, b)


def work_out(text: str, mode: str = "deg", names: dict | None = None):
    """The answer as an exact Fraction, or a Decimal to 50 digits."""
    names = names or {}
    with localcontext() as c:
        c.prec = DIGITS + 8
        c.Emax, c.Emin = 999_999_999, -999_999_999
        try:
            return tidy(value(Parser(text, names).all(), names, mode))
        except (Overflow, InvalidOperation, OverflowError, MemoryError):
            raise CalcError(tr("Too big to work out")) from None
        except (DivisionByZero, ZeroDivisionError):
            raise CalcError(tr("Can't divide by zero")) from None
        except RecursionError:
            raise CalcError(tr("That is too long")) from None


# ---- showing the answer -----------------------------------------------------------------------------------
SUPER = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def show(v, digits: int = 16, group: str = ",", point: str = ".", style: str = "auto") -> str:
    """style: auto | sci | eng"""
    if not v:
        return "0"
    with localcontext() as c:
        c.prec = digits
        c.Emax, c.Emin = 999_999_999, -999_999_999
        if isinstance(v, Fraction) and v.denominator == 1 and style == "auto" and abs(v) < 10 ** max(digits, 21):
            d = Decimal(v.numerator)                    # whole numbers are shown whole
        else:
            d = +(Decimal(v.numerator) / Decimal(v.denominator) if isinstance(v, Fraction) else v)
    sign, ds, ex = d.as_tuple()
    s = "".join(map(str, ds))
    top = len(s) + ex - 1                               # power of ten of the first digit
    s = s.rstrip("0") or "0"
    minus = "−" if sign else ""
    if style == "auto" and -7 <= top < max(digits, 21):
        if top < 0:
            a, b = "0", "0" * (-top - 1) + s
        else:
            a, b = s[:top + 1].ljust(top + 1, "0"), s[top + 1:]
        a = re.sub(r"(?<=\d)(?=(\d{3})+$)", group, a) if group else a
        return minus + a + (point + b if b else "")
    first = top % 3 + 1 if style == "eng" else 1
    s = s.ljust(first, "0")
    return minus + s[:first] + (point + s[first:] if s[first:] else "") + f"×10{str(top - first + 1).translate(SUPER)}"


def plain(v) -> str:
    """For the clipboard and for typing back in: 1234.5, 1.5e+30"""
    s = show(v, 32, "", ".").replace("−", "-")
    m = re.fullmatch(r"(.*)×10([⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)", s)
    return m[1] + "e" + m[2].translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")) if m else s


def fraction(v) -> str:
    """7/4 -> 1 3/4, or nothing when it isn't a small fraction."""
    if not isinstance(v, Fraction) or v.denominator == 1 or v.denominator > 100_000:
        return ""
    w, r = divmod(abs(v.numerator), v.denominator)
    return ("−" if v < 0 else "") + (f"{w} " if w else "") + f"{r}/{v.denominator}"


# ---- programmer ----------------------------------------------------------------------------------------------
PTOKEN = re.compile(r"\s*(?:(?P<num>0[xX][0-9a-fA-F]+|0[bB][01]+|0[oO][0-7]+|[0-9a-fA-F][0-9a-fA-F_]*(?![G-Zg-z]))|(?P<name>[A-Za-z]+)|(?P<op><<|>>|\*\*|[-+*/%&|^~()=]))")
WORDS = {"and": "&", "or": "|", "xor": "^", "not": "~", "lsh": "<<", "rsh": ">>", "mod": "%", "nand": "nand", "nor": "nor", "rol": "rol", "ror": "ror"}
LEVEL = {"|": 1, "nor": 1, "^": 2, "&": 3, "nand": 3, "<<": 4, ">>": 4, "rol": 4, "ror": 4, "+": 5, "-": 5, "*": 6, "/": 6, "%": 6}


class Programmer:
    def __init__(self, base: int = 10, bits: int = 64, signed: bool = True) -> None:
        self.base, self.bits, self.signed = base, bits, signed

    def fit(self, n: int) -> int:
        n &= (1 << self.bits) - 1
        return n - (1 << self.bits) if self.signed and n >> (self.bits - 1) else n

    def raw(self, n: int) -> int:
        return n & ((1 << self.bits) - 1)

    def number(self, t: str) -> int:
        try:
            return int(t, 0) if re.match(r"0[xXoO]", t) or (self.base != 16 and re.match(r"0[bB]", t)) else int(t.replace("_", ""), self.base)
        except ValueError:
            raise CalcError(tr("“{t}” isn't a number in base {base}", t=t, base=self.base)) from None

    def read(self, text: str) -> list:
        out, i = [], 0
        text = text.translate(SWAPS)
        while text[i:].strip():
            w = re.compile(r"\s*([A-Za-z]+)").match(text, i)        # AND before the number A
            if w and w[1].lower() in WORDS:
                out.append(("op", WORDS[w[1].lower()])); i = w.end()
                continue
            m = PTOKEN.match(text, i)
            if not m or m.lastgroup == "name":
                raise CalcError(tr("I don't know “{x}”", x=(m or [text[i:].strip()[0]])[0].strip()))
            out.append((m.lastgroup, m[m.lastgroup])); i = m.end()
        if len(out) > 5000:
            raise CalcError(tr("That is too long"))
        return out

    def work_out(self, text: str) -> int:
        self.t, self.i = self.read(text), 0
        if self.t and self.t[-1][1] == "=":
            self.t.pop()
        if not self.t:
            raise CalcError(tr("Type a sum"))
        try:
            n = self.binary(0)
        except RecursionError:
            raise CalcError(tr("That is too long")) from None
        if self.i < len(self.t):
            raise CalcError(tr("I don't understand “{t_i_1}” there", t_i_1=self.t[self.i][1]))
        return n

    def binary(self, level: int) -> int:
        a = self.unary()
        while self.i < len(self.t) and self.t[self.i][0] == "op" and LEVEL.get(self.t[self.i][1], 0) > level:
            op = self.t[self.i][1]
            self.i += 1
            a = self.fit(self.do(op, a, self.binary(LEVEL[op])))
        return a

    def unary(self) -> int:
        if self.i >= len(self.t):
            raise CalcError(tr("That isn't finished"))
        k, t = self.t[self.i]
        self.i += 1
        if k == "num":
            return self.fit(self.number(t))
        if t == "(":
            n = self.binary(0)
            if self.i < len(self.t):
                if self.t[self.i][1] != ")":
                    raise CalcError(tr("A bracket is missing"))
                self.i += 1
            return n
        if t in ("-", "+", "~"):
            n = self.unary()
            return self.fit(-n if t == "-" else ~n if t == "~" else n)
        raise CalcError(tr("I don't understand “{t}” there", t=t))

    def do(self, op: str, a: int, b: int) -> int:
        n, ra, rb = self.bits, self.raw(a), self.raw(b)
        if op in ("<<", ">>") and b < 0:
            raise CalcError(tr("Can't move by less than nothing"))
        if op == "+": return a + b
        if op == "-": return a - b
        if op == "*": return a * b
        if op in "/%":
            if not b:
                raise CalcError(tr("Can't divide by zero"))
            q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            return q if op == "/" else a - b * q
        if op == "&": return ra & rb
        if op == "|": return ra | rb
        if op == "^": return ra ^ rb
        if op == "nand": return ~(ra & rb)
        if op == "nor": return ~(ra | rb)
        if op == "<<": return ra << b if b < n else 0
        if op == ">>": return a >> min(b, n)            # keeps the sign when numbers have signs
        k = b % n
        if op == "ror":
            k = (n - k) % n
        return ra << k | ra >> (n - k)

    def show(self, n: int, base: int | None = None, group: bool = True) -> str:
        base = base or self.base
        if base == 10:
            return f"{n:,}".replace("-", "−") if group else str(n)
        s = format(self.raw(n), {16: "X", 8: "o", 2: "b"}[base])
        if not group:
            return s
        k = {16: 4, 8: 3, 2: 4}[base]
        if base == 2:
            s = s.zfill(-(-len(s) // 4) * 4)
        return re.sub(rf"(?<=\w)(?=(\w{{{k}}})+$)", " ", s)


# ---- units --------------------------------------------------------------------------------------------------------
_f = Fraction
_pi_f = Fraction(PI)
UNIT = {        # kind: {name: (how many of the first unit, short names)}
    "Length": {"metre": (1, "m metres meter meters"), "kilometre": (1000, "km kilometres kilometer kilometers"), "centimetre": (_f("0.01"), "cm centimetres centimeter centimeters"),
               "millimetre": (_f("0.001"), "mm millimetres millimeter millimeters"), "micrometre": (_f("1e-6"), "µm um micron microns micrometres"), "nanometre": (_f("1e-9"), "nm nanometres"),
               "mile": (_f("1609.344"), "mi miles"), "yard": (_f("0.9144"), "yd yards"), "foot": (_f("0.3048"), "ft feet"), "inch": (_f("0.0254"), "in inches"),
               "nautical mile": (1852, "nmi nautical-miles"), "light year": (9460730472580800, "ly light-years")},
    "Weight": {"kilogram": (1, "kg kilos kilo kilograms"), "gram": (_f("0.001"), "g grams"), "milligram": (_f("1e-6"), "mg milligrams"), "tonne": (1000, "t tonnes"),
               "pound": (_f("0.45359237"), "lb lbs pounds"), "ounce": (_f("0.45359237") / 16, "oz ounces"), "stone": (_f("6.35029318"), "st stones"),
               "UK ton (long)": (_f("1016.0469088"), "long-ton"), "US ton (short)": (_f("907.18474"), "short-ton")},
    "Temperature": {"Celsius": (1, "c °c centigrade"), "Fahrenheit": (_f(5, 9), "f °f"), "kelvin": (1, "k kelvins")},
    "Volume": {"litre": (1, "l litres liter liters"), "millilitre": (_f("0.001"), "ml millilitres milliliter milliliters"), "centilitre": (_f("0.01"), "cl centilitres"), "cubic metre": (1000, "m3 m³"),
               "cubic centimetre": (_f("0.001"), "cm3 cm³ cc"), "UK gallon": (_f("4.54609"), "gal gallon gallons"), "UK pint": (_f("0.56826125"), "pt pint pints"),
               "UK fluid ounce": (_f("0.0284130625"), "floz fl-oz"), "US gallon": (_f("3.785411784"), "usgal us-gallon us-gallons"), "US pint": (_f("0.473176473"), "us-pint us-pints"),
               "US cup": (_f("0.2365882365"), "cup cups"), "US fluid ounce": (_f("0.0295735295625"), "us-floz"), "tablespoon (15 ml)": (_f("0.015"), "tbsp tablespoon tablespoons"),
               "teaspoon (5 ml)": (_f("0.005"), "tsp teaspoon teaspoons"), "cubic foot": (_f("28.316846592"), "ft3 ft³")},
    "Area": {"square metre": (1, "m2 m²"), "square kilometre": (1000000, "km2 km²"), "square centimetre": (_f("0.0001"), "cm2 cm²"), "hectare": (10000, "ha hectares"), "acre": (_f("4046.8564224"), "acres"),
             "square mile": (_f("2589988.110336"), "mi2 mi²"), "square yard": (_f("0.83612736"), "yd2 yd²"), "square foot": (_f("0.09290304"), "ft2 ft² sqft"), "square inch": (_f("0.00064516"), "in2 in²")},
    "Speed": {"metres per second": (1, "m/s mps"), "kilometres per hour": (_f(5, 18), "km/h kph kmh"), "miles per hour": (_f("0.44704"), "mph"), "knot": (_f(1852, 3600), "kn knots"),
              "feet per second": (_f("0.3048"), "ft/s fps"), "Mach (sea level)": (_f("340.29"), "mach")},
    "Time": {"second": (1, "s sec secs seconds"), "millisecond": (_f("0.001"), "ms milliseconds"), "microsecond": (_f("1e-6"), "µs us microseconds"), "minute": (60, "min mins minutes"),
             "hour": (3600, "h hr hrs hours"), "day": (86400, "d days"), "week": (604800, "wk weeks"), "month (average)": (2629746, "month months"), "year (average)": (31556952, "yr year years")},
    "Data": {"byte": (1, "b bytes"), "bit": (_f(1, 8), "bit bits"), "kilobyte": (1000, "kb kilobytes"), "megabyte": (10 ** 6, "mb megabytes"), "gigabyte": (10 ** 9, "gb gigabytes"), "terabyte": (10 ** 12, "tb terabytes"),
             "kibibyte": (1024, "kib"), "mebibyte": (1024 ** 2, "mib"), "gibibyte": (1024 ** 3, "gib"), "tebibyte": (1024 ** 4, "tib"), "megabit": (125000, "mbit megabits"), "gigabit": (125000000, "gbit gigabits")},
    "Energy": {"joule": (1, "j joules"), "kilojoule": (1000, "kj kilojoules"), "calorie": (_f("4.184"), "cal"), "food calorie (kcal)": (4184, "kcal calories"), "watt hour": (3600, "wh"),
               "kilowatt hour": (3600000, "kwh"), "BTU": (_f("1055.05585262"), "btu"), "electronvolt": (_f("1.602176634e-19"), "ev")},
    "Power": {"watt": (1, "w watts"), "kilowatt": (1000, "kw kilowatts"), "megawatt": (10 ** 6, "mw"), "horsepower (UK)": (_f("745.69987158227022"), "hp horsepower"), "metric horsepower": (_f("735.49875"), "ps"),
              "BTU per hour": (_f("1055.05585262") / 3600, "btu/h")},
    "Pressure": {"pascal": (1, "pa pascals"), "kilopascal": (1000, "kpa"), "bar": (100000, "bars"), "millibar": (100, "mbar hpa"), "PSI": (_f("6894.757293168361"), "psi"), "atmosphere": (101325, "atm"),
                 "millimetre of mercury": (_f("133.322387415"), "mmhg")},
    "Angle": {"degree": (1, "deg ° degrees"), "radian": (180 / _pi_f, "rad radians"), "gradian": (_f(9, 10), "grad gradians"), "arcminute": (_f(1, 60), "arcmin"), "arcsecond": (_f(1, 3600), "arcsec"), "full turn": (360, "turn turns")},
    "Fuel": {"litres per 100 km": (1, "l/100km"), "miles per UK gallon": (_f("454.609") / _f("1.609344"), "mpg"), "miles per US gallon": (_f("378.5411784") / _f("1.609344"), "us-mpg"), "kilometres per litre": (100, "km/l kpl")},
}


def convert(v, kind: str, a: str, b: str):
    v = Fraction(tidy(v))
    if kind == "Temperature":
        c = v if a == "Celsius" else (v - 32) * _f(5, 9) if a == "Fahrenheit" else v - _f("273.15")
        if c < _f("-273.15"):
            raise CalcError(tr("Nothing is colder than −273.15 °C"))
        return c if b == "Celsius" else c * _f(9, 5) + 32 if b == "Fahrenheit" else c + _f("273.15")
    x, y = Fraction(UNIT[kind][a][0]), Fraction(UNIT[kind][b][0])
    if kind == "Fuel":                                  # the others go up as litres per 100 km goes down
        if v <= 0:
            raise CalcError(tr("Type a number above zero"))
        litres = v if a == "litres per 100 km" else x / v
        return litres if b == "litres per 100 km" else y / litres
    return v * x / y


def find_unit(word: str):
    """[(kind, unit)] for a word such as km or miles."""
    exact = word.strip()
    w = exact.lower()
    out = []
    for kind, us in UNIT.items():
        for name, (_, short) in us.items():
            if w == name.lower() or w.replace(" ", "-") in short.split() or w in short.split():
                out.append((kind, name))
    return out


# ---- plain words, for Ultron and the entry line --------------------------------------------------------------------
SAYINGS = [(r"\b(?:what(?:'s| is| are)|calculate|work out|how much is|compute|tell me|please|convert|equals?)\b", " "), (r"\?+\s*$", ""), (r"\bto the power of\b|\braised to\b", "^"), (r"\bsquared\b", "^2"), (r"\bcubed\b", "^3"),
           (r"\b(?:the )?square root of\b", " sqrt "), (r"\b(?:the )?cube root of\b", " cbrt "), (r"\bmultiplied by\b|\btimes\b", "*"), (r"\bdivided by\b|\bover\b", "/"), (r"\bplus\b|\badd(?:ed to)?\b", "+"),
           (r"\bminus\b|\btake away\b|\bless\b", "-"), (r"\bper ?cent\b", "%"), (r"(?<=\d)\s+x\s+(?=[\d(.])|(?<=\d)x(?=\d)", "*"), (r"\bmillion\b", "*1000000"), (r"\bbillion\b", "*1000000000"), (r"\bthousand\b", "*1000")]


def words(text: str) -> str:
    for a, b in SAYINGS:
        text = re.sub(a, b, text, flags=re.I)
    return text.strip()


def ask(text: str, mode: str = "deg") -> tuple[str, str]:
    """A sum or a conversion in plain words -> (what was worked out, the answer)."""
    t = words(text)
    m = re.fullmatch(r"(.+?)\s*([a-zµ°²³/][\w°²³/\- ]*?)\s+(?:in|to|into|as)\s+([a-zµ°][\w°²³/\- ]*)", t, re.I)
    if m:
        for kind, a in find_unit(m[2]):
            for k2, b in find_unit(m[3]):
                if k2 == kind:
                    v = work_out(m[1], mode)
                    return tr("{show_v} {a} in {b}", show_v=show(v), a=a, b=b), show(convert(v, kind, a, b), 10)
    return t, show(work_out(t, mode))


# ---- graphs: quick, ordinary numbers ---------------------------------------------------------------------------------
def plot(text: str, mode: str = "rad"):
    """f(x) as a fast Python function giving float or None."""
    text = re.sub(r"^\s*(?:y|f\s*\(\s*x\s*\))\s*=", "", text)
    tree = Parser(text, {"x"}).all()
    turn = {"rad": 1.0, "deg": math.pi / 180, "grad": math.pi / 200}[mode]
    F = {"sin": lambda a: math.sin(a * turn), "cos": lambda a: math.cos(a * turn), "tan": lambda a: math.tan(a * turn), "asin": lambda a: math.asin(a) / turn, "acos": lambda a: math.acos(a) / turn,
         "atan": lambda a: math.atan(a) / turn, "ln": math.log, "log": lambda a, b=10.0: math.log(a) / math.log(b), "log2": math.log2, "exp": math.exp, "sqrt": math.sqrt, "cbrt": lambda a: math.copysign(abs(a) ** (1 / 3), a),
         "root": lambda a, n: math.copysign(abs(a) ** (1 / n), a) if n % 2 else a ** (1 / n) if a >= 0 else math.nan, "abs": abs, "floor": math.floor, "ceil": math.ceil, "round": lambda a, n=0: round(a, int(n)), "int": math.trunc, "frac": lambda a: a - math.trunc(a),
         "fact": lambda a: math.gamma(a + 1), "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "asinh": math.asinh, "acosh": math.acosh, "atanh": math.atanh, "mod": lambda a, b: a - b * math.floor(a / b),
         "min": min, "max": max, "sum": lambda *a: sum(a), "mean": lambda *a: sum(a) / len(a), "sign": lambda a: (a > 0) - (a < 0)}

    def make(n):
        if isinstance(n, Percent):
            f = make(n.node)
            return lambda x: f(x) / 100
        k = n[0]
        if k == "num":
            c = float(n[1])
            return lambda x: c
        if k == "name":
            if n[1] == "x":
                return lambda x: x
            if n[1] not in CONST:
                raise CalcError(tr("“{n_1}” has no value", n_1=n[1]))
            c = float(CONST[n[1]])
            return lambda x: c
        if k == "neg":
            f = make(n[1])
            return lambda x: -f(x)
        if k == "call":
            if n[1] not in F:
                raise CalcError(tr("{n_1} can't be drawn", n_1=n[1]))
            g, a = F[n[1]], [make(z) for z in n[2]]
            return lambda x: g(*(f(x) for f in a))
        f, g = make(n[1]), make(n[2])
        if k == "^":
            third = n[2][0] == "/" and n[2][1][0] == "num" == n[2][2][0] and n[2][2][1] % 2 == 1 if isinstance(n[2], tuple) else False

            def up(x):
                a, b = f(x), g(x)
                if a < 0 and third:                     # x^(1/3) goes on to the left, like cbrt
                    return (-1) ** int(n[2][1][1]) * abs(a) ** b
                r = a ** b
                return r if not isinstance(r, complex) else math.nan
            return up
        return {"+": lambda x: f(x) + g(x), "-": lambda x: f(x) - g(x), "*": lambda x: f(x) * g(x), "/": lambda x: f(x) / g(x), "mod": lambda x: f(x) % g(x)}[k]
    f = make(tree)

    def safe(x: float):
        try:
            y = float(f(x))
        except (ValueError, ZeroDivisionError, OverflowError, TypeError):
            return None
        return y if math.isfinite(y) else None
    return safe
