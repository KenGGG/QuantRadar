"""Use verified big-QMT trading calendars already saved by this installation."""
from datetime import date, timedelta
import json
from pathlib import Path

from .hub_sources import digest
from .prepared import load_snapshot


def archived_calendar(cache_root, hub_calendar, start, end):
    """Join complete, overlapping observations and reject contradictory days."""
    choices = []
    for path in sorted(Path(cache_root).glob('*/dataset-manifest.json')):
        info = json.loads(path.read_bytes()).get('identity', {})
        if '000300.XSHG' not in info.get('securities', []):
            continue
        if info.get('start') and info.get('end') and info['end'] >= start and info['start'] <= end:
            choices.append((info['start'], info['end'], 'prepared', path))
    for path in sorted(Path(hub_calendar).glob('*.json')):
        data = json.loads(path.read_bytes())
        if data.get('source') == 'qmt_online' and data.get('benchmark') == '000300.SH':
            choices.append((data['start'], data['end'], 'hub', path))
    cursor, days, evidence = start, [], []
    while cursor <= end:
        candidates = [row for row in choices if row[0] <= cursor <= row[1]]
        if not candidates:
            return None
        lower, upper, kind, path = max(candidates, key=lambda row: row[1])
        if kind == 'prepared':
            data, meta = load_snapshot(path.parent)
            observed, checksum = data['calendar'], meta['sha256']
            if data['run_start'] != lower or data['run_end'] != upper:
                raise ValueError('Inconsistent QMT prepared calendar interval')
        else:
            data = json.loads(path.read_bytes())
            observed, checksum = data['days'], digest(data)
            if checksum != path.stem or data['calendar_sha256'] != digest(observed):
                raise ValueError('Corrupt QMT calendar receipt')
        if not observed or observed != sorted(set(observed)):
            raise ValueError('Invalid archived QMT calendar')
        overlap = [d for d in observed if max(lower, start) <= d < cursor]
        if overlap != [d for d in days if d >= lower]:
            raise ValueError('Conflicting QMT calendar receipts')
        days.extend(d for d in observed if cursor <= d <= min(upper, end))
        evidence.append(dict(source=kind, file=str(path.resolve()), sha256=checksum, start=lower, end=upper))
        cursor = (date.fromisoformat(upper) + timedelta(days=1)).isoformat()
    return days, evidence
