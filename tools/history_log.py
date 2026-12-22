# Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Write docs/HISTORY.md: one entry per build (version tag), kept even after old builds are trimmed.

Usage: python3 tools/history_log.py     (stdlib only; run before trimming history, and every build)
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "HISTORY.md")


def git(*a):
    return subprocess.run(["git", "-C", ROOT] + list(a), capture_output=True, text=True).stdout


def existing():
    if not os.path.exists(OUT):
        return {}
    text = open(OUT, encoding="utf-8").read()
    parts = re.split(r"(?m)^## ", text)[1:]
    return {p.split(" ", 1)[0]: "## " + p.rstrip() + "\n" for p in parts}


def entry(tag):
    date = git("log", "-1", "--format=%ad", "--date=short", tag).strip()
    stat = git("show", "--numstat", "--format=", tag).splitlines()
    rows, ins, dele = [], 0, 0
    for line in stat:
        a, d, name = (line.split("\t") + ["", "", ""])[:3]
        if a.isdigit() and d.isdigit():
            ins += int(a)
            dele += int(d)
            if name.endswith((".py", ".qml", ".yml", ".sh", ".bat", ".command")):
                rows.append((int(a) + int(d), name, a, d))
    rows.sort(reverse=True)
    top = "\n".join("- `%s` +%s / -%s" % (n, a, d) for _, n, a, d in rows[:10])
    return "## %s (%s)\n\n%d files, +%d / -%d lines.\n\nBiggest code files:\n\n%s\n" % (
        tag, date, len(stat), ins, dele, top or "- (none)")


def main():
    old = existing()
    tags = [t for t in git("tag", "--sort=creatordate").split() if t.startswith("v")]
    for t in tags:
        if t not in old:
            old[t] = entry(t)
    body = "# Build history\n\nOne entry per build; entries stay here after old builds are trimmed from git.\n\n"
    body += "\n".join(old[t] for t in tags if t in old)
    for t, e in old.items():
        if t not in tags:
            body += "\n" + e
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(body)
    print("wrote", OUT, "(%d builds)" % len(old))


if __name__ == "__main__":
    sys.exit(main())
