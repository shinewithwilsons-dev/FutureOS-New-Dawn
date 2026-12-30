# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Words on screen in the person's language: see /opt/future-lang/future_lang.py, which all Future apps share."""
try:
    from future_lang import install, tr
except ImportError:                 # a checkout without the rest of FutureOS New Dawn
    def tr(text, /, **values):
        return list(text) if isinstance(text, (list, tuple)) else text.format(**values) if values else text

    def install(app, name="future-os"):
        return "en"
try:
    from future_bar import badge        # a number on the app's button on the bar
except ImportError:
    def badge(app, **what):
        return False
