"""Read-only historical queries over QMT files and externally attested listings."""

from collections import Counter
from collections.abc import Mapping
import csv
from datetime import date, datetime
import hashlib
from io import StringIO
from math import isfinite
from pathlib import Path
import re
from struct import unpack_from
from sys import float_info

from . import qmt_files
from .qmt_history import SYMBOL, IndexHistory, StHistory


# Fixed record size, timestamp header offset and parser row kind for the pinned reader.
_FINANCE_LAYOUTS = {
    7001: (1264, 0, 'report'),
    7002: (664, 8, 'report'),
    7003: (920, 8, 'report'),
    7004: (56, 0, 'capital'),
    7008: (344, 0, 'ratios'),
}
_CAPITAL_FIELDS = ('total_share', 'flow_share', 'restricted', 'free_float_share')
_KINDS = ('stock', 'etf')
_REVISION_WARNING = 'The current QMT files do not guarantee historical revision coverage.'


def _day(value, label: str) -> date:
    if isinstance(value, str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f'Invalid {label}: expected YYYY-MM-DD, got {value!r}')


def _symbol(value) -> str:
    if not isinstance(value, str) or not value.isascii() or not SYMBOL.fullmatch(value):
        raise ValueError(f'Invalid QMT symbol: {value!r}')
    return value


def _signature(path: Path) -> tuple:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _snapshot(path: Path) -> bytes:
    try:
        before = _signature(path)
        raw = path.read_bytes()
        after = _signature(path)
    except OSError as error:
        raise ValueError(f'Cannot read QMT history file {path}: {error}') from error
    if before != after or len(raw) != after[2]:
        raise ValueError(f'QMT history file changed during read: {path}')
    return raw


def _raw_day(timestamp: int, label: str) -> date:
    # The reader substitutes the report date when an announcement timestamp is invalid.
    # Validate the original header before using any row as point-in-time evidence.
    if not 631_152_000_000 <= timestamp <= 2_524_608_000_000:
        raise ValueError(f'Missing or invalid QMT {label}')
    return datetime.fromtimestamp(timestamp / 1000, qmt_files.CHINA).date()


def _number(value):
    if type(value) is int or (type(value) is float and isfinite(value)):
        return value
    return None


def _fields(data: dict, table: int, raw: bytes, start: int) -> dict:
    if table == 7004:
        slots = unpack_from('<4d', raw, start + 16)
        # The native capital parser fills absent f64 values with zero.
        return {
            name: _number(data.get(name)) if isfinite(slot) and slot != float_info.max else None
            for name, slot in zip(_CAPITAL_FIELDS, slots)
        }
    return _report_fields(data, table)


def _report_fields(data: dict, table: int) -> dict:
    names, values = data.get('column_names'), data.get('values')
    if (not isinstance(names, list) or not isinstance(values, list)
            or len(names) != len(values) or any(not isinstance(name, str) or not name for name in names)):
        raise ValueError('Invalid QMT financial column mapping')

    # These two slots follow the dynamic adapter's 344-byte ratio mapping.
    aliases = {}
    if table == 7008:
        if len(values) != 41:
            raise ValueError('Unsupported QMT 7008 schema')
        aliases = {39: 'inc_net_profit', 40: 'adjusted_net_profit'}

    counts = Counter(aliases.get(i, name) for i, name in enumerate(names))
    fields = {}
    for i, (name, value) in enumerate(zip(names, values)):
        key = aliases.get(i, f'{name}__{i}' if counts[name] > 1 else name)
        if key in fields:
            raise ValueError(f'Conflicting QMT financial field name: {key}')
        fields[key] = _number(value)
    return fields


