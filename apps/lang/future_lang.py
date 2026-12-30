# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Words on screen in the person's language, for every Future app.

    from future_lang import tr
    QPushButton(tr("Save"));  tr("{n} files copied", n=12)

English is in the code. Translations are Qt files, /usr/share/future-os/translations/future-os_es.qm and so on, made from
the .ts files in the kit's translations folder. Without a translation the English words are shown, so nothing is ever empty.
Nothing has to be started: the first tr() after the app begins loads the person's language, Qt's own words ("Cancel",
"Yes") and, for Arabic, Hebrew, Persian and Urdu, turns the window round to run from right to left."""
from __future__ import annotations

import configparser
import json
import locale
import os
import subprocess
import sys
from pathlib import Path

FOLDER = Path(os.environ.get("FUTURE_TRANSLATIONS", "/usr/share/future-os/translations"))
_app = None                         # the app that the translations were loaded for
_used = "en"


def _qt():
    """Qt, when the program already uses it. Background services never load it for a few words."""
    return sys.modules.get("PySide6.QtCore")


def tr(text, /, **values):
    """The words in the person's language; a list gives a list. {name} in the text is filled in from values."""
    if isinstance(text, (list, tuple)):
        return [tr(x) for x in text]
    if not isinstance(text, str) or not text:
        return text
    s, q = text, _qt()
    if q is not None and hasattr(q, "QCoreApplication"):
        if _app is None and q.QCoreApplication.instance() is not None:
            install(q.QCoreApplication.instance())
        s = q.QCoreApplication.translate("FutureOS", text)
    if not values:
        return s
    try:
        return s.format(**values)
    except (KeyError, ValueError, IndexError):      # a slip in a translation must never stop an app
        return text.format(**values)


def language() -> str:
    """The person's language as "es" or "pt_BR"."""
    if _qt() is None:
        return "en"
    from PySide6.QtCore import QLocale
    want = QLocale.system().uiLanguages()
    return want[0].replace("-", "_") if want else "en"


def install(app, name: str = "future-os") -> str:
    """Loads the translations for the person's language. Returns the language used, "en" when there are none."""
    global _app, _used
    from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
    _app, _used, kept = app, "en", []
    try:
        locale.setlocale(locale.LC_TIME, "")            # the names of days and months
    except locale.Error:
        pass
    lang = language()
    if not lang.startswith("en") and lang != "C":
        for base, folder in (("qtbase", QLibraryInfo.path(QLibraryInfo.TranslationsPath)), (name, str(FOLDER))):
            t = QTranslator(app)
            if t.load(QLocale.system(), base, "_", folder):
                app.installTranslator(t)
                kept.append(t)
                if base == name:
                    _used = t.language() or lang
        if _used != "en" and QLocale(lang).textDirection() == Qt.RightToLeft and hasattr(app, "setLayoutDirection"):
            app.setLayoutDirection(Qt.RightToLeft)
    app._future_translators = kept              # Qt doesn't keep them alive by itself
    return _used


# ---- choosing the language (Control Centre and Welcome) --------------------------------------------------------------
LIST = Path(os.environ.get("FUTURE_LANGUAGES", "/usr/share/future-os/languages.json"))
HELPER = "/usr/libexec/future-control-helper"
TYPING = {"zh_CN", "zh_TW", "ja_JP", "ko_KR"}                  # written with an input program, not straight from the keys


def languages() -> list[dict]:
    try:
        return json.loads(LIST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [{"code": "en_GB", "english": "English (UK)", "own": "English (UK)", "keys": "gb", "variant": "", "latin": True}]


def drafted() -> list[str]:
    """Languages that the Future apps have been translated into, as "es", "ar"..."""
    return sorted(p.stem.partition("_")[2] for p in FOLDER.glob("future-os_*.qm"))


def _config() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def chosen() -> str:
    """The code ("es_ES") of the language the next login will use."""
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.optionxform = str
    try:
        c.read(_config() / "plasma-localerc", encoding="utf-8")
    except (configparser.Error, OSError):
        pass
    lang = c.get("Formats", "LANG", fallback="") or os.environ.get("LC_ALL") or os.environ.get("LANG") or "en_GB"
    code, codes = lang.partition(".")[0], [x["code"] for x in languages()]
    return code if code in codes else next((x for x in codes if x[:2] == code[:2]), "en_GB")


def _keep(file: str, group: str, values: dict) -> None:
    """Sets a few values in one of KDE's settings files and leaves the rest as it is."""
    p = _config() / file
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    if f"[{group}]" not in lines:
        lines += ([""] if lines else []) + [f"[{group}]"]
    a = lines.index(f"[{group}]") + 1
    b = next((i for i in range(a, len(lines)) if lines[i].startswith("[")), len(lines))
    body = [s for s in lines[a:b] if s.partition("=")[0].strip() not in values]
    while body and not body[-1].strip():
        body.pop()
    body += [f"{k}={v}" for k, v in values.items() if v is not None]
    p.parent.mkdir(parents=True, exist_ok=True)
    new = p.with_name(p.name + ".new")
    new.write_text("\n".join(lines[:a] + body + ([""] if lines[b:] else []) + lines[b:]) + "\n", encoding="utf-8")
    new.replace(p)


def catalogue(code: str) -> str:
    """The name that translated programs use: "es", but "pt_BR"."""
    return code if code in ("pt_BR", "zh_CN", "zh_TW", "en_GB", "en_US") else code[:2]


def choose(code: str, keyboard: bool, run=None) -> bool:
    """Makes this the language from the next login on. The system part asks for the password. False when that was refused.

    keyboard changes only this person's desktop. The keyboard of the login screen and of the disk password stays as it
    was, or a password that was made on one keyboard could not be typed on the other."""
    one = next((x for x in languages() if x["code"] == code), None)
    if one is None:
        raise ValueError(code)
    run = run or (lambda cmd: subprocess.run(cmd, capture_output=True, text=True).returncode)
    if run(["pkexec", HELPER, "language", code]) != 0:
        return False
    here = catalogue(code)
    _keep("plasma-localerc", "Formats", {"LANG": f"{code}.UTF-8"})
    _keep("plasma-localerc", "Translations", {"LANGUAGE": here if here.startswith("en") else f"{here}:en_GB"})
    if keyboard:
        latin, variant = one["latin"], one["variant"]
        _keep("kxkbrc", "Layout", {"Use": "true", "LayoutList": one["keys"] if latin else f"us,{one['keys']}", "VariantList": variant if latin else ",",
                                   "DisplayNames": None if latin else ",", "Options": None if latin else "grp:alt_shift_toggle", "ResetOldOptions": "true"})
    return True
