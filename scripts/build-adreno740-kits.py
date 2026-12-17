#!/usr/bin/env python3
"""Build build/adreno740/libAdreno740.a: Adreno740 plus its kits, for houji's Adreno 750.

The kernel links exactly this archive under CONFIG_XNU_NATIVE_ADRENO (scripts/build-xnu-4k-baseline.sh
force-loads build/adreno740/libAdreno740.a), so everything the A750 bring-up calls has to be inside it:

  kits/Sm8550Platform      ShengGmu.c (GMU cold start, RSC/PDC setup, HFI), ShengGmuCommandDb.c
  package (kits/sheng)     ShengGmuVotes.c (A750 OPP/BCM startup votes), HoujiGpuRole.c (task_get_gpu_role,
                           native_pmap_user_mappings, the pool diagnostic)
  kits/AdrenoFirmware      the HFI and firmware planner
  kits/ArmSmmu4K           the 4 KiB GPU SMMU tables and streams
  kits/AdrenoPM4           the command packet encoder
  drivers/Adreno740        NativeAdreno*.cpp except the user client and the Metal accelerator
  firmware.S               the GMU and SQE images as strong definitions over the weak defaults

Everything is compiled with the kernel's own compile records, so the objects match the kernel ABI. No
hardware is touched: this only proves the port compiles and links.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from houji_adreno_common import (CHIP_ID, ensure_adreno_cache, firmware_dir,
                                 firmware_files, load_pins)
# The kernel triple the compile records were produced for (arm64e). Anything assembled here must use it, or the
# archive mixes arm64 and arm64e objects: CI 49476340518 got "libAdreno740.a will be fat" and then nm could not
# read a single symbol ("Required kit definitions absent" for all eight).
from kernel_target import TRIPLE

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build' / 'adreno740'
GEN = ROOT / 'build' / 'sheng-gmu'
C_RECIPE = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT/bsd_init.o.json'
CXX_RECIPE = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
# NativeAdrenoService.cpp is the IOService personality: no personality is installed on this port, so it is not
# built (it would pull the whole IOKit user-client tree in). NativeAdrenoClient.cpp is the Metal-side transport
# and NativeAdrenoAccelerator.cpp the Metal accelerator, both of which belong to the addon stage.
EXCLUDED_DRIVER_SOURCES = ('NativeAdrenoClient.cpp', 'NativeAdrenoService.cpp', 'NativeAdrenoAccelerator.cpp',
                         'NativeAdrenoPublish.cpp',
                         # Host test harnesses: each has its own main() and stubs calloc/assert/chrono for a
                         # hostsim build. Upstream's kernel archive build never compiles them; globbing
                         # NativeAdreno*.cpp picked up the two that match the prefix once upstream added them.
                         'NativeGpuTraceTest.cpp', 'NativeGpuPerfCountersTest.cpp')
# NativeAdrenoPublish.cpp is the Metal payload's descriptor/view layer (AdrenoMetal, build stage payload), not a
# kernel archive object: it weak-imports iokit_physical_descriptor_close_notify, which xnu's kernel link does not
# resolve, so force-loading it into libAdreno740.a turned into 'Undefined symbols' at link time (CI 49504882577).
# The driver is compiled from a patched copy: patches/drivers/Adreno740 carries the A750 differences upstream does
# not have (the SQE buffer size; see the patch header). The copy keeps the component's own checkout untouched.
# The tree links only patch *components* under tree/patches (<name>), so patches/drivers/<name> exists only in the
# device repository: search up from the tree for it instead of assuming tree/patches/drivers (the first version of
# this script did, found nothing, and silently compiled the unpatched driver for every run up to 49935018411).
DRIVER_PATCHES_PATH = ('patches', 'drivers', 'Adreno740')


def driver_patches():
    """The board's driver-patch directory: $ADRENO740_PATCHES, then the tree, then every parent of it."""
    searched = []
    override = os.environ.get('ADRENO740_PATCHES')
    if override:
        searched.append(Path(override))
    searched.append(ROOT.joinpath(*DRIVER_PATCHES_PATH))
    searched += [parent.joinpath(*DRIVER_PATCHES_PATH) for parent in ROOT.parents]
    for candidate in searched:
        if candidate.is_dir():
            return candidate
    raise SystemExit('no driver patch directory; looked in: ' + ', '.join(str(path) for path in searched))
REQUIRED_SYMBOLS = ('_ShengGmuColdStart', '_ShengGmuBuildStartup', '_ShengGmuCommandDbInputs',
                    '_AdrenoFirmwarePlanGmu', '_ArmSmmu4KAttachStreams', '_ArmSmmu4KBindMmio',
                    '_AdrenoPM4Type7', '_NativeAdrenoGmuContextBringup')
