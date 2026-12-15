#!/usr/bin/env python3
"""Shared pinned-input plumbing for the houji (SM8650 / Adreno 750) Adreno prepare scripts.

The board's own numbers come from two pinned, deterministic sources instead of the vendor device tree:

  arch/arm64/boot/dts/qcom/sm8650.dtsi   the mainline GPU/GMU windows (gmu starts at 0x3d6a000, where the
                                         vendor tree starts it at 0x3d68000 for the same end address), the
                                         GPU/GMU OPP tables and the aop command database reservation.
  drivers/gpu/drm/msm/adreno/*           the A740-family RSC/PDC sequence, the register map and the A750
                                         chip id record.

The vendor houji device tree only agrees on the chip id (0x43051401) and the register window *ends*; using
its GMU base would shift every GMU register by 0x2000.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

LINUX_DTSI = 'arch/arm64/boot/dts/qcom/sm8650.dtsi'
CATALOG = 'drivers/gpu/drm/msm/adreno/a6xx_catalog.c'
GMU_C = 'drivers/gpu/drm/msm/adreno/a6xx_gmu.c'
RPMPD = 'include/dt-bindings/power/qcom-rpmpd.h'
SOURCES = [LINUX_DTSI, CATALOG, GMU_C,
           'drivers/gpu/drm/msm/adreno/a6xx_gmu.h',
           'drivers/gpu/drm/msm/adreno/a6xx_gpu.c',
           'drivers/gpu/drm/msm/adreno/a6xx_gpu.h',
           'drivers/gpu/drm/msm/registers/adreno/a6xx.xml',
           'drivers/gpu/drm/msm/registers/adreno/a6xx_gmu.xml',
           RPMPD]

CHIP_ID = 0x43051401
GPU_COMPATIBLE = 'qcom,adreno-43051401'
GMU_COMPATIBLE = 'qcom,adreno-gmu-750.1'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_pins(root):
    path = Path(root) / 'scripts' / 'data' / 'adreno-inputs.json'
    if not path.is_file():
        raise SystemExit(f'missing {path}')
    return json.loads(path.read_text())


def ensure_adreno_cache(root, cache):
    """Fetch the SHA-pinned Linux/firmware inputs if any required file is absent."""
    required = [LINUX_DTSI, CATALOG, GMU_C,
                'drivers/gpu/drm/msm/registers/adreno/a6xx.xml',
                'drivers/gpu/drm/msm/registers/adreno/a6xx_gmu.xml',
                RPMPD]
    if all((Path(cache) / name).is_file() for name in required):
        return
    fetcher = Path(root) / 'scripts' / 'fetch-houji-adreno-inputs.py'
    if not fetcher.is_file():
        raise SystemExit('missing adreno source cache and no scripts/fetch-houji-adreno-inputs.py')
    print('houji-adreno: fetching pinned Adreno source/firmware inputs')
    subprocess.run([sys.executable, str(fetcher)], cwd=str(root), check=True)


def verify_source(cache, pins, names):
    for name in names:
        expected = pins['linux']['files'].get(name)
        if not expected:
            raise SystemExit(f'no pinned source entry: {name}')
        path = Path(cache) / name
        if not path.is_file() or sha(path) != expected['sha256'] or path.stat().st_size != expected['bytes']:
            raise SystemExit(f'pinned source differs: {name}')


def firmware_dir(root):
    for candidate in (os.environ.get('UNIXNU_GPU_FIRMWARE_DIR'),
                      Path(root) / '.cache' / 'firmware' / 'sheng-gpu'):
        if not candidate:
            continue
        path = Path(candidate)
        if (path / 'qcom' / 'gmu_gen70900.bin').is_file() or (path / 'gmu_gen70900.bin').is_file():
            return path.resolve()
    return (Path(root) / '.cache' / 'firmware' / 'sheng-gpu').resolve()


def firmware_files(directory):
    """Map the pinned key (qcom/<name>) to the file on disk, accepting both layouts."""
    directory = Path(directory)
    files = {}
    for key in ('qcom/gmu_gen70900.bin', 'qcom/gen70900_sqe.fw', 'qcom/gen70900_zap.mbn'):
        for candidate in (directory / key, directory / Path(key).name):
            if candidate.is_file():
                files[key] = candidate
                break
    return files


def dtsi_node(text, label):
    """Return the body of `label: node { ... }` with balanced braces."""
    match = re.search(r'^\s*' + label + r':\s+[\w,.\-]+@?[0-9a-f]*\s*\{', text, re.M)
    if not match:
        raise SystemExit(f'sm8650.dtsi node {label} absent')
    start, depth, index = match.end() - 1, 0, match.end() - 1
    while index < len(text):
        depth += text[index] == '{'
        depth -= text[index] == '}'
        if depth == 0:
            return text[start:index + 1]
        index += 1
    raise SystemExit(f'sm8650.dtsi node {label} unbalanced')


def dtsi_regions(body, label):
    """Parse reg/reg-names pairs (the DTSI uses two address cells and two size cells)."""
    names = re.search(r'reg-names\s*=\s*([^;]+);', body)
    reg = re.search(r'\breg\s*=\s*([^;]+);', body)
    if not names or not reg:
        raise SystemExit(f'sm8650.dtsi node {label} lacks reg/reg-names')
    windows = re.findall(r'<([^>]+)>', reg[1])
    labels = re.findall(r'"([^"]+)"', names[1])
    if len(windows) != len(labels):
        raise SystemExit(f'sm8650.dtsi node {label} reg/reg-names cardinality differs')
    regions = {}
    for name, cells in zip(labels, windows):
        values = [int(word, 0) for word in cells.split()]
        if len(values) != 4:
            raise SystemExit(f'sm8650.dtsi node {label} window {name} is not 2+2 cells')
        if values[0]:
            raise SystemExit(f'sm8650.dtsi node {label} window {name} has a 64-bit base')
        regions[name] = dict(base=values[1], bytes=values[3])
    return regions


def gpu_gmu_windows(dtsi_text):
    gmu = dtsi_regions(dtsi_node(dtsi_text, 'gmu'), 'gmu')
    gpu = dtsi_regions(dtsi_node(dtsi_text, 'gpu'), 'gpu')
    ordered_names = ['gmu', 'rscc', 'gmu_pdc', 'kgsl_3d0_reg_memory', 'cx_mem']
    missing = [name for name in ordered_names if name not in {**gmu, **gpu}]
    if missing:
        raise SystemExit('sm8650.dtsi lacks windows: ' + ', '.join(missing))
    merged = {**gmu, **gpu}
    windows = [dict(merged[name], name=name) for name in ordered_names]
    if windows[0]['base'] != 0x3d6a000 or windows[0]['bytes'] != 0x35000:
        raise SystemExit('sm8650.dtsi GMU window is not the mainline 0x3d6a000/0x35000')
    if windows[3]['base'] != 0x3d00000:
        raise SystemExit('sm8650.dtsi GPU window base differs')
    return windows


def command_db(dtsi_text):
    node = dtsi_node(dtsi_text, 'aop_cmd_db_mem')
    match = re.search(r'\breg\s*=\s*<([^>]+)>;', node)
    if not match:
        raise SystemExit('sm8650.dtsi command database lacks reg')
    values = [int(word, 0) for word in match[1].split()]
    if len(values) != 4 or values[0]:
        raise SystemExit('sm8650.dtsi command database reg is not 2+2 cells')
    return values[1], values[3]
