#!/usr/bin/env python3
"""Patch UniXNU bootimg.py so [[bootimg.dtb_node]] nodes are created idempotently.

patch_dtb() does two things per node:
  1. `fdtput -c <work> <node>`  -> fails with FDT_ERR_EXISTS when the node is
     already present (houji.dtb from the official vendor_boot has /chosen).
  2. `fdtput -t ... <node> <prop> <values...>` -> writes each property.

Fix: drop the explicit create (step 1) and pass `-p` to the property writes, which
creates missing parent nodes and succeeds when the node already exists.
"""
import sys
from pathlib import Path

OLD_CREATE = "        run([fdtput, '-c', work, node['path']], capture=True)\n"
OLD_PROP = "run([fdtput, '-t', prop.get('type', 's'), work, node['path'], prop['name'], *[str(v) for v in values]], capture=True)"
NEW_PROP = "run([fdtput, '-p', '-t', prop.get('type', 's'), work, node['path'], prop['name'], *[str(v) for v in values]], capture=True)"


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "UniXNU-official/scripts/unixnu/bootimg.py")
    text = path.read_text(encoding="utf-8")

    if OLD_CREATE not in text and OLD_PROP not in text:
        if NEW_PROP in text:
            print(f"[OK] {path} already patched")
            return 0
        raise SystemExit(f"patch targets not found in {path}")

    if OLD_CREATE in text:
        text = text.replace(OLD_CREATE, "", 1)
    if OLD_PROP in text:
        text = text.replace(OLD_PROP, NEW_PROP, 1)
    path.write_text(text, encoding="utf-8")
    print(f"[OK] patched {path}: drop fdtput -c, add -p to property writes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
