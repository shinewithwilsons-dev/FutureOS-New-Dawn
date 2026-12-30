# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Every template in every language: it opens, has the same tables, fields and sums as the English one, and no formula breaks.
Run: python -m unittest tests.test_languages (the .qm files are looked for in FUTURE_TRANSLATIONS, or where the system keeps them)"""
import tempfile
import unittest
from pathlib import Path

try:
    from PySide6.QtCore import QTranslator
    from PySide6.QtWidgets import QApplication
    import future_lang
    FILES = sorted(future_lang.FOLDER.glob("future-os_*.qm"))
except ImportError:
    FILES = []
from future_office import templates as T
from future_office.datafile import DataFile
from future_office.workbook import Workbook


@unittest.skipUnless(FILES, "no translations here")
class Languages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])          # some templates measure letters
        future_lang._app = cls.app                          # the languages are put in by hand below
        cls.english = {k: cls.look(k) for k in T.MODULES}

    @staticmethod
    def look(kind):
        out = {}
        with tempfile.TemporaryDirectory() as d:
            for t in T.builtin(kind):
                p = Path(d) / (t.id + T.EXT[kind])
                t.make(p)
                if kind == "sheets":
                    wb = Workbook.load(p)
                    out[t.id] = {(si, r, c): (cell.raw.startswith("="), wb.value(si, r, c)) for si, s in enumerate(wb.sheets) for (r, c), cell in s.cells.items()}
                elif kind == "data":
                    f = DataFile(p)
                    out[t.id] = ([(len(f.fields(x)), len({y["name"] for y in f.fields(x)}), len(f.rows(x))) for x in f.tables],
                                 [len(f.run_search(s["name"])) for s in f.meta["searches"]], [len(x["fields"]) if isinstance(x, dict) and "fields" in x else 0 for x in f.meta["forms"]])
                    f.close()
                else:
                    out[t.id] = p.stat().st_size > 0
        return out

    def test_all(self):
        for q in FILES:
            t = QTranslator()
            self.assertTrue(t.load(str(q)))
            self.app.installTranslator(t)
            try:
                self.assertNotEqual(future_lang.tr("Customers"), "Customers")
                for kind, english in self.english.items():
                    names = [x.name for x in T.builtin(kind)]
                    self.assertEqual(len(names), len(set(names)), f"{q.stem} {kind}: two templates have the same name")
                    here = self.look(kind)
                    for id, was in english.items():
                        with self.subTest(language=q.stem, kind=kind, id=id):
                            if kind != "sheets":
                                self.assertEqual(here[id], was)
                                continue
                            self.assertEqual(here[id].keys(), was.keys())
                            wrong = [(k, was[k][1], v) for k, (sum_, v) in here[id].items()
                                     if sum_ and (str(v).startswith("#") or isinstance(was[k][1], (int, float)) and v != was[k][1])]
                            self.assertEqual(wrong[:4], [])
            finally:
                self.app.removeTranslator(t)


if __name__ == "__main__":
    unittest.main()
