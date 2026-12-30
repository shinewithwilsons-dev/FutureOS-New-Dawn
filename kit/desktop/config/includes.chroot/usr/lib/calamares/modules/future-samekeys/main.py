#!/usr/bin/env python3
# SPDX-FileCopyrightText: © 2026 Toparma Ltd
# SPDX-License-Identifier: GPL-3.0-or-later
"""Encrypted disks open with the same key presses on every keyboard.

The start menu (GRUB) asks for the disk's passphrase before the system runs, and it only knows the American keyboard.
Someone with a Spanish, French or German keyboard who types the right keys would be told that the passphrase is wrong.
So this step gives the disk a second key: what the same key presses read as on an American keyboard."""
import ctypes
import ctypes.util
import os
import subprocess
import tempfile
import unicodedata

# accents made with a key of their own: the mark -> its key
DEAD = {"\u0300": 0xfe50, "\u0301": 0xfe51, "\u0302": 0xfe52, "\u0303": 0xfe53, "\u0308": 0xfe57, "\u030a": 0xfe58,
        "\u030c": 0xfe5a, "\u0327": 0xfe5b, "\u0328": 0xfe5c, "\u0307": 0xfe56, "\u030b": 0xfe59, "\u0306": 0xfe55}
ALONE = {"`": 0xfe50, "^": 0xfe52, "~": 0xfe53}         # typed as the accent key, then the space bar


class _Names(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]


def keymap(layout, variant=""):
    """{(key, shifted): key symbol} and {(key, shifted): letter} of one keyboard layout"""
    x = ctypes.CDLL(ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0")
    for f in ("xkb_context_new", "xkb_keymap_new_from_names"):
        getattr(x, f).restype = ctypes.c_void_p
    x.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Names), ctypes.c_int]
    x.xkb_keymap_key_get_syms_by_level.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
                                                   ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
    x.xkb_keysym_to_utf32.argtypes, x.xkb_keysym_to_utf32.restype = [ctypes.c_uint32], ctypes.c_uint32
    x.xkb_keymap_unref.argtypes = x.xkb_context_unref.argtypes = [ctypes.c_void_p]
    c = x.xkb_context_new(0)
    k = x.xkb_keymap_new_from_names(c, _Names(b"evdev", b"pc105", layout.encode(), variant.encode(), b""), 0)
    if not k:
        x.xkb_context_unref(c)
        raise ValueError(f"no keyboard layout {layout} {variant}")
    syms, letters = {}, {}
    for key in [*range(10, 22), *range(24, 36), *range(38, 50), 51, *range(52, 62), 65, 94]:       # the typing keys
        for level in (0, 1):
            p = ctypes.POINTER(ctypes.c_uint32)()
            if x.xkb_keymap_key_get_syms_by_level(k, key, 0, level, ctypes.byref(p)) == 1:
                syms[key, level] = p[0]
                u = x.xkb_keysym_to_utf32(p[0])
                if u >= 32:
                    letters[key, level] = chr(u)
    x.xkb_keymap_unref(k)
    x.xkb_context_unref(c)
    return syms, letters


def same_keys(text, layout, variant=""):
    """What the presses that write TEXT on this keyboard give on an American one; None when they can't be known."""
    syms, letters = keymap(layout, variant)
    us = {**keymap("us")[1], (94, 0): "\\", (94, 1): "|"}      # the key beside the left Shift, as start menus read it
    where, dead = {}, {}
    for place, ch in sorted(letters.items(), key=lambda i: (i[0][1], i[0][0] == 94)):      # plain keys before shifted ones
        where.setdefault(ch, place)
    for place, s in sorted(syms.items(), key=lambda i: i[0][1]):
        dead.setdefault(s, place)
    latin = "a" in where
    out = []
    for ch in text:
        parts = unicodedata.normalize("NFD", ch)
        if ch in where:
            presses = [where[ch]]
        elif ALONE.get(ch) in dead:
            presses = [dead[ALONE[ch]], (65, 0)]
        elif len(parts) == 2 and parts[0] in where and DEAD.get(parts[1]) in dead:
            presses = [dead[DEAD[parts[1]]], where[parts[0]]]
        elif not latin and ch in us.values():       # Arabic, Greek, Russian ... : typed with the American layout beside it
            out.append(ch)
            continue
        else:
            return None                             # needs AltGr or something else the start menu can't take
        if any(p not in us for p in presses):
            return None
        out += [us[p] for p in presses]
    return "".join(out)


def add_key(device, old, new):
    fd, name = tempfile.mkstemp(dir="/run")         # memory, not the disk; only root can read it
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(new.encode())
        subprocess.run(["cryptsetup", "luksAddKey", "--batch-mode", "--key-file", "-", device, name], input=old.encode(),
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    finally:
        os.unlink(name)


def pretty_name():
    return "Encryption: same keys on every keyboard"


def run():
    import libcalamares
    gs, log = libcalamares.globalstorage, libcalamares.utils
    layout, variant = gs.value("keyboardLayout") or "us", gs.value("keyboardVariant") or ""
    for p in gs.value("partitions") or []:
        old = p.get("luksPassphrase")
        if not old or not p.get("device"):
            continue
        try:                                        # never stop an installation for this: the first key always works
            new = same_keys(old, layout, variant)
            if new is None:
                log.warning("samekeys: this passphrase has signs that the start menu can't take")
            elif new != old:
                add_key(p["device"], old, new)
                log.debug("samekeys: second key added")
            else:
                log.debug("samekeys: the same on an American keyboard")
        except Exception as e:
            log.warning(f"samekeys: not added ({type(e).__name__})")      # no details: they could show the passphrase
    return None
