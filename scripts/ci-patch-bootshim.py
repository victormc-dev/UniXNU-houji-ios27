#!/usr/bin/env python3
"""Patch BootShim.S so the ARM64 image header's image_size covers shim + FD.

bootimg.py (scripts/unixnu/bootimg.py, compile_shim) verifies
    struct.unpack_from('<QQ', shim, 8) == (base, len(shim) + size)
i.e. header offset 8 = FD_BASE and offset 16 = shim length + FD_SIZE (the whole
ARM64 image). Upstream BootShim.S writes only `.quad FD_SIZE` at offset 16, which
omits the shim itself and fails that check with:
    the ARM64 image header does not describe the shim plus the firmware volume.
"""
import sys
from pathlib import Path

OLD = "  .quad FD_SIZE\n"
NEW = "  .quad (_Payload - _Head) + FD_SIZE\n"


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "uefi-example/BootShim/BootShim.S")
    text = path.read_text(encoding="utf-8")
    if NEW in text:
        print(f"[OK] {path} already patched")
        return 0
    if OLD not in text:
        raise SystemExit(f"{OLD!r} not found in {path}")
    path.write_text(text.replace(OLD, NEW, 1), encoding="utf-8")
    print(f"[OK] patched {path}: image_size = shim + FD_SIZE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
