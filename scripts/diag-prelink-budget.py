#!/usr/bin/env python3
"""Instrument the fileset layout with a __DATA_CONST budget report (build-time only).

Why: `emit_prelink.py` aborted with "Native __DATA_CONST overlaps a retained
segment" and reported no sizes, so the amount to reclaim was unknown. This
script edits the XnuPrelink kit that the prelink step actually imports (the
framework copy under UniXNU-official/kits/XnuPrelink, plus the tree copy when it
is a real file) and inserts a read-only report in `Layout.__init__` immediately
before `self.validate()`.

The report prints, on both passing and failing runs:
  * the __DATA_CONST root window and the first retained kext segment inside it,
  * the native __DATA_CONST / __LASTDATA_CONST placement and the byte excess,
  * the native __DATA_CONST sections by size, so it is visible which section
    (const tables, __got, ...) would have to move.

It changes no placement and no emitted image. Safe to run repeatedly.
"""
import sys
from pathlib import Path

MARK = '# unixnu-diag-data-const'

OLD = """        self.size = self.cursor
        self.validate()
"""

NEW = """        self.size = self.cursor
        # unixnu-diag-data-const
        try:
            _root = self.roots['__DATA_CONST']
            _base, _limit = _root['va'], _root['va'] + _root['size']
            _rows = sorted(r for r in self.occupied if r[0] < _limit and r[1] > _base)
            _const_at = self.placements['__DATA_CONST']
            _const_end = _const_at + self.segment('__DATA_CONST')['size']
            _last_at = self.placements['__LASTDATA_CONST']
            _last_end = _last_at + self.span('__LASTDATA_CONST')
            print('DIAG root begin=%#x size=%#x end=%#x rows=%d' % (_base, _root['size'], _limit, len(_rows)), flush=True)
            print('DIAG native const at=%#x size=%#x end=%#x last_at=%#x last_end=%#x' % (
                _const_at, self.segment('__DATA_CONST')['size'], _const_end, _last_at, _last_end), flush=True)
            if _rows:
                _b = _rows[0]
                print('DIAG first retained begin=%#x end=%#x' % (_b[0], _b[1]), flush=True)
                print('DIAG free_run=%#x const_excess=%#x last_excess=%#x' % (
                    _b[0] - _base, _const_end - _b[0], _last_end - _b[0]), flush=True)
                _cursor, _holes = _base, []
                for _begin, _end in _rows:
                    if _begin > _cursor:
                        _holes.append((_cursor, _begin))
                    _cursor = max(_cursor, _end)
                if _cursor < _limit:
                    _holes.append((_cursor, _limit))
                _holes.sort(key=lambda h: h[0] - h[1])
                for _h in _holes[:3]:
                    print('DIAG hole begin=%#x end=%#x bytes=%#x' % (_h[0], _h[1], _h[1] - _h[0]), flush=True)
            else:
                print('DIAG no retained segment inside the __DATA_CONST root', flush=True)
            _sects = sorted((s for s in getattr(self.native, 'sections', [])
                             if s.get('segment') == '__DATA_CONST' and s.get('size')),
                            key=lambda s: -s['size'])
            for _s in _sects[:8]:
                print('DIAG section %-24s size=%#x' % (_s.get('name'), _s['size']), flush=True)
        except Exception as _error:
            print('DIAG report failed: %r' % (_error,), flush=True)
        self.validate()
"""


def candidates(tree: Path):
    seen, out = set(), []
    roots = [tree] + list(tree.parents)
    for root in roots:
        path = root / 'kits' / 'XnuPrelink' / 'fileset_layout.py'
        if path.is_file():
            real = path.resolve()
            if real not in seen:
                seen.add(real)
                out.append(path)
    return out


def patch(path: Path) -> str:
    text = path.read_text(encoding='utf-8')
    if MARK in text:
        return 'already patched'
    if OLD not in text:
        return 'anchor missing'
    path.write_text(text.replace(OLD, NEW, 1), encoding='utf-8')
    return 'patched'


def main():
    tree = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
    found = candidates(tree)
    if not found:
        raise SystemExit(f'diag-prelink-budget: no fileset_layout.py above {tree}')
    for path in found:
        print(f'diag-prelink-budget: {path}: {patch(path)}', flush=True)


if __name__ == '__main__':
    main()
