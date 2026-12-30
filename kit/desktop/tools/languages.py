# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The languages FutureOS New Dawn can start and be installed in. One list, used for both boot menus and the language pages.

    python tools/languages.py --write      puts them in the boot menus and in /usr/share/future-os/languages.json"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# locale, name in English, own name, keyboard, time zone
LANGUAGES = [
    ("en_GB", "English (UK)", "English (UK)", "gb", "Europe/London"),
    ("en_US", "English (US)", "English (US)", "us", "America/New_York"),
    ("ar_EG", "Arabic", "العربية", "ara", "Africa/Cairo"),
    ("cs_CZ", "Czech", "Čeština", "cz", "Europe/Prague"),
    ("da_DK", "Danish", "Dansk", "dk", "Europe/Copenhagen"),
    ("de_DE", "German", "Deutsch", "de", "Europe/Berlin"),
    ("el_GR", "Greek", "Ελληνικά", "gr", "Europe/Athens"),
    ("es_ES", "Spanish (Spain)", "Español (España)", "es", "Europe/Madrid"),
    ("es_MX", "Spanish (Latin America)", "Español (Latinoamérica)", "latam", "America/Mexico_City"),
    ("fi_FI", "Finnish", "Suomi", "fi", "Europe/Helsinki"),
    ("fr_FR", "French", "Français", "fr", "Europe/Paris"),
    ("he_IL", "Hebrew", "עברית", "il", "Asia/Jerusalem"),
    ("hi_IN", "Hindi", "हिन्दी", "in", "Asia/Kolkata"),
    ("hu_HU", "Hungarian", "Magyar", "hu", "Europe/Budapest"),
    ("it_IT", "Italian", "Italiano", "it", "Europe/Rome"),
    ("ja_JP", "Japanese", "日本語", "jp", "Asia/Tokyo"),
    ("ko_KR", "Korean", "한국어", "kr", "Asia/Seoul"),
    ("nb_NO", "Norwegian", "Norsk bokmål", "no", "Europe/Oslo"),
    ("nl_NL", "Dutch", "Nederlands", "us(intl)", "Europe/Amsterdam"),
    ("pl_PL", "Polish", "Polski", "pl", "Europe/Warsaw"),
    ("pt_BR", "Portuguese (Brazil)", "Português (Brasil)", "br", "America/Sao_Paulo"),
    ("pt_PT", "Portuguese (Portugal)", "Português (Portugal)", "pt", "Europe/Lisbon"),
    ("ro_RO", "Romanian", "Română", "ro", "Europe/Bucharest"),
    ("ru_RU", "Russian", "Русский", "ru", "Europe/Moscow"),
    ("sv_SE", "Swedish", "Svenska", "se", "Europe/Stockholm"),
    ("tr_TR", "Turkish", "Türkçe", "tr", "Europe/Istanbul"),
    ("uk_UA", "Ukrainian", "Українська", "ua", "Europe/Kyiv"),
    ("zh_CN", "Chinese (Simplified)", "简体中文", "cn", "Asia/Shanghai"),
    ("zh_TW", "Chinese (Traditional)", "繁體中文", "tw", "Asia/Taipei"),
]
OTHER_LETTERS = {"ara", "gr", "il", "in", "ru", "ua"}        # these need a Latin keyboard beside them, to type user names and commands


def boot(l) -> str:
    code, _, _, keys, zone = l
    layout, _, variant = keys.partition("(")
    out = f"locales={code}.UTF-8 keyboard-layouts="
    if layout in OTHER_LETTERS:
        out += f"us,{layout} keyboard-options=grp:alt_shift_toggle"
    else:
        out += layout + (f" keyboard-variants={variant.rstrip(')')}" if variant else "")
    return f"{out} timezone={zone}"


def between(text: str, new: str) -> str:
    out, n = re.subn(r"(?s)(# --- languages[^\n]*\n).*?([ \t]*# --- end of languages)", lambda m: m[1] + new + m[2], text)
    assert n == 1, "the marks for the languages are missing"
    return out


def main() -> None:
    p = ROOT / "config/bootloaders/grub-pc/grub.cfg"
    s = "".join(f'\tmenuentry "{own}{"" if own == en else f" - {en}"}" {{\n\t\tlinux\t@KERNEL_LIVE@ @APPEND_LIVE@ {boot(l)}\n\t\tinitrd\t@INITRD_LIVE@\n\t}}\n'
                for l in LANGUAGES[1:] for en, own in [l[1:3]])
    p.write_text(between(p.read_text(encoding="utf-8"), s), encoding="utf-8", newline="\n")
    p = ROOT / "config/bootloaders/syslinux_common/live.cfg.in"
    s = "".join(f"\tlabel live-@FLAVOUR@-{l[0].lower()}\n\t\tmenu label {l[1]}\n\t\tlinux @LINUX@\n\t\tinitrd @INITRD@\n\t\tappend @APPEND_LIVE@ {boot(l)}\n" for l in LANGUAGES[1:])
    p.write_text(between(p.read_text(encoding="utf-8"), s), encoding="utf-8", newline="\n")
    p = ROOT / "config/includes.chroot/usr/share/future-os/languages.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"code": c, "english": e, "own": o, "keys": k.partition("(")[0], "variant": k.partition("(")[2].rstrip(")"), "latin": k not in OTHER_LETTERS} for c, e, o, k, _ in LANGUAGES]
    p.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n", encoding="utf-8", newline="\n")
    print(len(LANGUAGES), "languages written")


if __name__ == "__main__":
    main() if "--write" in sys.argv else print(__doc__)
