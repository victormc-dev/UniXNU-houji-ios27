#!/usr/bin/env python3
"""Patch UniXNU bootimg.py so dtb nodes are created idempotently (-p, not -c).

patch_dtb() runs `fdtput -c <work> <node>` for each board.toml [[bootimg.dtb_node]].
The houji device tree extracted from the official vendor_boot already carries /chosen,
so `-c` fails with FDT_ERR_EXISTS. `-p` creates only missing nodes and succeeds when
the node already exists (the same switch extract-houji-firmware.py uses).
"""
import sys
from pathlib import Path

OLD = "run([fdtput, '-c', work, node['path']], capture=True)"
NEW = "run([fdtput, '-p', work, node['path']], capture=True)"


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "UniXNU-official/scripts/unixnu/bootimg.py")
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        print(f"[OK] {path} already patched")
        return 0
    if OLD not in text:
        raise SystemExit(f"{OLD!r} not found in {path}")
    path.write_text(text.replace(OLD, NEW, 1), encoding="utf-8")
    print(f"[OK] patched {path}: fdtput -c -> -p")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
