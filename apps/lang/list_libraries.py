# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Writes THIRD-PARTY-LICENSES for the Python libraries that are installed beside our apps, from what each library says itself.

    .../venv/bin/python list_libraries.py TITLE OUR_PACKAGE...   prints the list"""
import sys
from importlib.metadata import distributions

title, ours = sys.argv[1], {x.lower() for x in sys.argv[2:]}
rows, texts = [], []
for d in sorted(distributions(), key=lambda d: (d.metadata["Name"] or "").lower()):
    m = d.metadata
    name = m["Name"] or ""
    if name.lower().startswith("future-") or name.lower() in ours or name.lower() in ("pip", "setuptools", "wheel"):
        continue
    kinds = [c.rsplit("::", 1)[1].strip() for c in m.get_all("Classifier") or [] if c.startswith("License ::")]
    lic = m["License-Expression"] or "; ".join(k for k in kinds if k != "OSI Approved") or ((m["License"] or "").splitlines() or ["see its licence file"])[0][:100]
    site = m["Home-page"] or next((u.split(",", 1)[1].strip() for u in m.get_all("Project-URL") or []), "")
    rows.append(f"{name} {d.version}  ({lic})  {site}".rstrip())
    for f in d.files or []:
        if f.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")) and ".dist-info" in str(f):
            texts.append(f"  {name}: {d.locate_file(f)}")
print(f"""{title}: libraries by other people

These are installed as they are, unchanged, beside our own code. Each belongs to its own authors and keeps its own licence.
None of their code is copied into ours.

""" + "\n".join(rows) + "\n\nThe full licence texts are on this computer:\n" + "\n".join(texts))
if len(rows) < 3:
    sys.exit("too few libraries found: something is wrong")
