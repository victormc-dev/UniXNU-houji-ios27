#!/usr/bin/env python3
"""Instrument the fileset layout with a segment budget report (build-time only).

`emit_prelink.py` aborts with "Native __DATA_CONST overlaps a retained segment"
and reports no sizes, so the amount to reclaim is unknown. This script edits the
XnuPrelink kit that the prelink step imports and inserts a read-only report in
`Layout.__init__`, immediately before `self.validate()`.

The report lists every retained segment that overlaps the __DATA_CONST root
window, including segments that begin before the root and straddle it (a plain
"first row" view hides those), the native __DATA_CONST / __LASTDATA_CONST
placement and the byte excess, the free runs in the root, and the native const
sections by size.

Output goes to stderr and to two files, because the leading lines of a
stdout-only report were missing from the 49803655319 step log:
  <tree>/logs/data-const-budget.log             (collected by the partial artifact)
  <workspace>/device/logs/data-const-budget.log (published as a release asset)

No placement is changed and no image bytes differ. Safe to run repeatedly.
"""
import sys
from pathlib import Path

MARK = '# unixnu-diag-data-const'

OLD = """        self.size = self.cursor
        self.validate()
"""

TEMPLATE = """        self.size = self.cursor
        # unixnu-diag-data-const
        try:
            import sys as _sys, pathlib as _pathlib
            _lines = []
            _lines.append('roots ' + ' '.join('%s=%#x' % (_k, _v['size']) for _k, _v in sorted(self.roots.items())))
            _owned = []
            for _name, _entry in self.cache.entries.items():
                if _name == 'com.apple.kernel':
                    continue
                for _seg in Image(self.cache.data, _entry[1]).segments:
                    if _seg['size'] and _seg['name'] != '__LINKEDIT':
                        _owned.append((_seg['va'], _seg['va'] + _seg['size'], _name, _seg['name']))
            _owned.sort()
            _kept = [r for r in _owned if closure is None or r[2] in closure]
            for _segname in ('__DATA', '__DATA_CONST'):
                _root = self.roots[_segname]
                _base, _limit = _root['va'], _root['va'] + _root['size']
                _at = self.placements.get(_segname)
                _size = self.segment(_segname)['size'] if _at is not None else 0
                _end = _at + _size if _at is not None else 0
                _span = []
                if _segname == '__DATA_CONST':
                    _last_at = self.placements['__LASTDATA_CONST']
                    _span.append(('__LASTDATA_CONST', _last_at, _last_at + self.span('__LASTDATA_CONST')))
                _rows = [r for r in _kept if r[0] < _limit and r[1] > _base]
                if _at is None:
                    _lines.append('%s root begin=%#x size=%#x end=%#x not-placed rows=%d' % (
                        _segname, _base, _root['size'], _limit, len(_rows)))
                else:
                    _lines.append('%s root begin=%#x size=%#x end=%#x at=%#x size=%#x end=%#x rows=%d' % (
                        _segname, _base, _root['size'], _limit, _at, _size, _end, len(_rows)))
                for _r in _rows[:6]:
                    _lines.append('  %s contact begin=%#x end=%#x len=%#x owner=%s seg=%s shares=%#x' % (
                        _segname, _r[0], _r[1], _r[1] - _r[0], _r[2], _r[3],
                        max(0, min(_end, _r[1]) - max(_at, _r[0])) if _at is not None else 0))
                _stop = _limit
                if _rows:
                    _first = _rows[0]
                    _stop = _first[0] if _first[0] > _base else _first[1]
                if _at is not None:
                    _lines.append('  %s free_run=%#x native_excess=%#x' % (_segname, _stop - _base, _end - _stop))
                for _xn, _xa, _xe in _span:
                    _lines.append('  %s at=%#x end=%#x excess=%#x' % (_xn, _xa, _xe, _xe - _stop))
                _cursor, _holes = _base, []
                for _r in _rows:
                    if _r[0] > _cursor:
                        _holes.append((_cursor, _r[0]))
                    _cursor = max(_cursor, _r[1])
                if _cursor < _limit:
                    _holes.append((_cursor, _limit))
                _holes.sort(key=lambda h: h[0] - h[1])
                for _h in _holes[:3]:
                    _lines.append('  %s hole begin=%#x end=%#x bytes=%#x' % (
                        _segname, _h[0], _h[1], _h[1] - _h[0]))
            _sects = sorted((s for s in getattr(self.native, 'sections', [])
                             if s.get('segment') == '__DATA_CONST' and s.get('size')),
                            key=lambda s: -s['size'])
            for _s in _sects[:10]:
                _lines.append('section %-24s size=%#x' % (_s.get('name'), _s['size']))
            for _line in _lines:
                print('DIAG ' + _line, file=_sys.stderr, flush=True)
            for _path in __DIAG_PATHS__:
                try:
                    _p = _pathlib.Path(_path)
                    _p.parent.mkdir(parents=True, exist_ok=True)
                    _p.write_text('\\n'.join(_lines) + '\\n', encoding='utf-8')
                except Exception:
                    pass
        except Exception as _error:
            print('DIAG report failed: %r' % (_error,), file=_sys.stderr, flush=True)
        self.validate()
"""


