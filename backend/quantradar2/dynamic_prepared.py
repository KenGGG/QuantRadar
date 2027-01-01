"""Frozen QMT historical-universe/financial data and explicit daily-open fills.

Preparation reads QMT files. Execution reads only the task snapshot, never QMT.
Missing issuer facts stay NaN so the strategy's own dropna rule remains intact.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

import numpy as np
import pandas as pd
from bullet_trade.data.providers.base import DataProvider

from .data_health import qmt_roots
from .fundamental_query import FIELDS as QUERY_FIELDS, Query
from .hub_history import _report_fields
from .prepared import OfflineConnection
from .qmt_files import StreamReader, executable, PARSER_REVISION
from .qmt_history import IndexHistory, StHistory
from . import qmt_quarterly
from .runtime import ROOT

CHINA = timezone(timedelta(hours=8))
MODEL = 'daily_open_approximation'
FEATURES = ['valuation.market_cap', 'valuation.pb_ratio', 'indicator.inc_return', 'indicator.ocf_to_revenue',
            'valuation.capitalization', 'indicator.adjusted_profit', 'indicator.roe',
            'income.operating_revenue', 'income.net_profit', 'income.np_parent_company_owners',
            'balance.equities_parent_company_owners', 'cash_flow.net_operate_cash_flow']
LIMITATIONS = [
    '股票范围按用户要求限定沪深A股，历史指数成分中的北交所证券在计算10%小市值池之前排除；原ETF资金规则保留。',
    '日线近似：盘中回调按当日开盘价观察和成交，日终按收盘价估值；不是09:35真实行情回测。',
    '财务字段按所需同报告期报表的公告日取数。同日冲突保留缺失，现金流使用勾稽后的经营净额，7008附表与已披露主表核对。QMT当前文件无法恢复所有历史修订版本。',
    '无K线日按不可交易处理、以前一有效收盘价估值；涨跌停按历史ST和板块规则估算，未建模逐笔流动性和IPO特殊限价。',
    '扣非ROE由扣非归母净利润及报告加权ROE推导；少量缺失加权分母时使用期初期末归母权益均值，筛选仍严格要求扣非ROE>0。',
]


def jq(code): return code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE').replace('.BJ', '.XBJE')
def qmt(code): return code.replace('.XSHG', '.SH').replace('.XSHE', '.SZ').replace('.XBJE', '.BJ')
def allowed_stock(code):
    code = qmt(code)
    return (code.endswith('.SH') and code.startswith('6')) or (code.endswith('.SZ') and code.startswith(('0','30')))
def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(8*1024*1024), b''): digest.update(chunk)
    return digest.hexdigest()
def dump(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def preparation_fingerprint():
    # Runtime-provider fixes must not require recalculating unchanged issuer
    # facts. Execution still fingerprints this entire module in runtime.py.
    return hashlib.sha256(Path(__file__).read_bytes().split(b'\nclass DynamicProvider',1)[0]).hexdigest()


def report_values(row):
    data = row['data']
    if data['kind'] == 'capital':
        return data
    table = row['file_type']
    fields = _report_fields(data, table)
    if table == 7003 and len(data['values']) == 111:
        # Keep the reader's mislabeled slot in the version comparison only.
        fields['investing_cash_inflow_slot_44'] = data['values'][44]
        _, fields['net_cash_flows_oper_act'] = qmt_quarterly.operating_cash(data['values'])
    return fields


def _report_features(visible, period):
    equity_field = 'tot_shrhldr_eqy_excl_min_int'
    balance = visible[7001].get(period) or {}
    income = visible[7002].get(period) or {}
    cashflow = visible[7003].get(period) or {}
    ratios = visible[7008].get(period) or {}
    equity = balance.get(equity_field, np.nan)
    revenue = income.get('revenue_inc', np.nan)
    parent = income.get('net_profit_excl_min_int_inc', np.nan)
    net = income.get('net_profit_incl_min_int_inc', np.nan)
    cash = cashflow.get('net_cash_flows_oper_act', np.nan)
    cash_ratio = 100 * cash / revenue if np.isfinite(revenue) and revenue != 0 else np.nan
    deducted = weighted = inc_return = np.nan
    # A 7008 period-end stamp is commonly a placeholder. Reconcile the
    # supplement with the primary filings that are already visible.
    ratio_parent = ratios.get('inc_net_profit', np.nan)
    ratio_cash = ratios.get('sales_cash_flow__23', np.nan)
    cash_aligned = not np.isfinite(ratio_cash) or qmt_quarterly._same(ratio_cash, cash)
    if balance and income and cash_aligned and qmt_quarterly._same(ratio_parent, parent):
        deducted = ratios.get('adjusted_net_profit', np.nan)
        weighted = ratios.get('equity_roe', np.nan)
        if np.isfinite(weighted) and weighted != 0 and ratio_parent != 0:
            inc_return = deducted * weighted / ratio_parent
        else:
            beginning = visible[7001].get(f'{int(period[:4]) - 1}-12-31') or {}
            denominator = (equity + beginning.get(equity_field, np.nan)) / 2
            if np.isfinite(denominator) and denominator != 0:
                inc_return = 100 * deducted / denominator
    return equity, inc_return, cash_ratio, deducted, weighted, revenue, net, parent, cash


def financial_series(tables, days, closes):
    """Close-of-day snapshots; production inputs have validated raw headers."""
    out = np.full((len(days), len(FEATURES)), np.nan)
    filings = []
    for table, rows in tables.items():
        for row in rows:
            period, announced = row['report_date'][:10], row['announce_date'][:10]
            if table != 7004 and announced < period:
                continue
            values = {key: qmt_quarterly._num(value) for key, value in report_values(row).items()}
            values = {key: value for key, value in values.items() if np.isfinite(value)}
            if table == 7004 and values.get('total_share', 0) <= 0:
                continue
            filings.append((max(period, announced), table, period, values))
    releases = list(qmt_quarterly.filing_releases(filings))
    visible = {table: {} for table in (7001, 7002, 7003, 7008)}
    cursor = 0
    latest_period = ''
    capital_period = ''
    capital = np.nan
    values = (np.nan,) * 9
    for i, day in enumerate(days):
        start = cursor
        while cursor < len(releases) and releases[cursor][0] <= day:
            _, table, period, version = releases[cursor]
            if table == 7004:
                # Visibility determines when we may use a notice. The most
                # recent effective date determines which capital is current.
                if period >= capital_period:
                    capital_period = period
                    capital = (version or {}).get('total_share', np.nan)
            else:
                visible[table][period] = version
                # Anchor the period to income. Earlier balance or cash releases
                # establish their own fields once the same income period is known.
                if table == 7002:
                    latest_period = max(latest_period, period)
            cursor += 1
        if cursor != start and latest_period:
            values = _report_features(visible, latest_period)
        equity, inc_return, ratio, deducted, weighted, revenue, net, parent, cash = values
        market_value = closes[i] * capital
        pb = market_value / equity if np.isfinite(equity) and equity != 0 else np.nan
        out[i] = [market_value/1e8, pb, inc_return, ratio, capital/1e4,
                  deducted, weighted, revenue, net, parent, equity, cash]
    return out


def _daily(rows, days, decimals):
    frame = pd.DataFrame(rows)
    if frame.empty: return None
    frame.index = pd.to_datetime(frame.timestamp_ms, unit='ms', utc=True).dt.tz_convert('Asia/Shanghai').dt.tz_localize(None).dt.normalize()
    if not frame.index.is_unique or not frame.index.is_monotonic_increasing: raise ValueError('Invalid daily row order')
    frame = frame.loc[:days[-1]]
    if frame.empty or not (frame['close'] > 0).any(): return None
    first = str(frame.index[0].date())
    wanted = pd.DatetimeIndex(days)
    frame = frame.reindex(frame.index.union(wanted))
    for c in ['open', 'high', 'low', 'close', 'file_pre_close']: frame[c] = frame[c].round(decimals)
    frame['close'] = frame['close'].where(frame['close'] > 0).ffill()
    active = frame['volume'].fillna(0) > 0
    for c in ['open', 'high', 'low']: frame[c] = frame[c].where(active, frame['close'])
    frame['volume'] = frame['volume'].fillna(0)*100
    frame['money'] = frame['amount'].fillna(0)*100
    frame['pre_close'] = frame['file_pre_close'].where(frame['file_pre_close'] > 0, frame['close'].shift())
    frame['paused'] = ~active
    frame = frame.loc[wanted]
    frame.index.name = 'date'
    return frame[['open', 'high', 'low', 'close', 'volume', 'money', 'paused', 'pre_close']], first


def _events(symbols, root, destination):
    """Read corporate actions from an isolated copy of the existing QMT DB."""
    source = root/'datadir/DividData'
    folder = ROOT/'var/kronos/dividend-snapshots'/('dynamic-'+str(time.time_ns()))
    folder.mkdir(parents=True, exist_ok=False)
    paths = [p for p in source.iterdir() if p.is_file() and p.name not in {'LOCK','LOG','LOG.old'}]
    identities = {p.name: (p.stat().st_size, p.stat().st_mtime_ns, sha(p)) for p in paths}
    for p in paths: shutil.copyfile(p, folder/p.name)
    if any(identities[p.name] != (p.stat().st_size, p.stat().st_mtime_ns, sha(p)) for p in paths):
        raise ValueError('QMT dividend DB changed during snapshot')
    response = subprocess.run([str(executable())], input=json.dumps({'operation':'dividend_snapshot',
        'path':str(folder), 'symbols':symbols}).encode(), capture_output=True, timeout=180,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    result = json.loads(response.stdout)
    if response.returncode or result.get('error'): raise ValueError('QMT dividend snapshot: '+str(result.get('error')))
    dump(destination/'corporate-actions.json', result)
    return {'source':str(source), 'files':identities, 'isolated_copy':str(folder)}


def prepare(request, plan, directory, cache_root, identity):
    if request.get('execution_model') != MODEL:
        raise ValueError('历史动态选股需明确选择日线开盘近似成交；当前未声明成交近似')
    root = qmt_roots()[0].parent
    directory = Path(directory)
    indexes = {code: IndexHistory.from_file(root/'data/SH_XXXXXX_2012_86400000.csv', qmt(code)) for code in plan['indexes']}
    st = StHistory.from_file(root/'data/SH_XXXXXX_2011_86400000.csv')
    start, end = request['start_date'], request['end_date']
    # Historical union is bounded by actual membership overlap, not today's list.
    stocks = set()
    for history in indexes.values():
        stocks.update(history.members(start))
        stocks.update(symbol for d, symbol, action in history.events if start.replace('-','') <= d <= end.replace('-','') and action == 1)
    stocks = {s for s in stocks if allowed_stock(s)}
    quarterly = plan.get('financial_profile') == qmt_quarterly.PROFILE
    features = qmt_quarterly.FEATURES if quarterly else FEATURES
    limitations = qmt_quarterly.LIMITATIONS if quarterly else LIMITATIONS
    lower = (pd.Timestamp(start)-pd.Timedelta(days=400)).date().isoformat()
    archived = None
    if quarterly:
        from .qmt_session_archive import archived_calendar
        stocks = {s for s in stocks if s.startswith(('60', '00'))}
        archived = archived_calendar(cache_root, ROOT/'var/qdata1/runtime/data-hub/calendar', lower, end)
    fixed = {qmt(s) for s in plan['securities']}
    if any(not s.endswith(('.SH','.SZ')) for s in fixed):
        raise ValueError('当前离线回测仅允许沪深证券，禁止北交所证券')
    symbols = sorted(stocks | fixed)
    paths = []
    recovered_root = Path(cache_root)/'qmt-recovered-daily'
    for symbol in symbols:
        code, market = symbol.split('.')
        paths.append(root/'datadir'/market/'86400'/(code+'.DAT'))
        recovered = recovered_root/(symbol+'.csv')
        if recovered.exists(): paths.append(recovered)
        if symbol in stocks:
            paths += [root/'datadir/Finance'/market/'86400'/f'{code}_{t}.DAT' for t in [7001,7002,7003,7004,7008]]
    spec = {'version':2, 'request':{k:request.get(k) for k in ['start_date','end_date','reference_date','execution_model']},
            'plan':plan, 'parser':sha(executable()), 'code':preparation_fingerprint(),
            'index_source':{c:h.source for c,h in indexes.items()}, 'st_source':st.source,
            'files':{str(p):[p.stat().st_size,p.stat().st_mtime_ns] if p.exists() else None for p in paths}}
    finance_modules = ('qmt_quarterly.py', 'hub_history.py')
    if quarterly:
        spec['quarterly'] = {
            'code': {name: sha(Path(__file__).with_name(name)) for name in
                     (*finance_modules, 'qmt_session_archive.py', 'hub_sources.py')},
            'calendar': archived[1] if archived else 'qmt_data_service',
            'dividends': {p.name: sha(p) for p in (root/'datadir/DividData').iterdir()
                          if p.is_file() and p.name not in {'LOCK','LOG','LOG.old'}},
        }
    else:
        spec['financial_code'] = {name: sha(Path(__file__).with_name(name)) for name in finance_modules}
    key = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
    cache = Path(cache_root)/('dynamic-'+key)
    if (cache/'dynamic-manifest.json').is_file() and not request.get('refresh_data'):
        verify(cache)
        shutil.copytree(cache, directory, dirs_exist_ok=True)
        dump(directory/'task-identity.json', identity)
        print('[DATA] Verified dynamic snapshot reused', flush=True)
        return {'cache_hit':True, 'dataset_key':key}
    cache.mkdir(parents=True, exist_ok=True)
    # Benchmark/index dates provide warmup dates. Official full-period QMT
    # calendar is independently obtained once during preparation below.
    from .data_health import connect
    from .runtime import Runtime
    if archived:
        calendar = archived[0]
    else:
        remote = connect(Runtime.from_env())
        try:
            upper = end if quarterly else (pd.Timestamp(end)+pd.Timedelta(days=10)).date().isoformat()
            calendar = remote.get_trade_days(lower, upper)
        finally: remote._connection.close()
    days = [str(pd.Timestamp(d).date()) for d in calendar]
    if not days or days != sorted(set(days)): raise ValueError('Invalid QMT dynamic calendar')
    if quarterly:
        if sum(d < start for d in days) < plan['warmup_bars'] or not any(start <= d <= end for d in days):
            raise ValueError('Incomplete QMT quarterly warmup or backtest calendar')
        action_source = _events(symbols, root, cache)
        if {k: v[2] for k, v in action_source['files'].items()} != spec['quarterly']['dividends']:
            raise ValueError('QMT dividend DB changed since planning')
        details = json.loads((cache/'corporate-actions.json').read_bytes())
        actions = {row['symbol']: row['events'] for row in details['rows']}
        earliest = str(int(days[0][:4]) - 3) + '-01-01'
    (cache/'market').mkdir(exist_ok=True)
    financial_days = pd.date_range(days[0],days[-1],freq='D').strftime('%Y-%m-%d').tolist()
    all_features = np.lib.format.open_memmap(cache/'financial.npy', mode='w+', dtype='float64',
                                             shape=(len(symbols),len(financial_days),len(features)))
    all_features[:] = np.nan
    metadata = {}; source_hashes = {}; missing = []; errors = []
    with StreamReader() as reader:
        for n, symbol in enumerate(symbols):
            code, market = symbol.split('.')
            path = root/'datadir'/market/'86400'/(code+'.DAT')
            recovered = recovered_root/(symbol+'.csv')
            if not path.exists() and not recovered.exists():
                missing.append({'symbol':symbol,'kind':'daily'}); continue
            try:
                if path.exists():
                    rows = reader.read(path, 'daily'); source_hashes[str(path)] = sha(path)
                else:
                    # QMT data-only API exports use shares/yuan, whereas the
                    # native DAT reader uses lots/hundreds of yuan.
                    raw = pd.read_csv(recovered, parse_dates=['date'])
                    required = {'date','open','high','low','close','volume','money','pre_close'}
                    if not required.issubset(raw) or raw.empty: raise ValueError('Invalid recovered QMT daily schema')
                    if raw.date.duplicated().any() or not raw.date.is_monotonic_increasing: raise ValueError('Invalid recovered QMT daily dates')
                    raw['timestamp_ms'] = raw.date.dt.tz_localize('Asia/Shanghai').astype('int64')//1000000
                    raw['volume'] /= 100
                    raw['amount'] = raw.money/100
                    raw['file_pre_close'] = raw.pre_close
                    rows = raw.to_dict('records'); source_hashes[str(recovered)] = sha(recovered)
                if quarterly and symbol in fixed and symbol not in stocks:
                    stamps = (datetime.fromtimestamp(row['timestamp_ms']/1000, CHINA).date().isoformat()
                              for row in rows if row['close'] > 0)
                    observed = [d for d in stamps if days[0] <= d <= days[-1]]
                    if observed != days:
                        raise ValueError('Index and archived trading calendar disagree: '+symbol)
                decimals = 2 if symbol in stocks or (not quarterly and code.startswith(('000','399'))) else 3
                daily = _daily(rows, days, decimals)
                if daily is None: missing.append({'symbol':symbol,'kind':'empty_daily'}); continue
                frame, first = daily
                metadata[jq(symbol)] = {'first':first, 'kind':'stock' if symbol in stocks else 'index' if code.startswith(('000','399')) else 'fund'}
                np.savez_compressed(cache/'market'/(jq(symbol)+'.npz'), values=frame.to_numpy(dtype=float))
                if symbol in stocks:
                    tables = {}
                    filings = []
                    for table in [7001,7002,7003,7004,7008]:
                        fp = root/'datadir/Finance'/market/'86400'/f'{code}_{table}.DAT'
                        expected = spec['files'][str(fp)]
                        if expected is None and not fp.exists():
                            missing.append({'symbol':symbol,'kind':str(table)})
                            continue
                        parsed = reader.read(fp,'finance')
                        if quarterly:
                            filings.extend(qmt_quarterly.records(table, fp, parsed, earliest))
                        else:
                            tables[table] = [row for _, _, row, _, _ in qmt_quarterly.checked_rows(table, fp, parsed)]
                        source_hashes[str(fp)] = sha(fp)
                        stat = fp.stat()
                        if [stat.st_size, stat.st_mtime_ns] != expected:
                            raise ValueError(f'QMT financial source changed since planning: {fp}')
                    closes=frame['close'].reindex(pd.DatetimeIndex(financial_days)).ffill().to_numpy()
                    if quarterly:
                        all_features[n] = qmt_quarterly.financial_series(filings, financial_days, closes, actions.get(symbol, []))
                    else:
                        all_features[n] = financial_series(tables, financial_days, closes)
            except Exception as error:
                errors.append({'symbol':symbol,'error':str(error)})
            if (n+1)%100 == 0 or n+1 == len(symbols):
                all_features.flush(); print(f'[DATA] Historical equity files {n+1}/{len(symbols)}; errors={len(errors)}',flush=True)
    all_features.flush(); del all_features
    dump(cache/'history.json', {'indexes':{c:h.events for c,h in indexes.items()}, 'st':st._by_symbol})
    if not quarterly:
        action_source = _events([s for s in symbols if jq(s) in metadata], root, cache)
    data = {'kind':'historical_equity','version':2, 'execution_model':MODEL,
            'lower':days[0], 'upper':days[-1], 'calendar':days, 'run_start':start, 'run_end':end,
            'financial_calendar':financial_days,
            'symbols':[jq(s) for s in symbols], 'metadata':metadata, 'features':features,
            'indexes':list(indexes), 'stock_scope':'sh_sz_main_board' if quarterly else 'sh_sz_a_shares_only',
            'limitations':limitations, 'missing':missing, 'errors':errors,
            'acquired_at':datetime.now(timezone.utc).isoformat(), 'corporate_action_source':action_source,
            'source_hashes':source_hashes, 'source_spec':spec}
    if errors: raise ValueError('Historical file preparation errors: '+str(errors[:5]))
    # A missing stock row/financial field is represented, not a global ban.
    # Fixed assets needed for execution/benchmark must actually have prices.
    absent = [jq(s) for s in fixed if jq(s) not in metadata]
    if absent: raise ValueError('Missing required fixed-asset prices: '+str(absent))
    dump(cache/'dataset.json',data)
    files = {str(p.relative_to(cache)):sha(p) for p in sorted(cache.rglob('*')) if p.is_file() and p.name != 'dynamic-manifest.json'}
    dump(cache/'dynamic-manifest.json',{'version':2,'files':files, 'dataset_key':key})
    shutil.copytree(cache,directory,dirs_exist_ok=True);dump(directory/'task-identity.json',identity)
    return {'cache_hit':False,'dataset_key':key,'securities':len(symbols),'trading_days':sum(start<=d<=end for d in days),
            'missing_files':len(missing),'network_fallback':False}


def verify(directory):
    directory = Path(directory)
    manifest = json.loads((directory/'dynamic-manifest.json').read_text(encoding='utf-8'))
    for name, checksum in manifest['files'].items():
        path = (directory/name).resolve()
        if not path.is_relative_to(directory.resolve()) or sha(path) != checksum:
            raise ValueError('Dynamic snapshot checksum mismatch: '+name)
    return manifest


class DynamicProvider(DataProvider):
    name = 'qmt-frozen-dynamic'
    requires_live_data = False
    def __init__(self, directory, identity=None):
        self.directory = Path(directory); self.manifest = verify(directory)
        if identity is not None and json.loads((self.directory/'task-identity.json').read_text()) != identity:
            raise ValueError('Dynamic task identity mismatch')
        self.dataset = json.loads((self.directory/'dataset.json').read_text(encoding='utf-8'))
        self.calendar = pd.DatetimeIndex(self.dataset['calendar'])
        self.symbols = self.dataset['symbols']; self.symbol_index = {s:i for i,s in enumerate(self.symbols)}
        self.financial = np.load(self.directory/'financial.npy',mmap_mode='r')
        self.financial_calendar=pd.DatetimeIndex(self.dataset.get('financial_calendar',self.dataset['calendar']))
        self.history = json.loads((self.directory/'history.json').read_text(encoding='utf-8'))
        self.indexes = {c:IndexHistory([[qmt(c),s,d,str(a)] for d,s,a in events],qmt(c)) for c,events in self.history['indexes'].items()}
        self.st = StHistory([[s,s,d,str(f)] for s,events in self.history['st'].items() for d,f in events])
        raw = json.loads((self.directory/'corporate-actions.json').read_text(encoding='utf-8'))
        self.actions = {jq(r['symbol']):r['events'] for r in raw['rows']}
        self._connection = OfflineConnection(); self.config = {}; self.query_audit = []
        self._tick_callback=None;self._tick_context=None

    def _position(self, value):
        stamp = pd.Timestamp(value).normalize()
        if stamp < self.calendar[0] or stamp > self.calendar[-1]:
            self._connection.fail('Dynamic request exceeds frozen interval: '+str(value))
        return self.calendar.searchsorted(stamp,side='right')-1

    @lru_cache(maxsize=512)
    def _frame(self, security):
        if security not in self.dataset['metadata']:
            self._connection.fail('No frozen daily history for '+security)
        values=np.load(self.directory/'market'/(security+'.npz'))['values']
        frame=pd.DataFrame(values,index=self.calendar,columns=['open','high','low','close','volume','money','paused','pre_close'])
        frame['paused']=frame['paused'].astype(bool)
        return frame

    def get_trade_days(self,start_date=None,end_date=None,count=None):
        result=self.calendar
        if start_date is not None: result=result[result>=pd.Timestamp(start_date).normalize()]
        if end_date is not None: result=result[result<=pd.Timestamp(end_date).normalize()]
        if count is not None: result=result[-count:]
        return list(result)

    def get_all_securities(self,types='stock',date=None):
        # Deliberately bounded to the prepared historical union, not advertised
        # as an unqualified entire-market security master.
        stamp=str(pd.Timestamp(date or self.calendar[-1]).date())
        wanted=[types] if isinstance(types,str) else types
        wanted=['fund' if t=='etf' else t for t in wanted]
        return pd.DataFrame([dict(self.get_security_info(s,date),code=s) for s in self.symbols
            if s in self.dataset['metadata'] and self.dataset['metadata'][s]['first']<=stamp
            and self.dataset['metadata'][s]['kind'] in wanted],
            columns=['code','display_name','name','start_date','end_date','type','tick_size']).set_index('code')

    def get_index_stocks(self,index_symbol,date=None):
        if index_symbol not in self.indexes: self._connection.fail('Undeclared historical index: '+index_symbol)
        self._position(date)
        return [jq(s) for s in self.indexes[index_symbol].members(str(pd.Timestamp(date).date())) if allowed_stock(s)]

    def get_fundamentals(self, query_object, date=None, statDate=None):
        if not isinstance(query_object,Query): raise ValueError('Use supported local query() fields')
        if statDate is not None: raise ValueError('statDate publication semantics require an explicit historical date')
        self._position(date)
        i=self.financial_calendar.searchsorted(pd.Timestamp(date).normalize(),side='right')-1
        frame=pd.DataFrame(np.asarray(self.financial[:,i,:]),columns=self.dataset.get('features', FEATURES))
        frame.insert(0,'code',self.symbols)
        result=query_object.execute(frame)
        self.query_audit.append({'asof':str(pd.Timestamp(date).date()),'rows':len(result),
                                 'missing_rows':int(result.isna().any(axis=1).sum()),
                                 'codes':result['code'].tolist() if 'code' in result else []})
        return result

    def get_security_info(self,security,date=None):
        info=self.dataset['metadata'].get(security,{})
        return {'code':security,'display_name':security,'name':security,'start_date':info.get('first'),
                'end_date':'2200-01-01','type':info.get('kind','stock'),'tick_size':.001 if info.get('kind')=='fund' else .01}

    def get_price(self,security,start_date=None,end_date=None,frequency='daily',fields=None,
                  skip_paused=False,fq='pre',count=None,**kwargs):
        if fq not in {'pre','none'}: raise ValueError('Unsupported adjustment')
        if frequency not in {'day','daily','1d','minute','1m','1min'}: raise ValueError('Unsupported dynamic frequency')
        security=jq(qmt(security)); frame=self._frame(security)
        stamp=pd.Timestamp(end_date or self.calendar[-1]); i=self._position(stamp)
        minute=frequency in {'minute','1m','1min'}
        result=frame.iloc[[i]].copy() if minute else frame.loc[:stamp.normalize()].copy()
        if minute:
            # Explicit synthetic execution bar, never returned as real 09:35 data.
            price=result['close'] if stamp.hour>=15 else result['open']
            for c in ['open','high','low','close']: result[c]=price
            result.index=pd.DatetimeIndex([stamp])
        else:
            if start_date is not None: result=result.loc[pd.Timestamp(start_date).normalize():]
            if count is not None: result=result.tail(count)
        if skip_paused: result=result.loc[~result.paused]
        # Current-day raw prices equal current-anchor pre-adjusted prices. This
        # strategy does not request historical price indicators; future generic
        # history queries are explicitly adjusted from frozen action facts.
        if fq=='pre' and len(result)>1:
            anchor=pd.Timestamp(kwargs.get('pre_factor_ref_date') or stamp).normalize()
            for event in self.actions.get(security,[]):
                day=pd.Timestamp(event['date'])
                if day>anchor or day<result.index[0]: continue
                prior=frame.loc[frame.index<day,'close'].dropna()
                if prior.empty: continue
                ratio=1+event['stock_bonus']+event['stock_gift']+event['allot_num']
                factor=(float(prior.iloc[-1])-event['interest']+event['allot_num']*event['allot_price'])/ratio/float(prior.iloc[-1])
                result.loc[result.index<day,['open','high','low','close','pre_close']]*=factor
                result.loc[result.index<day,'volume']/=factor
        rate=.1
        if self.dataset['metadata'].get(security,{}).get('kind')=='stock':
            if security.startswith(('688','689')) or security.startswith('30') and stamp>=pd.Timestamp('2020-08-24'): rate=.2
            elif self.st.is_st(qmt(security),str(stamp.date())): rate=.05
        reference=result.pre_close.copy()
        # QMT DAT pre_close is the preceding raw close even on ex-right days.
        # Exchange limits use the ex-right reference, otherwise a valid opening
        # quote can be pushed outside the strategy's own protective limit.
        lower=str(result.index[0].date()) if len(result) else ''
        upper=str(result.index[-1].date()) if len(result) else ''
        for event in self.actions.get(security,[]):
            if not lower<=event['date']<=upper:continue
            day=pd.Timestamp(event['date'])
            mask=result.index.normalize()==day
            if not mask.any():continue
            prior=frame.loc[frame.index<day,'close'].dropna()
            if prior.empty:continue
            ratio=1+event['stock_bonus']+event['stock_gift']+event['allot_num']
            reference.loc[mask]=(float(prior.iloc[-1])-event['interest']+event['allot_num']*event['allot_price'])/ratio
        result['high_limit']=(reference*(1+rate)).round(3 if self.dataset['metadata'].get(security,{}).get('kind')=='fund' else 2)
        result['low_limit']=(reference*(1-rate)).round(3 if self.dataset['metadata'].get(security,{}).get('kind')=='fund' else 2)
        self._connection.used.add(('dynamic_price',security,frequency))
        return result.loc[:,fields or ['open','high','low','close','volume','money']]

    def get_split_dividend(self,security,start_date=None,end_date=None):
        lower=pd.Timestamp(start_date or self.calendar[0]).date().isoformat()
        upper=pd.Timestamp(end_date or self.calendar[-1]).date().isoformat()
        return [{'security':security,'date':pd.Timestamp(e['date']).date(),'scale_factor':1+e['stock_bonus']+e['stock_gift'],
                 'bonus_pre_tax':e['interest'],'per_base':1,'security_type':self.dataset['metadata'].get(security,{}).get('kind','stock')}
                for e in self.actions.get(security,[]) if lower<=e['date']<=upper]

    def current(self, stamp):
        provider=self
        class Item:
            def __init__(self,security): self.security=security
            @property
            def name(self): return self.security
            @property
            def is_st(self): return provider.st.is_st(qmt(self.security),str(stamp.date()))
            @property
            def row(self):
                if not hasattr(self,'_row'):
                    self._row=provider.get_price(self.security,end_date=stamp,frequency='minute',fq='none',
                        fields=['open','close','high_limit','low_limit','paused']).iloc[-1]
                return self._row
            @property
            def paused(self):
                if self.security not in provider.dataset['metadata']:
                    return True
                return bool(provider._frame(self.security)['paused'].iloc[provider._position(stamp)])
            @property
            def last_price(self): return float(self.row.close) if pd.notna(self.row.close) else 0.
            @property
            def high_limit(self): return float(self.row.high_limit)
            @property
            def low_limit(self): return float(self.row.low_limit)
        class Current:
            def __getitem__(self,security):
                return Item(security)
            def __contains__(self,security): return security in provider.symbol_index
        return Current()
