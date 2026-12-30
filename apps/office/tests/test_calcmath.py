# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Calculator's maths. Run: python -m unittest tests.test_calcmath"""
import math
import random
import unittest
from decimal import Decimal, localcontext
from fractions import Fraction as Fr

from future_office import calcmath as C

S = lambda t, m="deg", **k: C.show(C.work_out(t, m), **k)


class Sums(unittest.TestCase):
    def test_exact(self):
        for t, w in {"0.1+0.2": "0.3", "1/3*3": "1", "0.1*3-0.3": "0", "1.1*1.1": "1.21", "100*1.1": "110", "4.35*100": "435", "1-0.9-0.1": "0", "2/3+1/3": "1", "(1/7)*7": "1", "0.7+0.1": "0.8",
                     "9999999999999999+1": "10,000,000,000,000,000", "2^64": "18,446,744,073,709,551,616", "1/3": "0.3333333333333333", "2/3": "0.6666666666666667", "1/8": "0.125", "-2^2": "−4", "(-2)^2": "4",
                     "2^3^2": "512", "2^-2": "0.25", "8/2*4": "16", "8-3-2": "3", "2+3*4": "14", "(2+3)*4": "20", "-3--3": "0", "5!": "120", "3!!": "720", "10 mod 3": "1", "-10 mod 3": "2", "mod(10;3)": "1",
                     "1e3+1": "1,001", "1.5E-3": "0.0015", ".5+.5": "1", "5.": "5", "1,234.5+1": "1,235.5", "1,000,000/2": "500,000", "max(1,234)": "234", "max(1,2,3)": "3", "2(3+4)": "14", "(1+2)(3+4)": "21",
                     "10×3÷4−2": "5.5", "3²+4²": "25", "2³": "8", "√16": "4", "√16+9": "13", "∛27": "3", "((1+2)*3": "9", "7=": "7"}.items():
            with self.subTest(t):
                self.assertEqual(S(t), w)

    def test_percent(self):
        for t, w in {"200+10%": "220", "200-10%": "180", "50%": "0.5", "15% of 80": "12", "200*10%": "20", "80/50%": "160", "100+10%+10%": "121"}.items():
            self.assertEqual(S(t), w, t)

    def test_functions(self):
        for t, w in {"sin(30)": "0.5", "cos(60)": "0.5", "tan(45)": "1", "sin(180)": "0", "cos(90)": "0", "sin 30": "0.5", "sin²(45)+cos²(45)": "1", "asin(0.5)": "30", "acos(0.5)": "60", "atan(1)": "45", "sin(-30)": "−0.5",
                     "acos(-1)": "180", "sin⁻¹(1)": "90", "log(1000)": "3", "ln(e)": "1", "ln(e^2)": "2", "log(8,2)": "3", "log2(1024)": "10", "sqrt(2)^2": "2", "sqrt(2)*sqrt(8)": "4", "8^(1/3)": "2", "(-8)^(1/3)": "−2", "27^(2/3)": "9",
                     "root(32,5)": "2", "sqrt(1/4)": "0.5", "sqrt 2 - sqrt 2": "0", "e^0": "1", "abs(-3)": "3", "floor(-1.5)": "−2", "ceil(1.2)": "2", "round(2.5)": "3", "round(-2.5)": "−3", "round(3.14159,2)": "3.14", "int(-1.5)": "−1",
                     "frac(1.25)": "0.25", "nCr(5,2)": "10", "nPr(5,2)": "20", "gcd(12,18)": "6", "lcm(4,6)": "12", "mean(1,2,6)": "3", "median(1,9,4,6)": "5", "sd(2,4,4,4,5,5,7,9)": "2.138089935299395", "sum(1,2,3)": "6",
                     "2π": "6.283185307179586", "π": "3.141592653589793", "e": "2.718281828459045", "2e": "5.43656365691809", "phi": "1.618033988749895", "sinh(0)": "0", "cosh(0)": "1", "tanh(1000)": "1"}.items():
            with self.subTest(t):
                self.assertEqual(S(t), w)
        for t, w in {"sin(π)": "0", "cos(π)": "−1", "sin(π/6)": "0.5", "tan(π/4)": "1", "asin(1)": "1.570796326794897", "cos(π/3)": "0.5", "sin(1e10)": None}.items():
            if w:
                self.assertEqual(S(t, "rad"), w, t)
        self.assertEqual(S("sin(100)", "grad"), "1")
        self.assertAlmostEqual(float(C.work_out("sin(1e10)", "rad")), math.sin(1e10), 12)

    def test_forty_digits(self):
        """Against published digits."""
        for t, w in {"π": "3.1415926535897932384626433832795028841972", "e": "2.7182818284590452353602874713526624977572", "sqrt(2)": "1.4142135623730950488016887242096980785697", "ln(2)": "0.6931471805599453094172321214581765680755",
                     "phi": "1.6180339887498948482045868343656381177203"}.items():
            self.assertEqual(str(C.dec(C.work_out(t)))[:40], w[:40], t)

    def test_against_python(self):
        """Thousands of random sums, checked with Python's own maths."""
        r = random.Random(7)
        for _ in range(1500):
            a, b, c = (Fr(r.randint(-9999, 9999), 10 ** r.randint(0, 4)) for _ in range(3))
            d = lambda x: f"({C.plain(x)})"
            t, w = f"{d(a)}*{d(b)}-{d(c)}", a * b - c
            self.assertEqual(C.work_out(t), w, t)
            if b:
                self.assertEqual(C.work_out(f"{d(a)}/{d(b)}+{d(c)}"), a / b + c)
        F = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "atan": math.atan, "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "asinh": math.asinh, "exp": math.exp}
        for name, f in F.items():
            for _ in range(60):
                x = r.uniform(-15, 15)
                got = float(C.work_out(f"{name}({x!r})", "rad"))
                self.assertTrue(math.isclose(got, f(x), rel_tol=1e-12, abs_tol=1e-13), (name, x, got, f(x)))
        for name, f in {"asin": math.asin, "acos": math.acos, "atanh": math.atanh}.items():
            for _ in range(60):
                x = r.uniform(-.999, .999)
                self.assertTrue(math.isclose(float(C.work_out(f"{name}({x!r})", "rad")), f(x), rel_tol=1e-11, abs_tol=1e-13), (name, x))
        for _ in range(100):
            x = r.uniform(1e-6, 1e6)
            self.assertTrue(math.isclose(float(C.work_out(f"ln({x!r})")), math.log(x), rel_tol=1e-12, abs_tol=1e-13))
            y = r.uniform(-3, 3)
            self.assertTrue(math.isclose(float(C.work_out(f"({x!r})^({y!r})")), x ** y, rel_tol=1e-11))
        for q in range(-720, 721, 15):
            self.assertTrue(math.isclose(float(C.work_out(f"sin({q})")), math.sin(math.radians(q)), abs_tol=1e-12), q)
            self.assertTrue(math.isclose(float(C.work_out(f"cos({q})")), math.cos(math.radians(q)), abs_tol=1e-12), q)

    def test_mistakes(self):
        for t in ("1/0", "1/(2-2)", "sqrt(-1)", "ln(0)", "log(-1)", "asin(2)", "tan(90)", "2+", "*3", "(1+2))", "2..3", "foo(3)", "3 $ 4", "", "   ", "0^0", "0^-1", "(-2)^0.5", "fact(1.5)", "fact(-1)", "99999!", "sin()", "sin(1,2)",
                  "1=2=3", "gcd(1.5,2)", "()", "9^9^9^9^9", "e^(10^12)", "-" * 400 + "1", "(" * 400 + "1", "acosh(0)", "nCr(2,5)", "1" + "+1" * 6000):
            with self.subTest(t[:30]):
                with self.assertRaises(C.CalcError):
                    C.show(C.work_out(t))

    def test_big(self):
        self.assertEqual(S("10^100"), "1×10¹⁰⁰")
        self.assertEqual(S("2^10000"), "1.995063116880758×10³⁰¹⁰")
        self.assertEqual(S("100!"), "9.332621544394415×10¹⁵⁷")
        self.assertEqual(S("1/10^20"), "1×10⁻²⁰")
        self.assertTrue(S("9^9^9").startswith("4.281247731757470×10") or S("9^9^9").startswith("4.28124773175747×10"))

    def test_show(self):
        v = C.work_out("1234567.891")
        self.assertEqual(C.show(v), "1,234,567.891")
        self.assertEqual(C.show(v, group=".", point=","), "1.234.567,891")
        self.assertEqual(C.show(v, group=""), "1234567.891")
        self.assertEqual(C.show(v, style="sci"), "1.234567891×10⁶")
        self.assertEqual(C.show(C.work_out("12345678"), style="eng"), "12.345678×10⁶")
        self.assertEqual(C.plain(C.work_out("-1.5*10^40")), "-1.5e40")
        for t in ("-1.5*10^30", "1234.5", "1/8", "2^70", "1/10^20"):
            self.assertEqual(C.work_out(C.plain(C.work_out(t))), C.work_out(t))
        self.assertEqual(C.fraction(Fr(7, 4)), "1 3/4")
        self.assertEqual(C.fraction(Fr(-1, 3)), "−1/3")
        self.assertEqual(C.fraction(Fr(3)), "")