def ancestors(path: Path):
    return [path] + list(path.parents)


def candidates(tree: Path):
    seen, out = set(), []
    for root in ancestors(tree):
        path = root / 'kits' / 'XnuPrelink' / 'fileset_layout.py'
        if path.is_file():
            real = path.resolve()
            if real not in seen:
                seen.add(real)
                out.append(path)
    return out


def workspace(tree: Path):
    for root in ancestors(tree):
        device = root / 'device'
        if (device / '.git').exists():
            return root, device
    return None, None


def report_paths(tree: Path):
    paths = [(tree / 'logs' / 'data-const-budget.log').as_posix()]
    root, device = workspace(tree)
    if device is not None:
        paths.append((device / 'logs' / 'data-const-budget.log').as_posix())
    return paths


def patch(path: Path, body: str) -> str:
    text = path.read_text(encoding='utf-8')
    if MARK in text:
        return 'already patched'
    if OLD not in text:
        return 'anchor missing'
    path.write_text(text.replace(OLD, body, 1), encoding='utf-8')
    return 'patched'


MEASURE = r"""
import subprocess, sys, pathlib
ARCHIVES = [
    ('adreno740', 'adreno740/libAdreno740.a'),
    ('houji-gpu', 'houji-gpu/libHoujiGpu.a'),
    ('sheng-source-storage', 'sheng-source-storage/libShengSourceStorage.a'),
    ('legacy-display', 'native-legacy-display/libNativeLegacyDisplay.late.a'),
    ('ram-block', 'ram-block/libRamBlock.a'),
    ('apple-keystore-state', 'apple-keystore-state/libAppleKeyStoreState.a'),
]
BUILD = pathlib.Path('build')
rows, raw = [], []
for label, relative in ARCHIVES:
    path = BUILD / relative
    if not path.is_file():
        raw.append('%s: %s missing' % (label, path))
        continue
    try:
        out = subprocess.run(['xcrun', 'size', '-m', str(path)], capture_output=True, text=True, check=True).stdout
    except Exception as error:
        raw.append('%s: size failed %r' % (label, error))
        continue
    member, total = None, 0
    for line in out.splitlines():
        text = line.strip()
        if text.endswith('):') or (text.endswith(':') and 'Segment' not in text):
            member = text
        elif text.startswith('Segment __DATA_CONST:'):
            try:
                value = int(text.split(':')[1])
            except ValueError:
                continue
            total += value
            if value:
                rows.append((value, label, member or '?', text))
    raw.append('%s total __DATA_CONST = %d (0x%x)' % (label, total, total))
rows.sort(reverse=True)
report = ['== archive totals'] + raw + ['', '== largest __DATA_CONST members'] 
report += ['%10d %s %s' % (size, label, member) for size, label, member, _ in rows[:25]]
text = '\n'.join(report) + '\n'
print(text, file=sys.stderr, flush=True)
for target in __DIAG_PATHS__:
    try:
        target = pathlib.Path(target).with_name('const-by-object.log')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
    except Exception as error:
        print('const-by-object write failed: %r' % (error,), file=sys.stderr, flush=True)
"""


def main():
    tree = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
    found = candidates(tree)
    if not found:
        raise SystemExit(f'diag-prelink-budget: no fileset_layout.py above {tree}')
    paths = report_paths(tree)
    body = TEMPLATE.replace('__DIAG_PATHS__', repr(paths))
    print(f'diag-prelink-budget: report paths {paths}', flush=True)
    for path in found:
        print(f'diag-prelink-budget: {path}: {patch(path, body)}', flush=True)
    for target in map(Path, paths):
        target.parent.mkdir(parents=True, exist_ok=True)
    print('diag-prelink-budget: measuring archive __DATA_CONST footprints', flush=True)
    exec(compile(MEASURE, 'const-by-object', 'exec'), {'__DIAG_PATHS__': paths})


if __name__ == '__main__':
    main()
