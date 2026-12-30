# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication

from future_office.page_html import set_html

app = QApplication.instance() or QApplication([])


class Headings(unittest.TestCase):
    def width(self, html):
        d = QTextDocument()
        set_html(d, html)
        again = QTextDocument()
        set_html(again, d.toHtml())             # as when a document is saved and opened again
        self.assertAlmostEqual(d.idealWidth(), again.idealWidth(), delta=2)
        return d.idealWidth()

    def test_a_heading_keeps_its_own_size(self):
        small, big = (self.width(f'<h1><span style="font-size:{n}pt">Objective</span></h1>') for n in (10, 30))
        self.assertGreater(big, small * 2.5)

    def test_a_heading_as_large_as_the_page(self):
        page = '<body style="font-size:11pt">'
        a, b = self.width(page + '<h1><span style="font-size:11pt">Objective</span></h1></body>'), self.width(page + "<p><b>Objective</b></p></body>")
        self.assertLess(a, b * 1.25)

    def test_a_plain_heading_is_still_large(self):
        for page in ("", '<body style="font-size:11pt">'):
            self.assertGreater(self.width(page + "<h1>Objective</h1>"), self.width(page + "<p><b>Objective</b></p>") * 1.3)