class Programmer(unittest.TestCase):
    def test_sums(self):
        for base, bits, signed, t, w in ((16, 64, True, "FF + 1", 256), (16, 8, True, "7F + 1", -128), (16, 8, False, "FF + 1", 0), (2, 8, False, "1010 AND 1100", 8), (2, 8, False, "1010 OR 1100", 14), (2, 8, False, "1010 XOR 1100", 6),
                                         (10, 8, True, "NOT 0", -1), (10, 8, False, "NOT 0", 255), (10, 32, True, "1 << 31", -2147483648), (10, 32, False, "1 << 31", 2147483648), (10, 8, True, "-128 >> 1", -64), (16, 8, False, "80 >> 1", 0x40),
                                         (16, 8, False, "81 ROL 1", 3), (16, 8, False, "81 ROR 1", 0xC0), (10, 64, True, "7 / 2", 3), (10, 64, True, "-7 / 2", -3), (10, 64, True, "-7 mod 2", -1), (8, 64, True, "17 + 1", 16),
                                         (10, 64, True, "0xFF + 0b11 + 0o7", 265), (10, 16, True, "2 + 3 * 4", 14), (10, 16, True, "(2 + 3) * 4", 20), (16, 16, False, "F0 & 3C | 1", 0x31), (10, 8, False, "5 NAND 3", 254), (10, 8, False, "5 NOR 3", 248),
                                         (10, 8, True, "1 << 9", 0), (16, 64, False, "ADD + 1", 0xADE), (16, 64, False, "A AND B", 0xA)):
            with self.subTest((base, bits, t)):
                self.assertEqual(C.Programmer(base, bits, signed).work_out(t), w)

    def test_show(self):
        p = C.Programmer(10, 8, True)
        self.assertEqual([p.show(-1, b) for b in (16, 10, 8, 2)], ["FF", "−1", "377", "1111 1111"])
        self.assertEqual(C.Programmer().show(0xDEADBEEF, 16), "DEAD BEEF")

    def test_mistakes(self):
        for b, t in ((2, "102"), (8, "9"), (10, "FF"), (10, "1/0"), (10, "1 +"), (10, "(1+2"), (10, ")"), (10, "1 << -1"), (10, "sin(3)")):
            if t == "(1+2":
                self.assertEqual(C.Programmer(b).work_out(t), 3)
                continue
            with self.assertRaises(C.CalcError, msg=t):
                C.Programmer(b).work_out(t)


