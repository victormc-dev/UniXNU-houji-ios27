#!/usr/bin/env python3
"""Patch UniXNU's seed-data-grow.py for macOS runners.

The upstream script finds the APFS container to grow by matching the whole
disk it just attached ("disk9") against the physical stores reported by
`diskutil apfs list -plist`. On GitHub's macOS runners that lookup returns
nothing and the build stops with "No APFS container found on the attached
seed", even though `diskutil list` shows the container on that disk.

`diskutil apfs resizeContainer` accepts a physical store as well as a
container reference, so this patch grows through the store instead.

Usage: python3 scripts/ci-patch-seed-grow.py [path/to/seed-data-grow.py]
"""

import sys
from pathlib import Path

DEFAULT = Path("UniXNU-official/scripts/seed-data-grow.py")

UPSTREAM = (
    "            listing = plistlib.loads(subprocess.check_output(['diskutil', 'apfs', 'list', '-plist']))\n"
    "            container = None\n"
    "            for entry in listing['Containers']:\n"
    "                if any(s['DeviceIdentifier'] == store for s in entry.get('PhysicalStores', [])):\n"
    "                    container = entry['ContainerReference']\n"
    "            if not container:\n"
    "                sys.exit('No APFS container found on the attached seed')\n"
    "            run('diskutil', 'apfs', 'resizeContainer', container, '0')"
)

REPLACEMENT = "            run('diskutil', 'apfs', 'resizeContainer', store, '0')"


def main(argv):
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT
    text = path.read_text()
    if REPLACEMENT in text and UPSTREAM not in text:
        print(f"{path}: already patched")
        return 0
    if UPSTREAM not in text:
        sys.exit(f"{path}: unexpected content, refusing to patch")
    path.write_text(text.replace(UPSTREAM, REPLACEMENT))
    print(f"{path}: growing the seed through its physical store")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))