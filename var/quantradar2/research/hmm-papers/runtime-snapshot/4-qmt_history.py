"""Point-in-time views of QMT's downloaded index and ST transition files.

These views do not grant eligibility to financials, prices or an entire backtest.
Effective dates are inclusive; state changes end the preceding state exclusively.
"""
from bisect import bisect_right
import csv
from datetime import date
import hashlib
from io import StringIO
from pathlib import Path
import re

SYMBOL = re.compile(r'\d{6}\.(?:SH|SZ|BJ)$')


def _day(value):
    text = str(value).replace('-', '')
    if len(text) != 8 or not text.isdigit():
        raise ValueError('Invalid historical date: ' + text)
    date(int(text[:4]), int(text[4:6]), int(text[6:]))
    return text


def _source(path):
    path = Path(path)
    before = path.stat()
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError('QMT history changed during read')
    return list(csv.reader(StringIO(raw.decode('gb18030')))), {
        'path': str(path.resolve()), 'sha256': hashlib.sha256(raw).hexdigest(),
        'bytes': len(raw), 'mtime_ns': after.st_mtime_ns,
    }


class IndexHistory:
    def __init__(self, rows, index):
        if not SYMBOL.fullmatch(index):
            raise ValueError('Invalid QMT index symbol')
        events = {}
        for row in rows:
            if not row or row[0] != index:
                continue
            if len(row) < 4 or not SYMBOL.fullmatch(row[1]) or row[3] not in {'1', '-1'}:
                raise ValueError('Invalid historical constituent transition')
            day, symbol, action = _day(row[2]), row[1], int(row[3])
            key = (day, symbol)
            if key in events:
                raise ValueError('Duplicate or conflicting constituent transition')
            events[key] = action
        if not events:
            raise ValueError('No historical transitions for ' + index)
        self.index = index
        self.events = [(day, symbol, events[day, symbol]) for day, symbol in sorted(events)]
        self.first_date = self.events[0][0]
        self.last_transition_date = self.events[-1][0]
        self._by_symbol = {}
        for day, symbol, action in self.events:
            self._by_symbol.setdefault(symbol, []).append((day, action))
        for series in self._by_symbol.values():
            if series[0][1] != 1 or any(a[1] == b[1] for a, b in zip(series, series[1:])):
                raise ValueError('Historical constituent baseline or transition sequence incomplete')

    @classmethod
    def from_file(cls, path, index):
        rows, source = _source(path)
        result = cls(rows, index)
        result.source = source
        return result

    def members(self, day):
        day = _day(day)
        if day < self.first_date:
            raise ValueError('Requested date precedes historical constituent coverage')
        members = []
        for symbol, series in self._by_symbol.items():
            i = bisect_right(series, (day, 2)) - 1
            if i >= 0 and series[i][1] == 1:
                members.append(symbol)
        return sorted(members)


class StHistory:
    def __init__(self, rows):
        self._by_symbol = {}
        for row in rows:
            if not row:
                continue
            if len(row) < 4 or not SYMBOL.fullmatch(row[0]) or row[3].strip() not in {'0', '1', '2', '3'}:
                raise ValueError('Invalid historical ST transition')
            self._by_symbol.setdefault(row[0], []).append((_day(row[2]), int(row[3].strip())))
        if not self._by_symbol:
            raise ValueError('Empty historical ST source')
        for series in self._by_symbol.values():
            series.sort()
            if len({day for day, _ in series}) != len(series):
                raise ValueError('Duplicate or conflicting ST transition')

    @classmethod
    def from_file(cls, path):
        rows, source = _source(path)
        result = cls(rows)
        result.source = source
        return result

    def status(self, symbol, day):
        if not SYMBOL.fullmatch(symbol):
            raise ValueError('Invalid QMT stock symbol')
        day = _day(day)
        series = self._by_symbol.get(symbol, [])
        i = bisect_right(series, (day, 4)) - 1
        return {0: '', 1: 'ST', 2: '*ST', 3: 'PT'}[series[i][1] if i >= 0 else 0]

    def is_st(self, symbol, day):
        return bool(self.status(symbol, day))
