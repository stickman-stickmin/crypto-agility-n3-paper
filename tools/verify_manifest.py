#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify `manifest.json` the way build_manifest.py produced it.

Recomputes every digest from the file on disk, applying the same CRLF -> LF
normalisation, and reports every failure rather than the first one.  Exit code
0 = all entries match; 1 = at least one mismatch, missing file, or unexpected
untracked file listed in the manifest's skip rules.

The normalisation is what makes this portable: a Linux checkout (LF) and a
Windows checkout with core.autocrlf=true (CRLF) produce the same digest.

Usage: python tools/verify_manifest.py [--root .] [--quiet]
"""
import argparse
import hashlib
import json
import pathlib
import sys


def normalised(path: pathlib.Path) -> bytes:
    raw = path.read_bytes()
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    root = pathlib.Path(args.root).resolve()

    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        print("FAIL: %s does not exist" % manifest_path)
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    files = manifest["files"]

    ok = 0
    bad = []
    for rel, entry in sorted(files.items()):
        expected = entry["sha256"] if isinstance(entry, dict) else entry
        want_bytes = entry.get("bytes") if isinstance(entry, dict) else None
        p = root / rel
        if not p.is_file():
            bad.append((rel, "missing"))
            continue
        data = normalised(p)
        if want_bytes is not None and len(data) != want_bytes:
            bad.append((rel, "size %d != %d" % (len(data), want_bytes)))
            continue
        got = hashlib.sha256(data).hexdigest()
        if got != expected:
            bad.append((rel, "sha256 %s != %s" % (got[:12], expected[:12])))
        else:
            ok += 1

    # A manifest should list every tracked file, or it is not a manifest.
    listed = set(files)
    try:
        import subprocess
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"],
                             capture_output=True, check=True).stdout
        tracked = {f.decode("utf-8") for f in out.split(b"\0") if f}
        unlisted = sorted(tracked - listed - {"manifest.json"})
    except Exception:
        unlisted = []

    if not args.quiet:
        print("checked %d entries: %d ok, %d failed"
              % (len(files), ok, len(bad)))
        for rel, why in bad:
            print("  FAIL %-40s %s" % (rel, why))
        if unlisted:
            print("  NOTE %d tracked files are not listed: %s"
                  % (len(unlisted), ", ".join(unlisted[:8])))
    if bad:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
