#!/usr/bin/env python3
"""Generate the Adreno 750 GMU register/setup inputs for houji from pinned sources.

Writes build/sheng-gmu/ShengGmuSource.h, which Sm8550Platform's ShengGmu.c and Adreno740 read:

  ShengGmuSource.h  GMU/RSCC/PDC register offsets, chip ids, the GMU window table, the A740-family
                    RSC/PDC setup sequence taken from a6xx_gmu_rpmh_init(), the fatal-interrupt masks and
                    the GMU firmware identity policy.

The offsets, the sequence and the window table come from the pinned Linux v6.16 sources and the mainline
sm8650.dtsi. Nothing here touches hardware: this is source evidence, and the runtime result is only
known after the bring-up runs on the phone.
"""
import argparse
import ast
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from houji_adreno_common import (CATALOG, CHIP_ID, GMU_C, LINUX_DTSI, SOURCES,
                                 ensure_adreno_cache, gpu_gmu_windows, load_pins,
                                 sha, verify_source)

NS = {'r': 'http://nouveau.freedesktop.org/'}
ORDERED = ['gmu', 'rscc', 'gmu_pdc', 'kgsl_3d0_reg_memory', 'cx_mem']
CORE_REGISTERS = ['GMU_CM3_ITCM_START', 'GMU_CM3_DTCM_START', 'GMU_CM3_SYSRESET', 'GMU_CM3_BOOT_CONFIG',
                  'GMU_CM3_FW_INIT_RESULT', 'GMU_CM3_CFG', 'GMU_HFI_QTBL_ADDR', 'GMU_HFI_QTBL_INFO',
                  'GMU_HFI_CTRL_INIT', 'GMU_HFI_CTRL_STATUS', 'GMU_HOST2GMU_INTR_SET', 'GMU_SYS_BUS_CONFIG',
                  'GMU_ICACHE_CONFIG', 'GMU_DCACHE_CONFIG', 'GMU_AHB_FENCE_RANGE_0', 'GMU_GMU2HOST_INTR_INFO',
                  'GMU_AO_HOST_INTERRUPT_STATUS']
A6XX_VARIANT = ['GPU_GMU_CX_GMU_CX_FALNEXT_INTF', 'GPU_GMU_CX_GMU_CX_FAL_INTF']
RSCC_REGISTERS = ['GPU_RSCC_RSC_STATUS0_DRV0', 'RSCC_PDC_SLAVE_ID_DRV0', 'RSCC_HIDDEN_TCS_CMD0_ADDR',
                  'RSCC_HIDDEN_TCS_CMD0_DATA', 'RSCC_OVERRIDE_START_ADDR', 'RSCC_PDC_SEQ_START_ADDR',
                  'RSCC_PDC_MATCH_VALUE_LO', 'RSCC_PDC_MATCH_VALUE_HI', 'RSCC_SEQ_BUSY_DRV0']


def register(trees, regs, symbol, domain, name, variant=None):
    named = []
    for tree in trees:
        for domain_node in tree.findall('r:domain', NS):
            if domain_node.attrib['name'] != domain:
                continue
            named += [node for node in domain_node.findall('r:reg32', NS) if node.attrib.get('name') == name]
    matches = [node for node in named if variant is None or node.attrib.get('variants') == variant]
    if not matches and len(named) == 1 and 'variants' not in named[0].attrib:
        # v6.16 dropped the variant attribute on registers that have a single definition.
        matches = named
    if len(matches) != 1:
        raise SystemExit(f'Ambiguous/missing source register {symbol}')
    regs[symbol] = int(matches[0].attrib['offset'], 0)


def bit(trees, domain, name, field):
    for tree in trees:
        for domain_node in tree.findall('r:domain', NS):
            if domain_node.attrib['name'] != domain:
                continue
            for reg in domain_node.findall('r:reg32', NS):
                if reg.attrib.get('name') != name:
                    continue
                for entry in reg.findall('r:bitfield', NS):
                    if entry.attrib.get('name') == field:
                        return 1 << int(entry.attrib['pos'])
    raise SystemExit(f'Missing fatal bit {field}')


