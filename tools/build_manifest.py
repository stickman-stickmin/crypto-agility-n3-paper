#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rebuild `manifest.json`: one SHA-256 per file, invariant across platforms.

WHY THE OLD MANIFEST COULD NOT BE VERIFIED ANYWHERE
    review v2, S5.5: of the 45 entries in the previous manifest, 37 hashed the
    committed (LF) blob, 5 hashed a CRLF rendering of the same file, 1 matched
    neither, 1 listed the manifest itself (unsatisfiable by construction), and
    1 named `evidence.zip`, which is not in the tree and is git-ignored.  A Linux
    checkout therefore failed 5-6 entries and a Windows checkout with
    `core.autocrlf=true` failed 37.  No single checkout could pass.

WHAT THIS SCRIPT DOES
    Hashes the *content with CRLF normalised to LF*, for every file that is
    tracked or untracked-but-not-ignored, so the digest is a property of the
    file and not of the checkout's line-ending configuration.  Keys are
    forward-slash relative paths.  The manifest does not list itself, and
    `evidence.zip` is neither listed nor required: if it is absent it is simply
    not part of the evidence package.

    Each entry also records the byte length of the normalised content, so that a
    truncated copy fails with a size error rather than a hash mismatch.

VERIFICATION
    tools/verify_manifest.py recomputes every entry the same way and exits
    non-zero on the first mismatch.

Usage: python tools/build_manifest.py [--root .]
"""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import time

SKIP_TOP = {".git", "__pycache__"}
SELF = "manifest.json"


def list_files(root: pathlib.Path):
    """Tracked files plus untracked-but-not-ignored files, repo-relative."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others",
             "--exclude-standard", "-z"],
            capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        # Fallback: walk the tree without git.
        files = []
        for p in sorted(root.rglob("*")):
            if p.is_dir():
                continue
            rel = p.relative_to(root).as_posix()
            if rel.split("/")[0] in SKIP_TOP or rel == SELF:
                continue
            files.append(rel)
        return files
    files = [f.decode("utf-8") for f in out.split(b"\0") if f]
    clean = []
    for rel in files:
        top = rel.split("/")[0]
        if top in SKIP_TOP or rel == SELF:
            continue
        clean.append(rel)
    return sorted(clean)


def normalised(path: pathlib.Path) -> bytes:
    """File content with CRLF (and lone CR) folded to LF."""
    raw = path.read_bytes()
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    args = ap.parse_args()
    root = pathlib.Path(args.root).resolve()

    files = list_files(root)
    entries = {}
    missing = []
    for rel in files:
        p = root / rel
        if not p.is_file():
            missing.append(rel)
            continue
        data = normalised(p)
        entries[rel] = {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }

    try:
        commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                capture_output=True, text=True,
                                check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(root), "status",
                                     "--porcelain"],
                                    capture_output=True, text=True,
                                    check=True).stdout.strip())
    except (subprocess.CalledProcessError, FileNotFoundError):
        commit, dirty = "(not a git checkout)", True

    payload = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_commit_base": commit,
        "working_tree_modified": dirty,
        "repro": "REPRO.md",
        "hash_input": ("each file's content with CRLF normalised to LF; "
                       "digest is therefore independent of the checkout's "
                       "line-ending configuration"),
        "excluded": {
            "manifest.json": "self-reference: a manifest cannot contain its "
                             "own digest",
            "evidence.zip": "not part of the repository; if an evidence "
                            "archive is published it belongs in the release, "
                            "not in this manifest",
            ".git/": "version-control metadata",
        },
        "n_files": len(entries),
        "files": entries,
    }

    out = root / SELF
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8", newline="\n")
    print("wrote %s: %d files, base commit %s%s"
          % (out, len(entries), commit[:7], " (+ local changes)" if dirty else ""))
    if missing:
        print("WARNING: listed but not present: %s" % ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
