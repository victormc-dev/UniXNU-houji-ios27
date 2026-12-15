#!/usr/bin/env python3
"""Generate the Adreno 750 GPU/GMU OPP, BCM and command-database inputs for houji.

Writes, from pinned sources and no hardware access:

  build/sheng-gmu/ShengGmuVotesSource.h    the GPU and GMU OPP tables of the mainline sm8650.dtsi (index 0 is
                                           the zero placeholder ShengGmuPerfVote expects), the distinct GPU
                                           peak bandwidths and the A750 SH0/MC0/ACV policy of a6xx_catalog.c
  build/sheng-gmu/ShengGmuCommandDbSource.h the aop command database reservation of sm8650.dtsi

ACD is not claimed here: the mainline OPP table carries no qcom,acd-level, so every OPP reports acd_present
0 and the HFI startup leaves ACD off.
"""
import argparse
import json
import re
from pathlib import Path

from houji_adreno_common import (CATALOG, CHIP_ID, LINUX_DTSI, RPMPD,
                                 command_db, dtsi_node, ensure_adreno_cache,
                                 load_pins, sha, verify_source)


def opp_table(body, kind, levels):
    entries = []
    for cells in re.findall(r'opp-\d+ \{([^{}]*)\}', body):
        if 'opp-supported-hw' in cells or 'status' in cells:
            raise SystemExit('Unimplemented OPP policy in ' + kind)
        hz = int(re.search(r'opp-hz = /bits/ 64 <(\d+)>', cells)[1])
        level = levels[re.search(r'opp-level = <(\w+)>', cells)[1]]
        kbps = re.search(r'opp-peak-kBps = <(\d+)>', cells)
        entries.append(dict(hz=hz, level=level, kbps=int(kbps[1]) if kbps else 0,
                            acd_present=0, acd=0))
    entries.sort(key=lambda entry: entry['hz'])
    if not entries:
        raise SystemExit('empty OPP table in ' + kind)
    if kind == 'gpu' and any(not entry['kbps'] for entry in entries):
        raise SystemExit('missing GPU bandwidth')
    if any(entries[i]['level'] < entries[i - 1]['level'] for i in range(1, len(entries))):
        raise SystemExit('nonmonotonic OPP levels in ' + kind)
    if any(entry['hz'] > 0xffffffff for entry in entries):
        raise SystemExit('unrepresentable OPP frequency in ' + kind)
    return [dict(hz=0, level=0, kbps=0, acd_present=0, acd=0)] + entries