def number(expression, regs):
    expression = expression.strip()
    if '?' in expression:
        # A750 is ADRENO_7XX_GEN3, which adreno_is_a740_family() reports as an A740 family member.
        if not expression.startswith('adreno_is_a740_family(adreno_gpu)'):
            raise SystemExit('Unrecognized conditional')
        expression = expression.split('?', 1)[1].split(':', 1)[0].strip()
    expression = re.sub(r'BIT\((\d+)\)', lambda m: str(1 << int(m[1])), expression)
    expression = expression.replace('seqmem0_drv0_reg', str(regs['REG_RSCC_SEQ_MEM_0_DRV0_A740']))
    for name, value in regs.items():
        expression = re.sub(r'\b' + name.replace('REG_', 'REG_A6XX_', 1) + r'\b', str(value), expression)
    parsed = ast.parse(expression, mode='eval')
    if any(not isinstance(node, (ast.Expression, ast.Constant, ast.BinOp, ast.Add))
           for node in ast.walk(parsed)):
        raise SystemExit('Unsupported source expression ' + expression)
    return eval(compile(parsed, '<pinned-source-constant>', 'eval'), {'__builtins__': {}})


def prepare(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=Path(__file__).resolve().parents[1], type=Path)
    parser.add_argument('--cache', default=None, type=Path)
    parser.add_argument('--inputs', default=None, type=Path)
    parser.add_argument('--out', default=None, type=Path)
    parser.add_argument('--dtb', help='compiled houji device tree, only to cross-check the chip id')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    cache = (args.cache or root / '.cache' / 'adreno-source').resolve()
    pins = load_pins(root) if args.inputs is None else json.loads(Path(args.inputs).read_text())
    out = (args.out or root / 'build' / 'sheng-gmu').resolve()
    ensure_adreno_cache(root, cache)
    verify_source(cache, pins, SOURCES)

    dtsi = (cache / LINUX_DTSI).read_text()
    windows = gpu_gmu_windows(dtsi)
    if args.dtb:
        # The vendor tree names the GMU window from 0x3d68000; only its chip id is used here.
        blob = Path(args.dtb).read_bytes()
        if b'\x43\x05\x14\x01' not in blob:
            raise SystemExit('houji.dtb does not carry the A750 chip id 0x43051401')

    trees = [ET.parse(cache / ('drivers/gpu/drm/msm/registers/adreno/' + name)).getroot()
             for name in ('a6xx.xml', 'a6xx_gmu.xml')]
    regs = {}
    for name in CORE_REGISTERS:
        register(trees, regs, 'REG_' + name, 'A6XX', name)
    for name in A6XX_VARIANT:
        register(trees, regs, 'REG_' + name, 'A6XX', name, 'A6XX')
    for index in (8, 9, 10):
        register(trees, regs, f'REG_GMU_GENERAL_{index}', 'A6XX', f'GMU_GENERAL_{index}', 'A7XX')
    for name in RSCC_REGISTERS:
        register(trees, regs, 'REG_' + name, 'A6XX', name)
    register(trees, regs, 'REG_RSCC_SEQ_MEM_0_DRV0_A740', 'A6XX', 'RSCC_SEQ_MEM_0_DRV0_A740', 'A7XX')
    register(trees, regs, 'REG_CX_MISC_TCM_RET_CNTL', 'A6XX_CX_MISC', 'CX_MISC_TCM_RET_CNTL', 'A7XX-')
    register(trees, regs, 'REG_GBIF_QSB_SIDE0', 'A6XX', 'GBIF_QSB_SIDE0')
    for name in ('SEQ_START_ADDR', 'ENABLE_PDC'):
        register(trees, regs, 'REG_PDC_GPU_' + name, 'A6XX_PDC', 'GPU_' + name)

    fatal = sum(bit(trees, 'A6XX', 'GMU_AO_HOST_INTERRUPT_STATUS', name)
                for name in ('WDOG_BITE', 'FENCE_ERR', 'HOST_AHB_BUS_ERROR'))
    cm3 = bit(trees, 'A6XX', 'GMU_GMU2HOST_INTR_INFO', 'CM3_FAULT')

    source = (cache / GMU_C).read_text()
    init = source[source.index('static void a6xx_gmu_rpmh_init('):
                  source.index('/*\n * The lowest 16 bits')]
    setup = []
    prefix = init[init.index('/* Disable SDE clock gating */'):init.index('/* The second spin')]
    for reg, value in re.findall(r'gmu_write_rscc\(gmu,\s*([^,]+),\s*([\s\S]*?)\);', prefix):
        setup.append((1, 4 * number(reg, regs), number(value, regs)))
    if 'seqmem0_drv0_reg = REG_A7XX_RSCC_SEQ_MEM_0_DRV0_A740;' not in init:
        raise SystemExit('A740 sequencer selection absent')
    at = init.index('gmu_write_rscc(gmu, seqmem0_drv0_reg,')
    for reg, value in re.findall(r'gmu_write_rscc\(gmu,\s*([^,]+),\s*([^;]+)\);', init[at:init.index('} else {', at)]):
        setup.append((1, 4 * number(reg, regs), number(value, regs)))
    for reg, value in re.findall(r'pdc_write\(pdcptr,\s*([^,]+),\s*([^;]+)\);', init[init.index('setup_pdc:'):]):
        setup.append((2, 4 * number(reg, regs), number(value, regs)))
    if len(setup) != 19:
        raise SystemExit('A740-family RSC/PDC sequence length differs: ' + str(len(setup)))

    # ShengGmu addresses a GMU register as word * 4 - SHENG_GMU_CORE_GPU_DELTA inside the gmu window. v6.16
    # numbers them from the GMU block (CM3_SYSRESET 0x5000); an older pin numbered them from the GPU base
    # (0x1f800) and needs the window delta removed. Either way CM3_SYSRESET must land at gmu+0x14000, which
    # is where the hardware holds the CM3 in reset.
    delta = windows[0]['base'] - windows[3]['base'] \
        if regs['REG_GMU_CM3_SYSRESET'] * 4 >= windows[0]['base'] - windows[3]['base'] else 0
    if regs['REG_GMU_CM3_SYSRESET'] * 4 - delta != 0x14000:
        raise SystemExit('GMU register numbering does not put CM3_SYSRESET at gmu+0x14000')
    for window, offset, value in setup:
        if offset & 3 or offset + 4 > windows[window]['bytes'] or not 0 <= value <= 0xffffffff:
            raise SystemExit('Generated setup outside its window')

    catalog = (cache / CATALOG).read_text()
    record = re.search(r'\.chip_ids = ADRENO_CHIP_IDS\(0x%08x\)([\s\S]*?)\.preempt_record_size' % CHIP_ID,
                       catalog)
    if not record:
        raise SystemExit('A750 chip id record absent from the pinned catalog')
    chip = int(re.search(r'\.gmu_chipid = (0x[0-9a-f]+)', record[1])[1], 0)
    firmware = pins['firmware']['files']['qcom/gmu_gen70900.bin']

    out.mkdir(parents=True, exist_ok=True)
    text = '/* Generated from pinned Linux v6.16 source and sm8650.dtsi. Do not commit. */\n'
    text += '#include <stdint.h>\n#include <stddef.h>\n'
    text += '\n'.join('#define ' + key + ' UINT32_C(' + hex(value) + ')' for key, value in regs.items()) + '\n'
    text += '#define SHENG_GMU_CHIP_ID UINT32_C(0x%08x)\n' % CHIP_ID
    text += '#define SHENG_GMU_FW_CHIP_ID UINT32_C(' + hex(chip) + ')\n'
    text += '#define SHENG_GMU_CORE_GPU_DELTA ' + hex(delta) + 'u\n'
    text += '#define SHENG_GMU_FIRMWARE_BYTES ' + str(firmware['bytes']) + 'u\n'
    text += '#define SHENG_GMU_AO_FATAL_MASK ' + hex(fatal) + 'u\n'
    text += '#define SHENG_GMU_CM3_FATAL_MASK ' + hex(cm3) + 'u\n'
    text += 'static const uint8_t sheng_gmu_firmware_sha256[32]={' + \
        ','.join('0x' + firmware['sha256'][i:i + 2] for i in range(0, 64, 2)) + '};\n'
    text += 'static const uint64_t sheng_gmu_window_physical[5]={' + \
        ','.join(hex(window['base']) for window in windows) + '};\n'
    text += 'static const size_t sheng_gmu_window_bytes[5]={' + \
        ','.join(hex(window['bytes']) for window in windows) + '};\n'
    text += 'typedef struct {unsigned window;size_t byte_offset;uint32_t value;} ShengGmuSetupWrite;\n'
    text += '#define SHENG_GMU_RSC_SETUP_COUNT 19u\n'
    text += 'static const ShengGmuSetupWrite sheng_gmu_rsc_setup[19]={\n'
    text += '\n'.join('{' + str(window) + ',' + hex(offset) + ',' + hex(value) + '},'
                      for window, offset, value in setup) + '\n};\n'
    header = out / 'ShengGmuSource.h'
    header.write_text(text)

    report = dict(linux_revision=pins['linux']['commit'], chip_id=hex(CHIP_ID), gmu_firmware_chip_id=hex(chip),
                  window_names=ORDERED, windows=windows, rsc_setup=setup, core_gpu_delta=delta,
                  registers=regs, firmware_policy=firmware, generated_header_sha256=sha(header),
                  source_analysis_only=True, hardware_registers_observed=False)
    (out / 'houji-gmu-source-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print('PASS: A750 GMU windows, chip id and the 19-write A740 RSC/PDC sequence from pinned sources')
    return out, report


if __name__ == '__main__':
    prepare()
