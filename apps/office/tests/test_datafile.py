# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Data's files. Run: python -m unittest tests.test_datafile"""
import datetime as dt
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from future_office.datafile import DataError, DataFile, guess, shown


class T(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.p = Path(self.dir.name) / "t.mydata"
        self.d = DataFile(self.p)
        self.d.add_table("Customers", ["Name", ("Joined", "date"), ("VIP", "yesno")])
        self.d.add_table("Orders", ["Item", ("Customer", "link", "Customers"), ("Price", "money"), ("Count", "number"), ("State", "choice", ["New", "Sent"]), ("Due", "date"), ("Notes", "note")])
        self.a = self.d.add("Customers", {"Name": "Ann O'Neil", "Joined": "29/02/2024", "VIP": "yes"})
        self.b = self.d.add("Customers", {"Name": "Bob 100%"})
        today = dt.date.today()
        self.ids = self.d.add_many("Orders", [{"Item": "Lamp", "Customer": self.a, "Price": "£12.50", "Count": 2, "State": "New", "Due": today}, {"Item": "chair", "Customer": self.b, "Price": 1234.5, "Count": 1, "State": "Sent", "Due": today - dt.timedelta(days=40)},
                                              {"Item": "Desk", "Price": "-3", "Count": "10", "Due": today + dt.timedelta(days=5), "Notes": "two\nlines"}, {"Item": "a_b"}])

    def tearDown(self):
        self.d.close()
        self.dir.cleanup()

    def items(self, *f, **k): return [r[1] for r in self.d.rows("Orders", f, **k)]

    def test_kept(self):
        self.d.close()
        self.d = DataFile(self.p)
        self.assertEqual(self.d.tables, ["Customers", "Orders"])
        self.assertEqual(self.d.rows("Customers")[0], (1, "Ann O'Neil", "2024-02-29", 1))
        self.assertEqual(self.d.field("Orders", "State")["choices"], ["New", "Sent"])
        self.assertEqual([shown(f["kind"], v) for f, v in zip(self.d.fields("Orders"), self.d.rows("Orders")[1][1:])][2:4], ["£1,234.50", "1"])

    def test_find(self):
        i = self.items
        self.assertEqual(i(["Price", "over", "10"]), ["Lamp", "chair"])
        self.assertEqual(i(["Price", "between", 100, -5]), ["Lamp", "Desk"])
        self.assertEqual(i(["Item", "is", "CHAIR"]), ["chair"])
        self.assertEqual(i(["Item", "has", "_"]), ["a_b"])
        self.assertEqual(i(["Item", "starts", "d"]), ["Desk"])
        self.assertEqual(i(["Item", "isnt", "Lamp"], ["Price", "filled"]), ["chair", "Desk"])
        self.assertEqual(i(["State", "is", "New"], ["Count", "is", 10], match="any"), ["Lamp", "Desk"])
        self.assertEqual(i(["Customer", "has", "100%"]), ["chair"])
        self.assertEqual(i(["Customer", "is", "ann o'neil"]), ["Lamp"])
        self.assertEqual(i(["Due", "past", 7]), ["Lamp"])
        self.assertEqual(i(["Due", "coming", 7]), ["Lamp", "Desk"])
        self.assertEqual(i(["Due", "empty"]), ["a_b"])
        self.assertEqual(i(search="o'neil"), ["Lamp"])
        self.assertEqual(i(search="two"), ["Desk"])
        self.assertEqual([r[1] for r in self.d.rows("Customers", [["VIP", "no"]])], ["Bob 100%"])
        self.assertEqual(i(sort=[["Item", False]]), ["a_b", "chair", "Desk", "Lamp"])
        self.assertEqual(i(sort=[["Price", True]]), ["chair", "Lamp", "Desk", "a_b"])
        self.assertEqual(i(sort=[["Customer", False]])[:2], ["Lamp", "chair"])
        self.assertEqual(i(["Item", "is", '"; DROP TABLE Orders; --']), [])
        self.assertEqual(len(i()), 4)

    def test_undo(self):
        self.d.set("Orders", 1, "Item", "Torch")
        self.d.delete("Orders", [2, 3])
        self.assertEqual(self.items(), ["Torch", "a_b"])
        self.d.undo()
        self.assertEqual(self.items(), ["Torch", "chair", "Desk", "a_b"])
        self.assertEqual(self.d.row("Orders", 3)["Notes"], "two\nlines")
        self.d.undo()
        self.assertEqual(self.items()[0], "Lamp")
        self.d.redo(); self.d.redo()
        self.assertEqual(self.items(), ["Torch", "a_b"])
        self.assertIsNone(self.d.redo())

    def test_all_or_nothing(self):
        with self.assertRaises(DataError):
            self.d.change("Orders", [(1, {"Item": "x"}), (2, {"Price": "lots"})])
        self.assertEqual(self.items()[0], "Lamp")
        for bad in ({"Price": "abc"}, {"Due": "31/02/2024"}, {"Nope": 1}):
            with self.assertRaises(DataError):
                self.d.add("Orders", bad)
        self.assertEqual(len(self.items()), 4)

    def test_shape(self):
        d = self.d
        d.save_search("Dear", "Orders", [["Price", "over", 10]], [["Item", True]])
        d.save_form("Order form", "Orders", ["Item", "Price"])
        d.change_field("Orders", "Price", "Cost £")
        self.assertEqual([r[1] for r in d.run_search("Dear")], ["Lamp", "chair"])
        d.rename_table("Orders", "Sales")
        d.rename_table("Customers", "People")
        self.assertEqual(d.field("Sales", "Customer")["to"], "People")
        self.assertEqual(len(d.run_search("Dear")), 2)
        self.assertEqual(d.change_field("Sales", "Item", kind="number"), 4)
        d.add_field("Sales", 'Odd "name"; x', "text")
        d.add("Sales", {'Odd "name"; x': "fine"})
        d.drop_field("Sales", "Cost £")
        self.assertEqual(d.meta["searches"][0]["filters"], [])
        self.assertEqual(d.meta["forms"][0]["fields"], ["Item"])
        d.rename_table("Sales", "SALES")
        d.drop_table("SALES")
        self.assertEqual((d.tables, d.meta["searches"], d.meta["forms"]), (["People"], [], []))
        for f in (lambda: d.add_table("people", ["a"]), lambda: d.add_table("_future", ["a"]), lambda: d.add_table("x", ["a", "A"]), lambda: d.add_table("x", ["id"]), lambda: d.add_table(" ", ["a"]), lambda: d.add_field("People", "NAME")):
            self.assertRaises(DataError, f)

    def test_csv(self):
        out = Path(self.dir.name) / "o.csv"
        self.d.add("Customers", {"Name": "=HYPERLINK(1)"})
        self.d.export_csv(out, "Customers")
        self.assertIn("'=HYPERLINK(1)", out.read_text(encoding="utf-8-sig"))
        self.d.export_csv(out, "Orders")
        t, n = self.d.import_csv(out)
        self.assertEqual((t, n), ("o", 4))
        self.assertEqual([f["kind"] for f in self.d.fields("o")], ["text", "text", "number", "number", "text", "date", "note"])
        self.assertEqual(self.d.rows("o")[2][7], "two\nlines")
        out.write_text("Name;Tel;Paid;Fee;When\nZoë;07700 900123;yes;£5;1 Jan 2024\nJo;0123;no;£2.50;2 Feb 2024\n", encoding="cp1252")
        t, _ = self.d.import_csv(out, "People")
        self.assertEqual([f["kind"] for f in self.d.fields(t)], ["text", "text", "yesno", "money", "date"])
        self.assertEqual(self.d.rows(t)[0][1:], ("Zoë", "07700 900123", 1, 5, "2024-01-01"))

    def test_other_files(self):
        p = Path(self.dir.name) / "other.db"
        c = sqlite3.connect(p)
        c.execute("CREATE TABLE things(id INTEGER PRIMARY KEY, label VARCHAR(20), cost REAL, made DATE)")
        c.execute("INSERT INTO things VALUES(5,'x',1.5,'2024-01-02')")
        c.commit(); c.close()
        d = DataFile(p)
        self.assertEqual(([f["kind"] for f in d.fields("things")], d.rows("things")), (["text", "number", "date"], [(5, "x", 1.5, "2024-01-02")]))
        self.assertEqual(d.add("things", {"label": "y"}), 6)
        d.close()
        p.write_bytes(b"hello there, this is no database")
        self.assertRaises(DataError, DataFile, p)

    def test_big(self):
        import time
        self.d.add_table("Big", ["A", ("N", "number")])
        a = time.perf_counter()
        self.d.add_many("Big", [{"A": f"row {i}", "N": i} for i in range(20000)])
        b = time.perf_counter()
        self.assertEqual(len(self.d.rows("Big", [["N", "over", 9999]], [["A", True]], search="9")), sum("9" in str(i) for i in range(10000, 20000)))
        self.assertLess(time.perf_counter() - b, 2)
        self.assertLess(b - a, 6)
        self.assertEqual(self.d.totals("Big", self.d.rows("Big"))["N"], sum(range(20000)))

    def test_copy(self):
        c = Path(self.dir.name) / "copy.mydata"
        self.d.copy_to(c)
        e = DataFile(c)
        self.assertEqual(e.rows("Orders"), self.d.rows("Orders"))
        e.close()

    def test_guess(self):
        self.assertEqual([guess(x) for x in (["007", "12"], ["1", "2.5"], ["yes", ""], ["1/2/2024"], [], ["a"])], ["text", "number", "yesno", "date", "text", "text"])


class Odb(unittest.TestCase):
    """A small HSQLDB file made by hand, byte by byte, in the engine's own layout."""

    def test_read(self):
        import struct
        import zipfile
        from future_office.formats.odb import read
        s = lambda t: struct.pack(">i", len(t.encode())) + t.encode()
        day = int(dt.datetime(2024, 2, 29).timestamp() * 1000)

        def row(left, right, i, name, price, when, on):
            b = struct.pack(">iiii", 0, left, right, 0) + b"\1" + struct.pack(">i", i) + (b"\1" + s(name) if name is not None else b"\0") + b"\1" + struct.pack(">i", 2) + price.to_bytes(2, "big", signed=True) + struct.pack(">i", 2) + b"\1" + struct.pack(">q", when) + b"\1" + bytes([on])
            b = struct.pack(">i", len(b) + 4) + b
            return b + bytes(-len(b) % 8)
        head = bytes(32)
        size = len(row(0, 0, 1, "Ann", 1250, day, 1))
        data = head + row(0, 0, 1, "Ann", 1250, day, 1) + row(4, 0, 2, None, -5, day, 0)
        root = (32 + size) // 8
        data = data.replace(struct.pack(">iiii", 0, 4, 0, 0), struct.pack(">iiii", 0, 32 // 8, 0, 0))
        script = ('CREATE CACHED TABLE "People"("ID" INTEGER GENERATED BY DEFAULT AS IDENTITY(START WITH 0) NOT NULL PRIMARY KEY,"Name" VARCHAR(50),"Price" DECIMAL(10,2),"Born" DATE,"On" BOOLEAN)\n'
                  'CREATE MEMORY TABLE "Small"("A" VARCHAR(5),"B" INTEGER)\n' + f"SET TABLE \"People\" INDEX'{root} 3'\nINSERT INTO \"Small\" VALUES('it''s, \\u00e9',7)\n")
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "x.odb")
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("database/script", script); z.writestr("database/data", data); z.writestr("database/properties", "hsqldb.cache_file_scale=8\n"); z.writestr("content.xml", "<x/>")
            got, lost = read(p)
        self.assertEqual(got[0][:3], ("People", ["ID", "Name", "Price", "Born", "On"], ["number", "text", "number", "date", "yesno"]))
        self.assertEqual(sorted(got[0][3]), [[1, "Ann", 12.5, "2024-02-29", True], [2, None, -.05, "2024-02-29", False]])
        self.assertEqual((got[1][3], lost), ([["it's, é", 7]], []))


if __name__ == "__main__":
    unittest.main()
