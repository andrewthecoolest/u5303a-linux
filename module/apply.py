#!/usr/bin/env python3
"""apply.py <vendor source folder> <output folder>: make the fixed module source.

changes/*.delta are `diff -n` files: they hold only added lines and the line numbers to delete, so that
this repository repeats as little of the vendor's text as possible. result.sha256 is checked at the end.
"""
import hashlib, pathlib, sys

here = pathlib.Path(__file__).resolve().parent
src, out = map(pathlib.Path, sys.argv[1:3])

def apply(old, delta):
    old, delta = old.splitlines(True), delta.splitlines(True)
    new, pos, i = [], 0, 0
    while i < len(delta):
        kind = delta[i][:1]
        line, count = map(int, delta[i][1:].split())
        i += 1
        if kind == b"d":
            new += old[pos:line - 1]
            pos = line - 1 + count
        elif kind == b"a":
            new += old[pos:line] + delta[i:i + count]
            pos = max(pos, line)
            i += count
        else:
            sys.exit("ERROR: damaged delta file")
    return b"".join(new + old[pos:])

out.mkdir(parents=True, exist_ok=True)
for row in (here / "result.sha256").read_text().splitlines():
    want, name = row.split()
    data = (src / name).read_bytes()
    delta = here / "changes" / (name + ".delta")
    if delta.exists():
        data = apply(data, delta.read_bytes())
    if hashlib.sha256(data).hexdigest() != want:
        sys.exit(f"ERROR: {name} does not match, is this agmodinst 3.5.5 from the debian-10 folder?")
    (out / name).write_bytes(data)
