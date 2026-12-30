# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A slide or drawing sent out as PDF fills its page: the page has the slide's own shape."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtPdf import QPdfDocument  # noqa: E402
from PySide6.QtPrintSupport import QPrinter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from future_office import deck as D  # noqa: E402
from future_office.slides import render_to_printer  # noqa: E402


@pytest.mark.parametrize("size", [(1280, 720), (960, 720), (794, 1123), (1123, 794)])
def test_page_has_the_shape_of_the_slide(tmp_path, size):
    app = QApplication.instance() or QApplication([])   # noqa: F841
    d = D.Deck.blank()
    d.size = size
    d.slides[0]["bg"] = "#2f7de1"
    d.slides[0]["elements"] = []
    pr = QPrinter(QPrinter.HighResolution)
    pr.setOutputFormat(QPrinter.PdfFormat)
    pr.setOutputFileName(str(tmp_path / "a.pdf"))
    render_to_printer(d, pr)
    pdf = QPdfDocument()
    assert pdf.load(str(tmp_path / "a.pdf")) == QPdfDocument.Error.None_
    s = pdf.pagePointSize(0)
    assert abs(s.width() / s.height() - size[0] / size[1]) < 0.02