def prepare(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=Path(__file__).resolve().parents[1], type=Path)
    parser.add_argument('--cache', default=None, type=Path)
    parser.add_argument('--inputs', default=None, type=Path)
    parser.add_argument('--out', default=None, type=Path)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    cache = (args.cache or root / '.cache' / 'adreno-source').resolve()
    pins = load_pins(root) if args.inputs is None else json.loads(Path(args.inputs).read_text())
    out = (args.out or root / 'build' / 'sheng-gmu').resolve()
    ensure_adreno_cache(root, cache)
    verify_source(cache, pins, [CATALOG, LINUX_DTSI, RPMPD])

    levels = {}
    for match in re.finditer(r'#define\s+(RPMH_REGULATOR_LEVEL_\w+)\s+(\d+)', (cache / RPMPD).read_text()):
        levels[match[1]] = int(match[2])
    dtsi = (cache / LINUX_DTSI).read_text()
    gpu = opp_table(dtsi_node(dtsi, 'gpu_opp_table'), 'gpu', levels)
    gmu = opp_table(dtsi_node(dtsi, 'gmu_opp_table'), 'gmu', levels)
    if len(gpu) > 16 or len(gmu) > 4:
        raise SystemExit('OPP table too long for the HFI tables')
    db_base, db_bytes = command_db(dtsi)

    catalog = (cache / CATALOG).read_text()
    record = re.search(r'\.chip_ids = ADRENO_CHIP_IDS\(0x%08x\)([\s\S]*?)\.preempt_record_size' % CHIP_ID,
                       catalog)
    if not record:
        raise SystemExit('A750 chip id record absent from the pinned catalog')
    entries = re.findall(r'\{\s*\.name = "([A-Z0-9]+)",([^{}]+)\}', record[1])
    if [entry[0] for entry in entries] != ['SH0', 'MC0', 'ACV']:
        raise SystemExit('A750 BCM order differs')
    policies = []
    for name, body in entries:
        if name != 'ACV':
            buswidth = re.fullmatch(r'\s*\.buswidth = (\d+)\s*,?\s*', body)
            if not buswidth:
                raise SystemExit('A750 ' + name + ' buswidth differs')
            policies.append(dict(buswidth=int(buswidth[1]), fixed=0, perfmode=0, perfmode_kbps=0))
        else:
            acv = re.fullmatch(r'\s*\.fixed = true,\s*\.perfmode = BIT\((\d+)\),\s*'
                               r'\.perfmode_bw = (\d+),\s*', body)
            if not acv:
                raise SystemExit('A750 ACV policy differs')
            policies.append(dict(buswidth=0, fixed=1, perfmode=1 << int(acv[1]), perfmode_kbps=int(acv[2])))
    bandwidths = sorted({entry['kbps'] for entry in gpu} - {0})
    if not bandwidths:
        raise SystemExit('no GPU bandwidths')

    out.mkdir(parents=True, exist_ok=True)
    text = '/* Generated from pinned sm8650.dtsi and the A750 catalog record. */\n#include <stdint.h>\n'
    text += '#define SHENG_GMU_VOTES_CHIP_ID 0x%08xu\n' % CHIP_ID
    text += 'typedef struct {uint64_t hz;uint32_t level,kbps,acd_present,acd;} ShengGmuOpp;\n'
    for kind, records in (('gpu', gpu), ('gmu', gmu)):
        text += '#define SHENG_' + kind.upper() + '_OPPS ' + str(len(records)) + 'u\n'
        text += 'static const ShengGmuOpp sheng_' + kind + '_opps[]={\n'
        text += '\n'.join('{' + ','.join(str(int(entry[key])) for key in
                                        ('hz', 'level', 'kbps', 'acd_present', 'acd')) + '},'
                          for entry in records) + '\n};\n'
    text += '#define SHENG_GPU_BANDWIDTHS ' + str(len(bandwidths)) + 'u\n'
    text += 'static const uint32_t sheng_gpu_bandwidths[]={' + ','.join(map(str, bandwidths)) + '};\n'
    text += 'static const AdrenoHfiBcm sheng_bcm_policy[3]={\n'
    text += '\n'.join('{.buswidth=' + str(entry['buswidth']) + ',.fixed=' + str(entry['fixed']) +
                      ',.perfmode=' + str(entry['perfmode']) +
                      ',.perfmode_kbps=' + str(entry['perfmode_kbps']) + '},' for entry in policies) + '\n};\n'
    header = out / 'ShengGmuVotesSource.h'
    header.write_text(text)

    db_header = out / 'ShengGmuCommandDbSource.h'
    db_header.write_text('/* Pinned sm8650.dtsi reservation; the runtime table is read from the reserved region. */\n'
                         '#define SHENG_GMU_COMMAND_DB_BASE UINT64_C(' + hex(db_base) + ')\n'
                         '#define SHENG_GMU_COMMAND_DB_BYTES ' + str(db_bytes) + 'u\n')

    report = dict(linux_revision=pins['linux']['commit'], chip_id=hex(CHIP_ID),
                  command_db_base=hex(db_base), command_db_bytes=db_bytes,
                  opps=dict(gpu=gpu, gmu=gmu), bandwidths_kbps=bandwidths, bcms=policies,
                  generated_header_sha256=sha(header), command_db_header_sha256=sha(db_header),
                  actual_command_db_available=False, hardware_ready=False)
    (out / 'houji-gmu-votes-report.json').write_text(json.dumps(report, indent=2) + '\n')
    print('PASS: %d GPU OPPs, %d GMU OPPs, %d bandwidths, A750 BCM policy, cmd-db %#x/%d'
          % (len(gpu), len(gmu), len(bandwidths), db_base, db_bytes))
    return out, report


if __name__ == '__main__':
    prepare()
