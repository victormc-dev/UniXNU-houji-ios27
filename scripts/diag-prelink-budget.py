#!/usr/bin/env python3
"""Instrument the fileset layout with a __DATA_CONST budget report (build-time only).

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
            _root = self.roots['__DATA_CONST']
            _base, _limit = _root['va'], _root['va'] + _root['size']
            _rows = sorted(r for r in self.occupied if r[0] < _limit and r[1] > _base)
            _const_at = self.placements['__DATA_CONST']
            _const_size = self.segment('__DATA_CONST')['size']
            _const_end = _const_at + _const_size
            _last_at = self.placements['__LASTDATA_CONST']
            _last_end = _last_at + self.span('__LASTDATA_CONST')
            _lines.append('root begin=%#x size=%#x end=%#x rows=%d' % (_base, _root['size'], _limit, len(_rows)))
            _lines.append('native const at=%#x size=%#x end=%#x last_at=%#x last_end=%#x' % (
                _const_at, _const_size, _const_end, _last_at, _last_end))
            _lines.append('roots ' + ' '.join('%s=%#x' % (_k, _v['size']) for _k, _v in sorted(self.roots.items())))
            _owned = []
            for _name, _entry in self.cache.entries.items():
                if _name == 'com.apple.kernel':
                    continue
                for _seg in Image(self.cache.data, _entry[1]).segments:
                    if _seg['size'] and _seg['name'] != '__LINKEDIT':
                        _owned.append((_seg['va'], _seg['va'] + _seg['size'], _name, _seg['name']))
            _named = [o for o in _owned if o[0] < _limit and o[1] > _base]
            _named.sort()
            for _r in _named[:10]:
                _lines.append('contact begin=%#x end=%#x len=%#x const_shares=%#x last_shares=%#x owner=%s seg=%s' % (
                    _r[0], _r[1], _r[1] - _r[0],
                    max(0, min(_const_end, _r[1]) - max(_const_at, _r[0])),
                    max(0, min(_last_end, _r[1]) - max(_last_at, _r[0])), _r[2], _r[3]))
            if self.retained_code:
                _rc = self.retained_code[0]
                _lines.append('first_retained_code begin=%#x owner=%s' % (_rc[0], _rc[2]))
            if _rows:
                _stop = max(_base, _rows[0][0]) if _rows[0][0] > _base else _rows[0][1]
                _lines.append('free_run=%#x const_excess=%#x last_excess=%#x' % (
                    _stop - _base, _const_end - _stop, _last_end - _stop))
            _cursor, _holes = _base, []
            for _b, _e in _rows:
                if _b > _cursor:
                    _holes.append((_cursor, _b))
                _cursor = max(_cursor, _e)
            if _cursor < _limit:
                _holes.append((_cursor, _limit))
            _holes.sort(key=lambda h: h[0] - h[1])
            for _h in _holes[:3]:
                _lines.append('hole begin=%#x end=%#x bytes=%#x' % (_h[0], _h[1], _h[1] - _h[0]))
            _sects = sorted((s for s in getattr(self.native, 'sections', [])
                             if s.get('segment') == '__DATA_CONST' and s.get('size')),
                            key=lambda s: -s['size'])
            for _s in _sects[:8]:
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
