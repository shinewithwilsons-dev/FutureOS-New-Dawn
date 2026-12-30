#!/usr/bin/env python3
"""Writes THIRD-PARTY-LICENSES: the notices of every package that is part of future-copy.
Run in this folder after `cargo fetch`:  python3 tools/licences.py > THIRD-PARTY-LICENSES
Fails if a package has no notice of its own that is not named below, or a licence we have not looked at."""
import collections, json, pathlib, re, subprocess, sys

ALLOWED = {"MIT", "Apache-2.0", "Zlib", "ISC", "BSD-2-Clause", "BSD-3-Clause", "Unicode-3.0", "Unlicense", "0BSD", "CC0-1.0", "BSL-1.0",
           "Apache-2.0 WITH LLVM-exception"}
# Packages that leave their notices out of the package; copied from their own project page.
OWN = {"https://github.com/AccessKit/accesskit": ["accesskit-LICENSE-APACHE", "accesskit-LICENSE-MIT", "accesskit-LICENSE.chromium"]}
run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True).stdout
target = "x86_64-unknown-linux-gnu"
used = {tuple(l.split()[:2]) for l in run("cargo", "tree", "-e", "normal", "--target", target, "--prefix", "none", "--color", "never").splitlines() if l.strip()}
packages = [p for p in json.loads(run("cargo", "metadata", "--format-version=1", "--filter-platform", target))["packages"]
            if (p["name"], "v" + p["version"]) in used and p["name"] != "future-copy"]
texts, missing, bad = collections.OrderedDict(), [], []
for p in sorted(packages, key=lambda p: (p["name"], p["version"])):
    lic = p["license"] or ""
    choices = [set(c.strip(" ()") for c in re.split(r"\bAND\b", o)) for o in re.split(r"\bOR\b|/", lic.replace("(", "").replace(")", ""))] if "AND" not in lic or "OR" not in lic \
        else [set(x.strip(" ()") for x in re.split(r"\bAND\b|\bOR\b", lic))]
    if not any(c <= ALLOWED for c in choices): bad.append(f"{p['name']}: {lic}")
    root = pathlib.Path(p["manifest_path"]).parent
    files = sorted(f for f in root.iterdir() if f.is_file() and re.match(r"(?i)(licen[cs]e|copying|copyright|notice|unlicense)", f.name))
    if (root / "LICENSES").is_dir(): files += sorted((root / "LICENSES").iterdir())
    label = f"{p['name']} {p['version']}"
    if not files: files = [pathlib.Path(__file__).parent / "licences" / f for f in OWN.get(p["repository"], [])]
    if not files: missing.append((label, lic, ", ".join(p["authors"]) or p.get("repository") or "", p.get("repository") or ""))
    for f in files: texts.setdefault(f.read_text("utf-8", "replace").strip().replace("\r\n", "\n"), []).append(label)
if missing: sys.exit("no notice: " + "; ".join(m[0] for m in missing))
if bad: sys.exit("not looked at yet: " + "; ".join(bad))
line = "=" * 80
print(f"""Future Copy: notices for third-party software

Future Copy itself is part of FutureOS New Dawn. Its program contains the {len(packages)} packages below, written by
other people. Thank you to all of them. Each keeps its own licence. Where a package offers a
choice of licences, FutureOS New Dawn uses it under a permissive one (never the GPL).

{line}
Packages
{line}
""")
for p in sorted(packages, key=lambda p: (p["name"], p["version"])): print(f"{p['name']} {p['version']}  ({p['license']})  {p.get('repository') or ''}")
for t, who in texts.items(): print(f"\n{line}\n{chr(10).join(sorted(set(who)))}\n{line}\n\n{t}")
print(f"{len(packages)} packages, {len(texts)} texts", file=sys.stderr)