class Units(unittest.TestCase):
    def test_known(self):
        for v, k, a, b, w in ((1, "Length", "mile", "kilometre", "1.609344"), (1, "Length", "foot", "inch", "12"), (100, "Temperature", "Celsius", "Fahrenheit", "212"), (-40, "Temperature", "Fahrenheit", "Celsius", "-40"), (0, "Temperature", "kelvin", "Celsius", "-273.15"),
                              (1, "Weight", "stone", "pound", "14"), (1, "Weight", "pound", "ounce", "16"), (1, "Volume", "UK gallon", "UK pint", "8"), (1, "Volume", "US gallon", "US fluid ounce", "128"), (1, "Volume", "UK pint", "UK fluid ounce", "20"),
                              (1, "Area", "acre", "square yard", "4840"), (1, "Area", "square mile", "acre", "640"), (36, "Speed", "kilometres per hour", "metres per second", "10"), (1, "Data", "gibibyte", "mebibyte", "1024"), (1, "Time", "week", "hour", "168"),
                              (1, "Energy", "kilowatt hour", "kilojoule", "3600"), (1, "Power", "kilowatt", "watt", "1000"), (1, "Pressure", "bar", "kilopascal", "100"), (1, "Angle", "full turn", "degree", "360")):
            self.assertEqual(C.convert(Fr(v), k, a, b), Fr(w), (a, b))
        self.assertAlmostEqual(float(C.convert(Fr(40), "Fuel", "miles per UK gallon", "litres per 100 km")), 7.0620, 3)
        self.assertAlmostEqual(float(C.convert(Fr(1), "Angle", "radian", "degree")), 57.29577951308232, 12)

    def test_there_and_back(self):
        for k, us in C.UNIT.items():
            for a in us:
                for b in us:
                    self.assertEqual(C.convert(C.convert(Fr(37, 10), k, a, b), k, b, a), Fr(37, 10), (a, b))
        with self.assertRaises(C.CalcError):
            C.convert(Fr(-300), "Temperature", "Celsius", "kelvin")


class Words(unittest.TestCase):
    def test_ask(self):
        for t, w in {"what is 12 times 7?": "84", "calculate 15% of 80": "12", "What's 5 miles in km?": "8.04672", "convert 100 c to f": "212", "square root of 144": "12", "10 divided by 4": "2.5", "2 to the power of 10": "1,024", "7 squared plus 1": "50",
                     "3 x 4": "12", "how much is 200 plus 10 percent": "220", "2 pints in ml": "1,136.5225", "6 ft in cm": "182.88", "5 million divided by 2": "2,500,000", "calculate 0.1 + 0.2": "0.3", "70 mph in km/h": "112.65408"}.items():
            with self.subTest(t):
                self.assertEqual(C.ask(t)[1], w)


class Graphs(unittest.TestCase):
    def test_plot(self):
        for t, x, w in (("x^2", 3, 9), ("y = 2x+1", 2, 5), ("sin(x)", math.pi / 2, 1), ("f(x)=x^3-x", 2, 6), ("1/x", 0, None), ("sqrt(x)", -1, None), ("e^x", 1, math.e), ("x^(1/3)", -8, -2), ("xsin(x)" if False else "x*sin(x)", 0, 0), ("abs(x)", -2, 2)):
            y = C.plot(t)(x)
            self.assertTrue(y is None if w is None else math.isclose(y, w, abs_tol=1e-9), (t, x, y))
        with self.assertRaises(C.CalcError):
            C.plot("2+")


if __name__ == "__main__":
    unittest.main()