class History:
    """Read history from a QMT installation root without updating the source files."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._csv_cache = {}

    def _transitions(self, table: int, index: str | None = None):
        path = self.root / 'data' / f'SH_XXXXXX_{table}_86400000.csv'
        raw = _snapshot(path)
        digest = hashlib.sha256(raw).digest()
        cached_digest, views = self._csv_cache.get(table, (None, {}))
        if cached_digest != digest:
            views = {}
            self._csv_cache[table] = digest, views
        if index not in views:
            try:
                rows = csv.reader(StringIO(raw.decode('gb18030'), newline=''), strict=True)
                views[index] = StHistory(rows) if index is None else IndexHistory(rows, index)
            except (UnicodeError, csv.Error) as error:
                raise ValueError(f'Invalid QMT transition file {path}: {error}') from error
        return views[index]

    def index_members(self, index: str, as_of: str) -> list[str]:
        """Return members after applying transitions effective on the query day."""
        index = _symbol(index)
        day = _day(as_of, 'as_of')
        return [_symbol(member) for member in self._transitions(2012, index).members(day)]

    def st_status(self, symbol: str, as_of: str) -> str:
        """Return the recorded ST state, or '' in the absence of an active event."""
        symbol = _symbol(symbol)
        day = _day(as_of, 'as_of')
        return self._transitions(2011).status(symbol, day)

    def fundamentals(self, symbol: str, as_of: str, table: int = 7002) -> dict:
        """Select the newest visible period and its newest visible version."""
        code, market = _symbol(symbol).split('.')
        cutoff = _day(as_of, 'as_of')
        if type(table) is not int or table not in _FINANCE_LAYOUTS:
            raise ValueError(f'Unsupported QMT financial table: {table!r}')

        path = self.root / 'datadir' / 'Finance' / market / '86400' / f'{code}_{table}.DAT'
        raw = _snapshot(path)
        stride, offset, kind = _FINANCE_LAYOUTS[table]
        if not raw or len(raw) % stride:
            raise ValueError(f'Empty or unsupported QMT financial layout: {path}')
        try:
            rows = qmt_files.read_file(path, 'finance')
        except (OSError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f'Cannot read QMT financial data {path}: {error}') from error
        if _snapshot(path) != raw:
            raise ValueError(f'QMT financial file changed during parse: {path}')
        if not isinstance(rows, list) or len(rows) != len(raw) // stride:
            raise ValueError(f'Incomplete QMT financial records: {path}')

        visible = {}
        for i, row in enumerate(rows):
            start = i * stride
            report, announce = unpack_from('<2q', raw, start + offset)
            period = _raw_day(report, 'report date')
            published = _raw_day(announce, 'announcement date')
            if (not isinstance(row, dict) or row.get('file_type') != table
                    or str(row.get('report_date'))[:10] != period.isoformat()
                    or str(row.get('announce_date'))[:10] != published.isoformat()
                    or not isinstance(row.get('data'), dict) or row['data'].get('kind') != kind):
                raise ValueError(f'QMT financial record disagrees with file layout: {path}')
            if not period <= published < cutoff:
                continue
            # Current 7008 downloads can repeat the period end in the announcement slot.
            if table == 7008 and period == published:
                raise ValueError(f'Unverified QMT 7008 announcement date for {symbol} {period}')
            key = (period, published)
            fields = _fields(row['data'], table, raw, start)
            if key in visible and visible[key] != fields:
                raise ValueError(f'Conflicting QMT financial versions for {symbol} {period} on {published}')
            visible[key] = fields

        if not visible:
            raise ValueError(f'No visible QMT financial records for {symbol} table {table} before {as_of}')
        period, published = max(visible)
        fields = visible[period, published]
        if all(value is None for value in fields.values()):
            raise ValueError(f'No usable QMT financial fields for {symbol} table {table} on {period}')
        return {
            'symbol': symbol,
            'table': table,
            'report_date': period.isoformat(),
            'announce_date': published.isoformat(),
            'fields': fields,
            'fingerprint': hashlib.sha256(raw).hexdigest(),
            'warning': _REVISION_WARNING,
        }


def universe_at(records: list[dict], as_of: str, kind: str, *,
                coverage_start: str, coverage_end: str, complete: bool) -> list[str]:
    """Select from a caller-attested inventory of listings and delistings.

    The caller's proof must cover the whole interval, including delisted securities.
    Coverage bounds and listings are inclusive. Delistings are exclusive.
    """
    if complete is not True:
        raise ValueError('Historical universe requires proof of complete listing and delisting coverage')
    if kind not in _KINDS or not isinstance(records, list):
        raise ValueError('Expected a stock or etf universe and a list of listing records')
    day = _day(as_of, 'as_of')
    start = _day(coverage_start, 'coverage_start')
    end = _day(coverage_end, 'coverage_end')
    if not start <= day <= end:
        raise ValueError('Requested date is outside historical universe coverage')

    listings = {}
    for record in records:
        if (not isinstance(record, Mapping) or record.get('kind') not in _KINDS
                or 'delisted' not in record):
            raise ValueError('Invalid or incomplete historical listing record')
        symbol = _symbol(record.get('symbol'))
        listed = _day(record.get('listed'), 'listed')
        delisted = None if record['delisted'] is None else _day(record['delisted'], 'delisted')
        if delisted is not None and delisted <= listed:
            raise ValueError(f'Delisting must follow listing for {symbol}')
        entry = (record['kind'], listed, delisted)
        if symbol in listings and listings[symbol] != entry:
            raise ValueError(f'Conflicting historical listing records for {symbol}')
        listings[symbol] = entry

    return sorted(symbol for symbol, (asset_kind, listed, delisted) in listings.items()
                  if asset_kind == kind and listed <= day and (delisted is None or day < delisted))
