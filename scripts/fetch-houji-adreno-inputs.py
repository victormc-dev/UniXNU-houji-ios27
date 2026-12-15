#!/usr/bin/env python3
"""Fetch only SHA-pinned Adreno source and firmware for houji (Xiaomi 14, SM8650 / Adreno 750).

The pins live in scripts/data/adreno-inputs.json. Every file is downloaded over plain HTTPS from
git.kernel.org (no token, no API quota) and must match its pinned byte count and SHA-256; nothing here
executes firmware. Proprietary blobs are never committed: they land in .cache/firmware/sheng-gpu, which
is ignored by Git.

The ZAP image is optional. Without it the GMU boots but protected (secure) contexts are unavailable; drop
the stock /odm/firmware/gen70900_zap.mbn into .cache/firmware/sheng-gpu/qcom/ or point
UNIXNU_GPU_FIRMWARE_DIR at a directory holding it.
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / 'scripts' / 'data' / 'adreno-inputs.json'


def get(url, timeout=60):
    request = urllib.request.Request(url, headers={'User-Agent': 'houji-offline-adreno-inputs'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def store(path, data, expected, label):
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != expected['bytes'] or digest != expected['sha256']:
        raise SystemExit(f'{label}: pinned identity differs ({len(data)} bytes, sha256 {digest})')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(data)


def main():
    pins = json.loads(PINS.read_text())
    linux = pins['linux']
    base = linux['repository'].rstrip('/') + '/plain/'
    source_root = ROOT / '.cache' / 'adreno-source'
    fetched = bytes_total = 0
    for name, expected in sorted(linux['files'].items()):
        path = source_root / name
        if path.is_file() and path.stat().st_size == expected['bytes'] and \
                hashlib.sha256(path.read_bytes()).hexdigest() == expected['sha256']:
            continue
        url = base + name + '?h=' + linux['commit']
        bytes_total += store(path, get(url), expected, name)
        fetched += 1

    firmware = pins['firmware']
    directory = Path(os.environ.get('UNIXNU_GPU_FIRMWARE_DIR') or ROOT / '.cache' / 'firmware' / 'sheng-gpu')
    fw_base = firmware['url_base'].rstrip('/') + '/'
    fw_fetched = 0
    missing_optional = []
    for name, expected in sorted(firmware['files'].items()):
        target = directory / name
        alt = directory / Path(name).name
        if (target.is_file() or alt.is_file()) and \
                hashlib.sha256((target if target.is_file() else alt).read_bytes()).hexdigest() == expected['sha256']:
            continue
        try:
            data = get(fw_base + name)
        except urllib.error.HTTPError as error:
            if error.code == 404 and not expected.get('required', True):
                missing_optional.append(name)
                continue
            raise
        bytes_total += store(target, data, expected, name)
        fw_fetched += 1
        print(f'firmware: {name} {expected["bytes"]} bytes pinned')

    print(f'PASS: {fetched} linux source files fetched ({bytes_total} bytes), {fw_fetched} firmware images, '
          f'{len(linux["files"])} source pins verified')
    if missing_optional:
        print('NOTE: optional firmware not fetched: ' + ', '.join(missing_optional))
    return 0


if __name__ == '__main__':
    sys.exit(main())
