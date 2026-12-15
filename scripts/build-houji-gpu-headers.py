#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Publish the board's GPU-role header into the XNU export tree before the Adreno archives build.

Adreno740 reads PRIO_DARWIN_GPU_BACKGROUND through sys/resource_private.h, which
patches/xnu/houji-gpu-role.patch adds. The archives build before the XNU pass and include the headers from
build/xnu/ios-obj/EXPORT_HDRS, which the previous XNU pass wrote: on a clean tree the archive would be
compiled against the unpatched copy. This copies the patched header across first, so the archive sees what
the kernel will. osfmk/kern/task.h is left alone because it is exported through unifdef; the GPU role call
reaches the driver through the force-included package/HoujiGpuRole.h instead.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.cache/xnu-work'
EXPORTS = [ROOT / 'build/xnu/ios-obj/EXPORT_HDRS', ROOT / 'build/xnu/obj/EXPORT_HDRS']
HEADERS = ('bsd/sys/resource_private.h',)


def main():
    copied = 0
    for name in HEADERS:
        source = WORK / name
        if not source.is_file():
            sys.exit(f'{source} missing: the XNU work tree has not been prepared')
        for export_root in EXPORTS:
            target = export_root / name
            if not target.is_file():
                continue
            if target.read_bytes() != source.read_bytes():
                target.chmod(0o644)
                shutil.copy2(source, target)
                copied += 1
    print(f'houji gpu-role headers: {copied} exported copies updated')


if __name__ == '__main__':
    main()
