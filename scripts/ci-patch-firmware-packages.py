#!/usr/bin/env python3
"""Give [firmware] packages the roots the houji DSC actually includes.

houji.dsc starts with

    !include LanaiPkg/LanaiPkg.dsc.inc       -> Silicon/Qualcomm/LanaiPkg
    !include QcomPkg/QcomPkg.dsc.inc         -> Silicon/Qualcomm/QcomPkg
    !include SiliciumPkg/SiliciumPkg.dsc.inc -> Silicon/Silicium/SiliciumPkg

and those two .inc files pull in MsCorePkg / MsGraphicsPkg / MsWheaPkg / PcBdsPkg
(Common/Mu) and OemPkg (Common/Mu_OEM_Sample).  With only "{uefi}" in
PACKAGES_PATH the EDK II build stops at

    Platforms/Xiaomi/houjiPkg/houji.dsc(38): error 000E: File/directory not found
    LanaiPkg/LanaiPkg.dsc.inc is not found in packages path

so the board file gets the full set of roots.  Idempotent: rewrites nothing when
the list already matches.

usage: ci-patch-firmware-packages.py <board.toml>
"""

import re
import sys

PACKAGES = [
    "{uefi}",
    "{uefi}/Platforms/Xiaomi",
    "{uefi}/Silicon/Qualcomm",
    "{uefi}/Silicon/Silicium",
    "{uefi}/Common/Mu",
    "{uefi}/Common/Mu_OEM_Sample",
    "{tree}/package",
    "{tree}/drivers/DarwinBoot",
    "{edk2}",
]

BLOCK = "packages = [\n" + "".join(f'  "{p}",\n' for p in PACKAGES) + "]"


def find_packages(text):
    """(start, end) of the packages array inside the [firmware] table."""
    fw = re.search(r"(?m)^\[firmware\]\s*$", text)
    if not fw:
        sys.exit("board.toml has no [firmware] table")
    start = text.find("packages", fw.end())
    if start < 0:
        sys.exit("[firmware] has no packages key")
    open_b = text.find("[", start)
    depth = 0
    for i in range(open_b, len(text)):
        if text[i] == "[":
            depth += 1
        elif text[i] == "]":
            depth -= 1
            if depth == 0:
                return start, i + 1
    sys.exit("unterminated packages array")


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "board.toml"
    text = open(path, encoding="utf-8").read()
    start, end = find_packages(text)
    current = text[start:end]
    wanted = BLOCK
    if current.strip() == wanted.strip():
        print(f"{path}: packages already correct ({len(PACKAGES)} roots)")
        return
    open(path, "w", encoding="utf-8").write(text[:start] + wanted + text[end:])
    print(f"{path}: packages rewritten to {len(PACKAGES)} roots")
    print(wanted)


if __name__ == "__main__":
    main()
