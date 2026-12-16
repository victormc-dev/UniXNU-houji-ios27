#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Drop the DTrace probe descriptors so the native const window fits 24A446.

The prelink budget of ci-49905627046 shows the native __DATA_CONST still asking
for 0x124000 bytes against the 0x123578 the 24A446 layout leaves free at the
kernelcache root -- 0x4a88 bytes too many -- and that the board's own archives
contribute nothing to that segment (const-by-object.log: every archive reports
__DATA_CONST = 0, their constants already land in __DATA). The whole segment is
the kernel's own, and 0x147e9 bytes of it are the DTrace probe descriptors that
DTRACE_LABEL in osfmk/mach/arm/sdt_isa.h emits through every DTRACE_PROBE site:
__DATA_CONST,__sdt (regular, live_support) plus __DATA_CONST,__sdt_cstring
(cstring_literals).

Moving those sections into __DATA is not an option here: ci-49905627046 tried it
and prelink then failed with "Native __DATA overlaps a retained segment", so the
data segment has no room either. This step instead redefines DTRACE_LABEL to
nothing for the kernel build: the probe sites keep their nop (DTRACE_CALL is
DTRACE_LABEL plus a nop), the descriptors and their strings are simply not
emitted, and the native const loses 0x147e9 bytes in place without growing any
other segment. No linker flags are involved, so this does not depend on which ld
the runner ships.

Nothing reads the descriptors on the bring-up path: bsd/dev/dtrace/sdt.c finds
them with getsectbynamefromheader(mh, "__DATA_CONST", "__sdt") and returns when
the section is absent, so the sdt provider simply enumerates no probes. There are
no __start/__stop references to the section, so nothing goes undefined at link.

The edit lands in the XNU work tree the kernel pass compiles from, plus export
copies when present, and is idempotent.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.cache/xnu-work'
HEADER = 'osfmk/mach/arm/sdt_isa.h'
EXPORTS = [ROOT / 'build/xnu/ios-obj/EXPORT_HDRS', ROOT / 'build/xnu/obj/EXPORT_HDRS']
MARKER = '/* unixnu-drop-sdt-descriptors */'
BLOCK = f"""
{MARKER}
/*
 * UniXNU (houji, 24A446): every DTRACE_PROBE site emits a descriptor and its
 * provider/name strings into __DATA_CONST,__sdt and __DATA_CONST,__sdt_cstring,
 * 0x147e9 bytes that do not fit the const window the prelink layout gives the
 * native kernel, and __DATA has no room for them either. The probe sites keep
 * their nop (DTRACE_CALL = DTRACE_LABEL + nop); only the descriptors go away.
 * sdt.c looks the section up with getsectbynamefromheader and returns when it is
 * missing, and nothing references it as a section symbol.
 */
#if defined(KERNEL)
#undef DTRACE_LABEL
#define DTRACE_LABEL(p, n)
#endif
"""


def drop(path):
    text = path.read_text()
    if MARKER in text:
        return 'present'
    if '#define DTRACE_LABEL(p, n)' not in text:
        sys.exit(f'{path}: no DTRACE_LABEL definition; the xnu feed changed')
    path.chmod(0o644)
    path.write_text(text.rstrip('\n') + '\n' + BLOCK)
    return 'dropped'


def main():
    source = WORK / HEADER
    if not source.is_file():
        sys.exit(f'{source} missing: the XNU work tree has not been prepared')
    print(f'sdt descriptors: work tree {drop(source)}')
    for export_root in EXPORTS:
        target = export_root / HEADER
        if target.is_file():
            print(f'sdt descriptors: {target.relative_to(ROOT)} {drop(target)}')


if __name__ == '__main__':
    main()
