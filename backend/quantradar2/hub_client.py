"""Point-in-time research facade independent of the legacy trading engine.

Local by default. Only sync() with source=qmt_online and sync_reference()
use the existing loopback read-only service. No automatic online fallback.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .hub_sources import (Missing, NOTES, digest, fetch, iso, jq_symbol, online_bars, period,
                          provider, symbol_of, verify_calendar)
from .hub_store import BarStore
from .hub_history import History, universe_at
from .runtime import Runtime, DEFAULT_QMT_ROOT


def _save_reference(folder, data):
    """Publish an immutable, content-addressed observation without replacing other snapshots."""
    folder.mkdir(exist_ok=True, parents=True)
    key = digest(data)
    target = folder / (key + '.json')
    if target.exists():
        if digest(json.loads(target.read_text('utf-8'))) != key:
            raise ValueError('历史快照损坏，请核验后再继续。')
        return key
    with tempfile.NamedTemporaryFile(dir=folder, mode='w', encoding='utf8', delete=False) as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, sort_keys=True)
    os.replace(f.name, target)
    return key


def _reference(folder, start, end, key=None):
    import re
    if key is not None and (not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key)):
        raise ValueError('快照标识无效。')
    paths = [folder / (key+'.json')] if key else sorted(
        folder.glob('*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    for file in paths:
        if not file.is_file():
            continue
        data = json.loads(file.read_text('utf8'))
        if digest(data) != file.stem:
            raise ValueError('本地快照校验失败，禁止自动回源。')
        if data['start'] <= start <= end <= data['end']:
            return data
    raise Missing('没有覆盖完整区间的本地参考快照，请先显式同步。')


class ResearchData:
    """Use a separately supplied runtime to keep experimental stores isolated."""

    def __init__(self, runtime=None, *, qmt_root=None):
        self.runtime = runtime or Runtime.from_env()
        self.root = Path(self.runtime.root) / 'data-hub'
        self.root.mkdir(parents=True, exist_ok=True)
        self.store = BarStore(self.root/'bars.sqlite3')
        self.qmt = Path(qmt_root or os.environ.get('QUANTRADAR2_QMT_ROOT', DEFAULT_QMT_ROOT))
        self.history = History(self.qmt)
        self.roots = (self.qmt/'datadir', self.qmt/'userdata_mini'/'datadir')

    def sync(self, symbol, frequency, source, start, end):
        """Overlapping corrections are new revisions. Never clear data outside the interval."""
        code = symbol_of(symbol)
        rows = fetch(self.runtime, code, frequency, source, start, end, roots=self.roots)
        return self._record(code, frequency, source, rows)

    def _record(self, code, frequency, source, rows):
        return self.store.ingest(code, frequency, source, rows,
            fingerprint=digest(dict(symbol=code, source=source, frequency=frequency, fq='none', rows=rows)))

    def bars(self, symbol, frequency, source, start, end, *, stored=False, version=None):
        code = symbol_of(symbol)
        start,end = period(start, end, frequency)
        if source not in NOTES:
            raise ValueError('未知数据源。')
        notes = [NOTES[source]]
        if frequency == 'minute':
            notes.append('分钟线保留源记录。文件可能多出 09:30，服务可能从 09:31 开始，成交额倍率也可能不同于日线。')
        if stored or source == 'hithink':
            versions = self.store.versions(code, frequency, source)
            if not versions:
                raise Missing('本地没有该来源的入库记录，请先更新或导入授权副本。')
            chosen = versions[-1]['version'] if version is None else version
            rows = self.store.history(code, frequency, source, start, end, version=chosen)
            version = chosen
            notes.append(f'读取本地版本 {version}。输入区间为筛选范围，未覆盖的日期不会补零。')
        else:
            if version is not None:
                raise ValueError('查看版本必须选用入库数据。')
            rows = fetch(self.runtime, code, frequency, source, start, end, roots=self.roots)
        if not rows:
            raise Missing('所选日期在该版本中没有记录。')
        notes.append(f"实际覆盖 {rows[0]['date']} 至 {rows[-1]['date']}。缺少记录不等于停牌。")
        return dict(symbol=code, frequency=frequency, source=source, version=version, rows=rows,
                    count=len(rows), notes=notes)

    def get_price(self, security, start_date, end_date, *, source='qmt_file', frequency='daily',
                  version=None, fields=None, fq='none'):
        """JQ-style date selection, raw prices only. No implicit forward adjustment."""
        import pandas as pd
        if fq != 'none':
            raise ValueError('本数据仓仅保存原始行情，不会用未核实的复权价代替。')
        batch = self.bars(security,frequency,source,start_date,end_date,stored=True,version=version)
        frame = pd.DataFrame(batch['rows'])
        frame.index = pd.DatetimeIndex(frame['date' if frequency=='daily' else 'time'], name='time')
        available = ['open','high','low','close','volume','amount']
        if fields is not None and (not isinstance(fields,(tuple,list)) or not fields or
                                  not set(fields).issubset(available)):
            raise ValueError('查询包含尚未支持的字段，成交额字段为原始 amount。')
        frame = frame[list(fields or available)]
        frame.attrs.update({key:batch[key] for key in ('source','version','symbol','notes')})
        return frame

    def sync_reference(self, start, end, symbols=()):
        """Explicit point-in-time calendar and corporate-action capture. No inferred dates."""
        start,end = period(start,end)
        codes = sorted({symbol_of(c) for c in symbols})
        if any(c.endswith('.BJ') for c in codes):
            raise Missing('权益事件只读服务仅在沪深市场核验过。')
        with provider(self.runtime) as p:
            calendar = [iso(str(x)[:10]) for x in p.get_trade_days(start_date=start, end_date=end)]
            if not calendar or calendar != sorted(set(calendar)) or calendar[0]<start or calendar[-1]>end:
                raise Missing('交易日历缺失或异常。')
            evidence = verify_calendar(calendar, start, end, self.roots)
            all_actions = {}
            for code in codes:
                # QMT can return events=[] even for a nonexistent ticker. Require
                # separate evidence that the service recognizes it in this window.
                try:
                    quotes = online_bars(p, code, start, end, 'daily')
                except Exception:
                    raise Missing(f'{code} 在服务端缺少可核验的日线，不能确认权益事件。') from None
                if not quotes or not {q['date'] for q in quotes}.issubset(calendar):
                    raise Missing(f'{code} 的日线与交易日历不符，未保存参考快照。')
                # The compatibility wrapper collapses a missing field to an empty list.
                response = p._connection.request('data.get_split_dividend', {
                    'security': jq_symbol(code), 'start': start, 'end': end})
                if not isinstance(response, dict) or response.get('error'):
                    raise Missing('权益事件查询未取得完整回执。')
                data = response.get('events')
                if not isinstance(data,list):
                    raise Missing('无法核验权益事件。')
                actions = []
                for event in data:
                    if not isinstance(event, dict) or 'date' not in event:
                        raise Missing('权益事件缺少可核验的日期。')
                    record = json.loads(json.dumps(event, default=str, allow_nan=False))
                    if symbol_of(record.get('security')) != code:
                        raise Missing('权益事件与所查询的证券不一致。')
                    d = iso(str(record['date'])[:10])
                    if not start <= d <= end or d not in calendar:
                        raise Missing('服务返回的权益事件越界。')
                    actions.append({**record,'date':d})
                all_actions[code] = actions
        obs = dict(start=start, end=end, source='qmt_online', **evidence)
        keys = {'calendar':_save_reference(self.root/'calendar', dict(**obs, days=calendar))}
        for code, events in all_actions.items():
            keys[code] = _save_reference(self.root/'events'/code, dict(**obs, symbol=code, events=events))
        return keys

    def get_trade_days(self, start_date, end_date, *, snapshot=None):
        a,b = period(start_date,end_date)
        data = _reference(self.root/'calendar',a,b,snapshot)
        if data.get('benchmark') != '000300.SH' or data.get('calendar_sha256') != digest(data['days']):
            raise Missing('旧日历未经本机独立行情核对，请重新同步。')
        days = [x for x in data['days'] if a <= x <= b]
        if not days:
            raise Missing('该区间没有核实到交易日。')
        return days

    def get_split_dividend(self, security, start_date, end_date, *, snapshot=None):
        a,b = period(start_date,end_date)
        symbol = symbol_of(security)
        data = _reference(self.root/'events'/symbol,a,b,snapshot)
        if data.get('benchmark') != '000300.SH' or not data.get('calendar_sha256'):
            raise Missing('旧回执未经交易日历核对，请重新同步。')
        if data['symbol'] != symbol:
            raise Missing('权益快照标的不一致。')
        return [x for x in data['events'] if a <= x['date'] <= b]

    def get_index_stocks(self, index_symbol, date):
        day, _ = period(date, date, closed=True)
        return [jq_symbol(s) for s in self.history.index_members(symbol_of(index_symbol), day)]

    def get_fundamentals(self, security, date, table=7002):
        day, _ = period(date, date, closed=True)
        return self.history.fundamentals(symbol_of(security),day,table)

    def import_universe(self, manifest):
        """An explicit historical master, never an inference from today's files."""
        if not isinstance(manifest,dict) or not isinstance(manifest.get('evidence'),str) or not manifest['evidence'].strip():
            raise ValueError('请提供含已退市品种的证券清单及可复查的来源说明。')
        if manifest.get('complete') is not True or manifest.get('includes_delisted') is not True:
            raise ValueError('不接受当前存续名单替代历史全市场。')
        a,b = iso(manifest['coverage_start']), iso(manifest['coverage_end'])
        kind = manifest['kind']
        if kind not in ('stock','etf') or a>b or not manifest.get('records'):
            raise ValueError('清单范围无效。')
        if any(r['kind'] != kind for r in manifest['records']):
            raise ValueError('证券池类别不符。')
        universe_at(manifest['records'], b, kind, coverage_start=a,coverage_end=b,complete=True)
        return _save_reference(self.root/'universe'/kind,dict(manifest,start=a,end=b))

    def get_all_securities(self, types, date, *, snapshot=None):
        if types not in ('stock','etf'):
            raise ValueError('请选择 stock 或 etf。')
        d, _ = period(date, date)
        m = _reference(self.root/'universe'/types,d,d,snapshot)
        result = universe_at(m['records'], d, types, coverage_start=m['start'],
                             coverage_end=m['end'], complete=m['complete'] is True and m['includes_delisted'] is True)
        return [jq_symbol(x) for x in result]

    def import_industry(self, security, records, *, evidence, through):
        """A complete, dated history for one symbol and one classification scheme."""
        code = symbol_of(security)
        end = iso(through)
        if not isinstance(evidence, str) or not evidence.strip() or not records:
            raise ValueError('缺少历史行业记录或来源凭证。')
        result = []
        for row in records:
            effective, announced = iso(row['effective']), iso(row['announced'])
            name = row['industry']
            if not isinstance(name, str) or not name.strip() or max(effective, announced) > end:
                raise ValueError('行业或生效、公告日期无效。')
            if result and result[-1]['effective'] >= effective:
                raise ValueError('行业生效日必须严格递增。')
            result.append(dict(industry=name, effective=effective, announced=announced))
        return _save_reference(self.root/'industry'/code, dict(symbol=code, records=result,
                               start=result[0]['effective'], end=end, evidence=evidence))

    def get_industry(self, security, date, *, snapshot=None):
        code = symbol_of(security)
        d, _ = period(date, date)
        data = _reference(self.root/'industry'/code, d, d, snapshot)
        row = next((x for x in reversed(data['records']) if x['effective'] <= d), None)
        if data['symbol'] != code or not row or row['announced'] >= d:
            raise Missing('历史行业生效或公告日尚未核实。不能用当前行业填充过去。')
        return dict(**row, evidence=data['evidence'])