FIRMWARE = (('_native_adreno_firmware_image', 'qcom/gmu_gen70900.bin'),
            ('_native_adreno_sqe_firmware_image', 'qcom/gen70900_sqe.fw'))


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
    result += ['-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-Wno-incompatible-sysroot',
               '-Wno-c99-designator', '-Wno-reorder-init-list', '-Wno-deprecated-enum-enum-conversion',
               '-Wno-unnecessary-virtual-specifier', '-Wno-sign-compare', '-Wno-unused-function',
               '-Wno-missing-field-initializers']
    return result


def patched_driver(source_root):
    """Copy drivers/Adreno740 to build/adreno740/src and apply this board's patches there."""
    if not source_root.is_dir() or not any(source_root.glob('NativeAdreno*.cpp')):
        raise SystemExit(f'{source_root} is empty: the Adreno740 component has not been checked out')
    patches = sorted(driver_patches().glob('*.patch'))
    if not patches:
        raise SystemExit(f'{driver_patches()} carries no .patch: the A750 driver differences are missing')
    copy = OUT / 'src'
    if copy.is_dir():
        shutil.rmtree(copy)
    shutil.copytree(source_root, copy)
    applied = []
    for patch in patches:
        result = subprocess.run(['patch', '-p1', '--forward', '--quiet', '-d', str(copy), '-i', str(patch)],
                                capture_output=True, text=True)
        if result.returncode:
            raise SystemExit(f'{patch.name} does not apply to the Adreno740 copy:\n{result.stdout}{result.stderr}')
        applied.append(patch.name)
    print('driver patches applied: ' + ', '.join(applied))
    return copy


def sqe_buffer_bytes(source_root):
    """GpuSqeBytes from the (patched) driver header: the buffer the CP microcode is copied into."""
    header = source_root / 'NativeAdrenoGpuContext.h'
    if not header.is_file():
        raise SystemExit(f'{header} missing: the Adreno740 checkout has no GPU context header')
    found = re.search(r'GpuSqeBytes\s*=\s*(0x[0-9a-fA-F]+)', header.read_text())
    if not found:
        raise SystemExit(f'{header} has no GpuSqeBytes constant')
    return int(found.group(1), 16)


def defined_symbols(archive):
    """The global definitions nm reports, from plain object members or from a thin/fat archive alike."""
    result = subprocess.run(['xcrun', 'nm', '-g', str(archive)], capture_output=True, text=True)
    names = set()
    for raw in result.stdout.splitlines():
        fields = raw.split()
        if len(fields) >= 3 and len(fields[-2]) == 1 and fields[-2].isupper():
            names.add(fields[-1])
    return names, result.stdout + result.stderr


