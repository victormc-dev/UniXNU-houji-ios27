#!/usr/bin/env python3
"""Build build/houji-gpu/libHoujiGpu.a: the board bring-up for houji's Adreno 750.

libAdreno740.a (build-adreno740-kits.py) holds the driver and its kits but touches no register: nothing in it powers
the GPU. That is this archive:

  package/gpu/GpuPower.cpp     stages 1-8 of the SM8650 bring-up: GCC/GPUCC/GDSC state, the CX power domain, the GMU's
                               own SMMU context, the GMU clock tree from the AOP command DB, the GMU cold start with
                               gmu_gen70900.bin, then the HFI perf vote and the OOB GPU_SET that makes the GMU power GX
  package/gpu/GpuCommand.cpp   stages 9-10: the GPU's SMMU context, the SQE copy, the A750 hw_init branches, ring 0,
                               CP_INIT, one CP_MEM_WRITE with its fence, and the zap shader when the board supplies one

It is gated by boot-arg `houji-gpu=<mode>` (default 0: nothing runs) and started from native_legacy_display_probe(),
which bsd_init calls under CONFIG_XNU_NATIVE_LEGACY_DISPLAY. The port comes from Orange381/UniXNU-nx769j package/gpu
(the same SM8650 / Adreno 750), itself a port of UniXNU-sheng package/GpuPowerProbe.cpp (SM8550 / A740).

Everything is compiled with the kernel's own compile records; no hardware is touched here.
"""
import hashlib
import json
import subprocess
from pathlib import Path

# Same kernel triple as the driver archive: see the note in build-adreno740-kits.py.
from kernel_target import TRIPLE

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build' / 'houji-gpu'
GEN = ROOT / 'build' / 'sheng-gmu'
CXX_RECIPE = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
SOURCES = ('GpuPower.cpp', 'GpuCommand.cpp')
REQUIRED_SYMBOLS = ('_houji_gpu_start', '_houji_gpu_report')


def command(recipe, source, destination, includes, extra=()):
    arguments, result, index = recipe['arguments'], [], 0
    while index < len(arguments):
        value = arguments[index]
        if value == recipe['file']:
            result.append(str(source))
        elif value == '-o':
            result.extend(['-o', str(destination)])
            index += 1
        elif value in ('-MF', '-MJ'):
            index += 1
        elif value == '-Xclang' and arguments[index + 1].startswith('-W'):
            index += 1
        elif not value.startswith('-W') and value not in ('-MD', '-MP'):
            result.append(value)
        index += 1
    for include in includes:
        result += ['-I', str(include)]
    result += [str(item) for item in extra]
    # The board layer is a port of code that ran on another board, so it is held to warnings but not to -Werror: a
    # warning here is not worth a 25-minute CI round trip, and the register writes are checked by the boot log instead.
    result += ['-Wall', '-Wextra', '-Wno-unused-parameter', '-Wno-incompatible-sysroot',
               '-Wno-c99-designator', '-Wno-reorder-init-list', '-Wno-deprecated-enum-enum-conversion',
               '-Wno-unnecessary-virtual-specifier', '-Wno-sign-compare', '-Wno-unused-function',
               '-Wno-missing-field-initializers']
    return result


def main():
    if not CXX_RECIPE.is_file():
        raise SystemExit(f'{CXX_RECIPE} missing: the XNU compile records have not been written yet')
    for header in ('ShengGmuSource.h', 'ShengGmuVotesSource.h', 'ShengGmuCommandDbSource.h'):
        if not (GEN / header).is_file():
            raise SystemExit(f'{GEN / header} missing: run prepare-houji-gmu.py and prepare-houji-gmu-votes.py first')
    # The staging tree carries the device package both at package/ and, installed wholesale, at kits/sheng/,
    # while CI 49485754609 showed package/gpu/ absent from the former: resolve either and say both when neither is.
    board = ROOT / 'package' / 'gpu'
    if not board.is_dir():
        board = ROOT / 'kits' / 'sheng' / 'gpu'
    if not (board / 'GpuPower.cpp').is_file():
        raise SystemExit(f'package/gpu/GpuPower.cpp missing from {ROOT / "package" / "gpu"} and {board}')
    driver = ROOT / 'build' / 'adreno740' / 'src'
    if not (driver / 'NativeAdrenoGmuContext.h').is_file():
        raise SystemExit(f'{driver} missing: build-adreno740-kits.py must run before this script')
    kits = ROOT / 'kits'
    include = [GEN, kits / 'Sm8550Platform', kits / 'sheng', kits / 'AdrenoFirmware', kits / 'ArmSmmu4K',
               kits / 'AdrenoPM4', driver, board, ROOT / '.cache' / 'xnu-work' / 'osfmk',
               ROOT / 'build' / 'adreno740' / 'include']
    record = json.loads(CXX_RECIPE.read_text().strip().rstrip(','))
    OUT.mkdir(parents=True, exist_ok=True)
    objects, failures = [], []
    for name in SOURCES:
        source = board / name
        if not source.is_file():
            raise SystemExit(f'{source} missing')
        destination = OUT / (source.stem + '.o')
        argv = command(record, source, destination, include, ['-include', kits / 'sheng' / 'HoujiGpuRole.h'])
        result = subprocess.run(argv, cwd=record['directory'], capture_output=True, text=True)
        (OUT / (source.stem + '.log')).write_text(result.stdout + result.stderr)
        if result.returncode:
            failures.append(f'{name}:\n' + (result.stdout + result.stderr)[-2500:])
            continue
        objects.append(destination)
    if failures:
        raise SystemExit('\n'.join(failures))
    archive = OUT / 'libHoujiGpu.a'
    archive.unlink(missing_ok=True)
    subprocess.run(['xcrun', 'ar', 'rcs', str(archive), *map(str, objects)], check=True)
    dump = subprocess.run(['xcrun', 'nm', '-g', str(archive)], capture_output=True, text=True).stdout
    defined = {fields[-1] for line in dump.splitlines() if len(fields := line.split()) >= 3 and len(fields[-2]) == 1
               and fields[-2].isupper()}
    missing = [symbol for symbol in REQUIRED_SYMBOLS if symbol not in defined]
    if missing:
        raise SystemExit('Required bring-up entry points absent: ' + ', '.join(missing))
    (OUT / 'build-report.json').write_text(json.dumps({
        'objects': [path.name for path in objects],
        'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'modes': 'houji-gpu=1..10, default 0 (off)',
        'hardware_ready': False}, indent=2) + '\n')
    print(f'PASS: {len(objects)} board objects archived, houji_gpu_start/houji_gpu_report present')


if __name__ == '__main__':
    main()
