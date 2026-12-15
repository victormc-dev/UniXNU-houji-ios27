#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Give the Adreno 750 archives the GPU-role constants they compile against.

Adreno740's user client reads PRIO_DARWIN_GPU_BACKGROUND and PRIO_DARWIN_GPU_UTILITY from
bsd/sys/resource_private.h, and the driver's role call (task_get_gpu_role) is declared and defined by the board
in package/HoujiGpuRole.h / .c. This tree's xnu feed predates those two constants, and the archives compile
before the XNU pass, so this step writes them into the patched work tree and into the export headers the
archives include. It is idempotent and deliberately not a patch series entry: an appended pair of defines
cannot drift out of context the way a hunk can, and the XNU pass copies the same file onwards.

osfmk/kern/task.h is left alone because it is exported through unifdef; the role call reaches the driver
through the force-included package/HoujiGpuRole.h instead.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.cache/xnu-work'
HEADER = 'bsd/sys/resource_private.h'
EXPORTS = [ROOT / 'build/xnu/ios-obj/EXPORT_HDRS', ROOT / 'build/xnu/obj/EXPORT_HDRS']
MARKER = '#define PRIO_DARWIN_GPU_BACKGROUND'
BLOCK = """
/* Adreno 750 (houji): the GPU role a process runs under. The A740 user client reads these to pick the
 * foreground or background priority the render server set on it. This port assigns no role -- the board's
 * task_get_gpu_role() answers 0 -- so every client keeps the foreground value. The numbers keep the range
 * free above PRIO_DARWIN_GAME_MODE. */
#define PRIO_DARWIN_GPU_BACKGROUND 8
#define PRIO_DARWIN_GPU_UTILITY    9
"""


def inject(path):
    text = path.read_text()
    if MARKER in text:
        return False
    anchor = '#define PRIO_DARWIN_GAME_MODE   7'
    if anchor not in text:
        sys.exit(f'{path}: the PRIO_DARWIN_GAME_MODE anchor is absent; the xnu feed changed')
    at = text.index(anchor)
    line_start = text.rfind('\n', 0, at) + 1
    path.chmod(0o644)
    path.write_text(text[:line_start] + BLOCK.lstrip('\n') + text[line_start:])
    return True


def main():
    source = WORK / HEADER
    if not source.is_file():
        sys.exit(f'{source} missing: the XNU work tree has not been prepared')
    changed = inject(source)
    copied = 0
    for export_root in EXPORTS:
        target = export_root / HEADER
        if not target.is_file():
            continue
        if inject(target):
            copied += 1
    print(f'houji gpu-role constants: work tree {"written" if changed else "present"}, '
          f'{copied} export copies written')


if __name__ == '__main__':
    main()