def main():
    for record in (C_RECIPE, CXX_RECIPE):
        if not record.is_file():
            raise SystemExit(f'{record} missing: the XNU compile records have not been written yet')
    for header in ('ShengGmuSource.h', 'ShengGmuVotesSource.h', 'ShengGmuCommandDbSource.h'):
        if not (GEN / header).is_file():
            raise SystemExit(f'{GEN / header} missing: run prepare-houji-gmu.py and prepare-houji-gmu-votes.py first')

    kits = ROOT / 'kits'
    platform = kits / 'Sm8550Platform'
    package = kits / 'sheng'
    source_root = patched_driver(ROOT / 'drivers' / 'Adreno740')
    sqe_bytes = sqe_buffer_bytes(source_root)
    if not (platform / 'ShengGmu.c').is_file():
        raise SystemExit(f'{platform / "ShengGmu.c"} missing: the sm8550 SoC feed supplies it')
    if not (package / 'ShengGmuVotes.c').is_file():
        raise SystemExit(f'{package / "ShengGmuVotes.c"} missing: the device package supplies it')

    sources = [platform / 'ShengGmu.c', platform / 'ShengGmuCommandDb.c',
               package / 'ShengGmuVotes.c', package / 'HoujiGpuRole.c']
    sources += [kits / 'AdrenoFirmware' / name for name in
                ('AdrenoHfi.c', 'AdrenoHfiStartup.c', 'AdrenoHfiVotes.c', 'AdrenoFirmware.c')]
    sources += sorted((kits / 'ArmSmmu4K').glob('ArmSmmu4K*.c'))
    sources += [kits / 'AdrenoPM4' / 'AdrenoPM4.c']
    sources += sorted(path for path in source_root.glob('NativeAdreno*.cpp')
                      if path.name not in EXCLUDED_DRIVER_SOURCES)

    include = [GEN, platform, package, kits / 'AdrenoFirmware', kits / 'ArmSmmu4K', kits / 'AdrenoPM4',
               source_root, ROOT / '.cache' / 'xnu-work' / 'osfmk', OUT / 'include']
    c_recipe = json.loads(C_RECIPE.read_text().strip().rstrip(','))
    cxx_recipe = json.loads(CXX_RECIPE.read_text().strip().rstrip(','))
    (OUT / 'include').mkdir(parents=True, exist_ok=True)

    OUT.mkdir(parents=True, exist_ok=True)
    objects, failures = [], []
    for source in sources:
        cxx = source.suffix == '.cpp'
        recipe = cxx_recipe if cxx else c_recipe
        destination = OUT / (source.stem + ('.o' if cxx else '.c.o'))
        extra = ['-include', package / 'HoujiGpuRole.h'] if cxx else []
        argv = command(recipe, source, destination, include, extra)
        result = subprocess.run(argv, cwd=recipe['directory'], capture_output=True, text=True)
        (OUT / f'{source.stem}.log').write_text(result.stdout + result.stderr)
        if result.returncode:
            failures.append(f'{source.name}:\n' + (result.stdout + result.stderr)[-2500:])
            continue
        objects.append(destination)
    if failures:
        raise SystemExit('\n'.join(failures))

    pins = load_pins(ROOT)
    directory = firmware_dir(ROOT)
    files = firmware_files(directory)
    assembly = ['.section __DATA_CONST,__const']
    embedded = []
    for label, key in FIRMWARE:
        path = files.get(key)
        if path is None:
            raise SystemExit(f'firmware {key} missing from {directory}; run scripts/fetch-houji-adreno-inputs.py')
        blob = path.read_bytes()
        if key == 'qcom/gen70900_sqe.fw' and len(blob) > sqe_bytes:
            raise SystemExit(f'{key} is {len(blob)} bytes but the driver sizes its SQE buffer at {sqe_bytes} '
                             '(GpuSqeBytes): the A750 patch did not reach the compiled source')
        expected = pins['firmware']['files'][key]
        if len(blob) != expected['bytes'] or hashlib.sha256(blob).hexdigest() != expected['sha256']:
            raise SystemExit(f'firmware {key} does not match its pin')
        assembly += ['.p2align 12', '.globl ' + label, label + ':', '.incbin ' + json.dumps(str(path)),
                     label + '_end:', '.p2align 3', '.globl ' + label + '_size', label + '_size:',
                     '.quad ' + label + '_end-' + label]
        embedded.append((key, expected['bytes'], expected['sha256']))
    # The ZAP image is optional and the driver asks for it weakly; embed it only when the board supplied it.
    zap = files.get('qcom/gen70900_zap.mbn')
    if zap is not None:
        expected = pins['firmware']['files']['qcom/gen70900_zap.mbn']
        blob = zap.read_bytes()
        if len(blob) == expected['bytes'] and hashlib.sha256(blob).hexdigest() == expected['sha256']:
            label = '_native_adreno_zap_image'
            assembly += ['.p2align 12', '.globl ' + label, label + ':', '.incbin ' + json.dumps(str(zap)),
                         label + '_end:', '.p2align 3', '.globl ' + label + '_size', label + '_size:',
                         '.quad ' + label + '_end-' + label]
            embedded.append(('qcom/gen70900_zap.mbn', expected['bytes'], expected['sha256']))
        else:
            print('WARN: gen70900_zap.mbn does not match its pin; linking without a ZAP image')
    (OUT / 'firmware.S').write_text('\n'.join(assembly) + '\n')
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True).strip()
    subprocess.run(['xcrun', 'clang', '-target', TRIPLE, '-isysroot', sdk, '-Wno-incompatible-sysroot', '-c',
                    str(OUT / 'firmware.S'), '-o', str(OUT / 'firmware.o')], check=True)
    objects.append(OUT / 'firmware.o')

    archive = OUT / 'libAdreno740.a'
    archive.unlink(missing_ok=True)
    subprocess.run(['xcrun', 'ar', 'rcs', str(archive), *map(str, objects)], check=True)
    defined, dump = defined_symbols(archive)
    missing = [symbol for symbol in REQUIRED_SYMBOLS if symbol not in defined]
    if missing:
        raise SystemExit('Required kit definitions absent: ' + ', '.join(missing) +
                         f'\n{len(objects)} objects archived; nm reported {len(defined)} global definitions.'
                         '\nnm output starts:\n' + '\n'.join(dump.splitlines()[:40]))
    (OUT / 'build-report.json').write_text(json.dumps({
        'chip_id': hex(CHIP_ID), 'objects': [path.name for path in objects],
        'gpu_sqe_bytes': sqe_bytes, 'driver_patches': [path.name for path in driver_patches().glob('*.patch')],
        'firmware': [dict(key=key, bytes=size, sha256=digest) for key, size, digest in embedded],
        'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'source_sha256': {}, 'hardware_ready': False}, indent=2) + '\n')
    print(f'PASS: {len(objects)} objects archived with all eight required definitions, '
          f'{len(embedded)} firmware images embedded, SQE buffer {sqe_bytes} bytes')


if __name__ == '__main__':
    main()
