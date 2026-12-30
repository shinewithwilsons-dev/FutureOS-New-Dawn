# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Every template opens without an error, and every formula in the Sheets ones works. Run: python -m unittest tests.test_templates"""
import tempfile
import unittest
from pathlib import Path

from future_office import templates as T
from future_office.datafile import DataFile
from future_office.workbook import Workbook


class Made(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.dir = Path(self.t.name)

    def tearDown(self):
        self.t.cleanup()

    def make(self, kind):
        ids = set()
        for t in T.builtin(kind):
            self.assertNotIn(t.id, ids)
            ids.add(t.id)
            p = self.dir / (t.id + T.EXT[kind])
            t.make(p)
            yield t, p

    def book(self, id):
        p = self.dir / "b.mysheet"
        next(t for t in T.builtin("sheets") if t.id == id).make(p)
        wb = Workbook.load(p)
        from future_office.formula import parse_addr
        return wb, lambda a: wb.value(0, *parse_addr(a)), lambda a, v: wb.set_raw(0, *parse_addr(a), str(v))

    def test_sheets(self):
        n = 0
        for t, p in self.make("sheets"):
            wb = Workbook.load(p)
            for si, s in enumerate(wb.sheets):
                for (r, c), cell in s.cells.items():
                    if cell.raw.startswith("="):
                        v = wb.value(si, r, c)
                        n += 1
                        self.assertFalse(str(v).startswith("#"), f"{t.id} row {r + 1} column {c + 1}: {cell.raw} -> {v}")
        self.assertGreater(n, 2500)

    def test_sums(self):
        wb, v, put = self.book("loan")
        self.assertAlmostEqual(v("B8"), 833.75, 2)              # £150,000 over 25 years at 4.5%
        self.assertAlmostEqual(v("E37"), 0, 1)
        self.assertAlmostEqual(sum(v(f"C{r}") for r in range(13, 38)), v("B10"), 2)
        put("B5", 0); put("B6", 10)
        self.assertAlmostEqual(v("B8"), 1250)
        self.assertEqual((v("E22"), v("A23")), (0, ""))
        wb, v, put = self.book("savings")
        self.assertAlmostEqual(v("B24"), 2400, 2)
        put("B8", 0)
        self.assertAlmostEqual(v("B10"), 175)
        wb, v, put = self.book("invoice")
        self.assertAlmostEqual(v("D27"), (291 + 256 + 25) * 1.2)
        wb, v, put = self.book("timesheet")
        self.assertEqual([v(f"F{r}") for r in range(8, 15)], [8, 8, 8.5, 8, 6.5, 0, 0])
        self.assertAlmostEqual(v("F19"), 37.5 * 12.5 + 1.5 * 12.5 * 1.5, 2)
        put("C13", "22:00"); put("D13", "6:30")
        self.assertEqual(v("F13"), 8.5)
        wb, v, put = self.book("deals")
        self.assertEqual((v("B12"), v("C12")), (504, 606))
        self.assertIn("Second company costs less, by £2.75", v("A15"))
        wb, v, put = self.book("year")
        put("I1", 2024)
        feb = [v(f"{c}{r}") for r in range(6, 12) for c in "IJKLMNO"]
        self.assertEqual((feb[3], [x for x in feb if x != ""]), (1, list(range(1, 30))))
        wb, v, put = self.book("grades")
        self.assertAlmostEqual(v("G6"), round(.15 * 72 + .15 * 68 + .2 * 80 + .1 * 90 + .4 * 74, 1))
        self.assertAlmostEqual(v("G11"), round((.15 * 67 + .2 * 75 + .1 * 80 + .4 * 71) / .85, 1))
        self.assertEqual([v(f"H{r}") for r in range(6, 11)], ["B", "A", "D", "A", "E"])
        wb, v, put = self.book("home-budget")
        self.assertEqual((v("B9"), v("C9")), (2350, 2430))
        r = next(r for r in range(1, 80) if v(f"A{r}") == "Left over")
        self.assertEqual((v(f"B{r}"), v(f"C{r}")), (2350 - 2143, 2430 - 2167))
        wb, v, put = self.book("expenses")
        self.assertAlmostEqual(v("G12"), 257.44)
        self.assertAlmostEqual(v("G5"), 60.7)
        self.assertEqual(v("H12"), "✓")
        wb, v, put = self.book("sales")
        self.assertEqual((v("J13"), v("I23")), (210 + 220 + 820 + 55.5 + 90 + 192, "Pine table"))
        self.assertEqual(sum(v(f"I{r}") for r in range(16, 22)), 6)
        wb, v, put = self.book("inventory")
        self.assertEqual((v("G3"), [v(f"H{r}") for r in range(6, 11)]), (2, ["Enough", "Order more", "Enough", "Order more", "Enough"]))
        wb, v, put = self.book("guests")
        self.assertEqual((v("B3"), v("D3"), v("F3")), (5, 2, 1))
        self.assertAlmostEqual(v("I15"), 180 + 120 + 60 + 25 + 72.5)
        wb, v, put = self.book("attendance")
        self.assertEqual((v("AG6"), v("AH6"), v("AI6"), v("AJ6")), (8, 1, 1, .9))
        wb, v, put = self.book("fitness")
        self.assertAlmostEqual(v("I8"), -1.6)
        self.assertAlmostEqual(v("I10"), 80.8 / 1.75 ** 2)
        wb, v, put = self.book("gantt")
        self.assertEqual(v("G6"), "█")
        self.assertEqual("".join(v(f"{c}6") for c in "GHIJ"), "███")
        wb, v, put = self.book("business-budget")
        r = next(r for r in range(1, 80) if v(f"A{r}") == "Profit before tax")
        sales, costs = sum(4200 + 90 * m + 1800 + 60 * m + 100 for m in range(12)), sum(1760 + 35 * m + 3155 for m in range(12))
        self.assertEqual((v(f"N{r}"), v(f"M{r + 1}")), (sales - costs, sales - costs))

    def test_data(self):
        for t, p in self.make("data"):
            d = DataFile(p)
            self.assertTrue(d.tables)
            self.assertTrue(d.meta["searches"] and d.meta["forms"], t.id)
            for s in d.meta["searches"]:
                self.assertTrue(d.run_search(s["name"]) or s["table"], f"{t.id}: {s['name']}")
            for table in d.tables:
                self.assertTrue(d.rows(table))
                for f in d.fields(table):
                    if f["kind"] == "link":
                        i = [x["name"] for x in d.fields(table)].index(f["name"]) + 1
                        names = d.link_names(f["to"])
                        self.assertTrue(all(r[i] is None or r[i] in names for r in d.rows(table)), t.id)
            d.close()

    def contrast(self, a, b):
        def lum(c):
            v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in v]
            return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
        x, y = sorted((lum(a), lum(b)))
        return (y + .05) / (x + .05)

    def test_slides(self):
        from future_office import deck as D
        for name, t in D.THEMES.items():
            if t["deco"] == "glass":
                for bg in (t["bg"], t["bg2"]):
                    self.assertGreaterEqual(min(self.contrast(t["title"], bg), self.contrast(t["body"], bg)), 7, name)
                    self.assertGreaterEqual(self.contrast(t["accent"], bg), 3.5, name)
        self.pages("slides", D.Deck)

    def test_draw(self):
        from future_office.draw_file import Drawing
        self.pages("draw", Drawing)

    def pages(self, kind, cls):
        for t, p in self.make(kind):
            d = cls.load(p)
            w, h = d.size
            for s in d.slides:
                self.assertTrue(s["elements"], t.id)
                for e in s["elements"]:
                    if t.id != "poster":
                        x2, y2 = e["x"] + e["w"], e["y"] + e["h"]
                        self.assertTrue(min(e["x"], x2) >= 0 and min(e["y"], y2) >= 0 and max(e["x"], x2) <= w and max(e["y"], y2) <= h, f"{t.id}: {e['type']} {e['x']},{e['y']} {e['w']}x{e['h']} is off the page")

    def test_notes(self):
        from future_office.notebook import Notebook
        for t, p in self.make("notes"):
            nb = Notebook.load(p)
            self.assertTrue(all(s.pages and all(x.title for x in s.pages) for s in nb.sections), t.id)
            self.assertGreaterEqual(len(nb.sections), 3)

    def test_mail(self):
        for t, p in self.make("mail"):
            subject, _, body = p.read_text(encoding="utf-8").partition("\n")
            self.assertEqual(bool(subject), t.group == "Messages")
            self.assertGreater(len(body), 15)
            self.assertEqual(body.count("["), body.count("]"))

    def test_calendar(self):
        import datetime as dt
        from future_office.events import Calendar
        from future_office.templates import calendar as C
        a, b = dt.datetime.now(), dt.datetime.now() + dt.timedelta(days=370)
        for t, p in self.make("calendar"):
            c = Calendar.from_ics(p.read_text(encoding="utf-8"))
            self.assertTrue(c.events, t.id)
            self.assertTrue(any(e.occurrences(a, b) for e in c.events), t.id)
            self.assertTrue(all(e.end > e.start for e in c.events), t.id)
        days = lambda f, y: [d.strftime("%d%m") for d, _ in f(y)]
        # dates published by the government
        self.assertEqual(days(C.scotland, 2024), ["0101", "0201", "2903", "0605", "2705", "0508", "0212", "2512", "2612"])
        self.assertEqual(days(C.scotland, 2022), ["0301", "0401", "1504", "0205", "3005", "0108", "3011", "2612", "2712"])
        self.assertEqual(days(C.uk_bank_holidays, 2025), ["0101", "1804", "2104", "0505", "2605", "2508", "2512", "2612"])
        self.assertEqual(days(C.ireland_north, 2024), ["0101", "1803", "2903", "0104", "0605", "2705", "1207", "2608", "2512", "2612"])
        p = self.dir / "terms.ics"
        c = Calendar.from_ics(p.read_text(encoding="utf-8"))
        ev = sorted(c.events, key=lambda e: e.start)
        for x, y in zip(ev, ev[1:]):
            self.assertTrue(dt.timedelta(0) <= y.start - x.end <= dt.timedelta(days=3), f"{x.title} -> {y.title}: {x.end} {y.start}")
        four = Calendar.from_ics((self.dir / "four-on-four-off.ics").read_text(encoding="utf-8"))
        first = min(e.start for e in four.events)
        on = sorted({(o.start.date() - first.date()).days for e in four.events for o in e.occurrences(first, first + dt.timedelta(days=16))})
        self.assertEqual(on, [0, 1, 2, 3, 8, 9, 10, 11])


if __name__ == "__main__":
    unittest.main()
