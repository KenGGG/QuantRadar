"""Research data center: scoped input only, no path, SQL or connection parameters."""
from datetime import date, datetime
from functools import wraps
import os
import sqlite3

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from typing import Literal

from ..data_health import CHINA
from ..hub_client import ResearchData
from ..hub_sources import Missing, compare, fetch, inventory, iso, period, provider, symbol_of

Frequency = Literal['daily', 'minute']
Source = Literal['qmt_file','qmt_online','hithink']


class Reference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    symbol: str
    start: date
    end: date


class Sync(Reference):
    frequency: Frequency
    source: Literal['qmt_file','qmt_online']


def guarded(fn):
    @wraps(fn)
    def handle(*a, **kw):
        try:
            return fn(*a, **kw)
        except HTTPException:
            raise
        except Missing as exc:
            raise HTTPException(409,str(exc)) from None
        except (ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
            msg = str(exc)
            if len(msg)>200 or not any('\u4e00' <= c <= '\u9fff' for c in msg) or '\\' in msg:
                msg = '区间或数据不满足校验条件，请检查证券、版本、日期及资料覆盖范围。'
            raise HTTPException(409,msg) from None
        except (OSError, RuntimeError, sqlite3.Error):
            raise HTTPException(503,'本机文件、只读服务或历史库暂不可用，未自动改用其他数据源。') from None
    return handle


def coverage(hub, code, a, b, needs):
    labels = dict(daily='日线',minute='分钟',finance='财报',index='历史指数成分',
                  universe='全市场历史证券池',industry='历史行业',events='权益事件',calendar='交易日历')
    requested = list(dict.fromkeys(needs.split(',')))
    if not requested or not set(requested).issubset(labels):
        raise ValueError('含未知检查项目。')
    items = []
    for name in requested:
        state, detail = 'missing', '未找到可核对的资料。'
        try:
            if name in ('daily','minute'):
                if name == 'minute' and a != b:
                    detail = '分钟核对限单日，请缩短日期范围。'
                    state = 'partial'
                else:
                    batch = hub.bars(code,name,'qmt_file',a,b)
                    state = 'partial'
                    detail = f"本机解析到 {batch['count']} 条，未逐交易日核实。"
                    if name == 'daily':
                        try:
                            calendar = hub.get_trade_days(a,b)
                        except Missing:
                            detail += '需先同步交易日历。'
                        else:
                            actual = [x['date'] for x in batch['rows']]
                            if actual == calendar:
                                state,detail = 'ready', f'{len(actual)} 天原始四价与本机日历逐日对齐，仅限原价。'
                            else:
                                detail = f'本地缺 {len(set(calendar)-set(actual))} 日，多 {len(set(actual)-set(calendar))} 日。请核对停牌与上市日期。'
            elif name == 'calendar':
                days = hub.get_trade_days(a,b)
                state,detail = 'ready', f'本地已存 {len(days)} 个交易日。'
            elif name == 'events':
                events = hub.get_split_dividend(code,a,b)
                state,detail = 'ready', f'已存只读服务回执，区间内 {len(events)} 条。'
            elif name == 'finance':
                record = hub.get_fundamentals(code,b)
                state,detail = 'partial', f"截至期末可见利润表 {record['report_date']}。需逐字段检查修订与公告时间。"
            elif name == 'index':
                first = hub.get_index_stocks(code,a)
                last = hub.get_index_stocks(code,b)
                state,detail = 'partial', f'按该代码作为指数查询，区间两端为 {len(first)} 与 {len(last)} 只。需核实事件文件更新范围。'
            elif name == 'universe':
                detail = '未核实含退市或清盘品种的完整历史名单。现存文件名不能证明上市状态。'
                available = []
                for kind in ('stock','etf'):
                    try:
                        from ..hub_client import _reference
                        m = _reference(hub.root/'universe'/kind,a,b)
                        if m.get('complete') is True and m.get('includes_delisted') is True:
                            available.append(kind)
                    except Missing:
                        continue
                if available:
                    state,detail='partial', '用户导入清单覆盖 '+', '.join(available)+'，需独立验证完整性声明。'
            else:
                value = hub.get_industry(code,b)
                state,detail = 'partial', f"期末可见行业为 {value['industry']}，请核查变更记录是否完整。"
        except (OSError, ValueError, KeyError, RuntimeError):
            detail = '找不到覆盖本区间的可核验资料，请检查代码、时点、授权与下载范围。'
        items.append(dict(name=labels[name],state=state,detail=detail))
    n = sum(r['state']=='ready' for r in items)
    return dict(summary=f'{n}/{len(items)} 项通过本地初检。未核实项需补证，不授予策略交易资格。',items=items)


def build_router(runtime):
    router=APIRouter(prefix='/api/v2/hub')

    @router.get('/status')
    @guarded
    def status():
        hub=ResearchData(runtime)
        files=inventory(hub.roots)
        catalog=hub.store.catalog()
        config=runtime.data_config.is_file()
        has_local=any(x['source']=='hithink' for x in catalog)
        key=bool(os.environ.get('HITHINK_FINANCE_API_KEY'))
        return dict(trading=False,inventory=files,catalog=catalog,sources=[
            dict(id='qmt_file',label='大 QMT 本地文件',
                 state='ready' if any(r['files'] for r in files) else 'unavailable',
                 detail='文件数按目录统计，实际覆盖以解析结果为准。'),
            dict(id='qmt_online',label='大 QMT 只读服务',state='unknown' if config else 'unavailable',
                 detail='已发现服务配置，请手动检测。' if config else '当前环境没有只读服务配置。'),
            dict(id='hithink',label='同花顺 Financial-API',
                 state='ready' if has_local else ('unknown' if key else 'needs_key'),
                 detail='已导入本地日线，远端未测试。' if has_local else
                        '可从本地 MarketDB 导入。有密钥也不会自动联网。')],
            notices=['仅供研究。股票、ETF 和指数可分别检索，历史示例的三只 ETF 不限制数据中心。',
                     '按原价保存。逐日缺口、财报修订和退市覆盖须分别核验。'])

    @router.get('/health')
    @guarded
    def health():
        try:
            with provider(runtime) as p:
                response = p._connection.request('admin.health',{},timeout=10)
            if not response or response.get('error'):
                raise Missing('服务没有确认状态。')
        except Exception:
            raise HTTPException(503,'未取得大 QMT 服务的健康回执，请检查只读连接。') from None
        return dict(state='ready',detail='收到本机大 QMT 只读服务回执，具体品种请用行情预览核验。')

    @router.get('/bars')
    @guarded
    def bars(symbol:str,frequency:Frequency,source:Source,start:date,end:date,
             stored:bool=False,version:int|None=Query(None,gt=0)):
        return ResearchData(runtime).bars(symbol,frequency,source,start,end,stored=stored,version=version)

    @router.get('/versions')
    @guarded
    def versions(symbol:str,frequency:Frequency,source:Source):
        return ResearchData(runtime).store.versions(symbol_of(symbol),frequency,source)

    @router.post('/sync')
    @guarded
    def sync(body:Sync):
        return ResearchData(runtime).sync(**body.model_dump())

    @router.post('/reference')
    @guarded
    def reference(body: Reference):
        code = symbol_of(body.symbol)
        start, end = period(body.start, body.end)
        hub = ResearchData(runtime)
        keys = hub.sync_reference(start, end, [code])
        sessions = hub.get_trade_days(start, end, snapshot=keys['calendar'])
        events = hub.get_split_dividend(code, start, end, snapshot=keys[code])
        return dict(symbol=code, start=start, end=end, sessions=len(sessions),
                    actions=len(events), calendar=keys['calendar'], events=keys[code])

    @router.get('/compare')
    @guarded
    def crosscheck(symbol:str,start:date,end:date):
        a,b=period(start,end,limit=31)
        return compare(*(fetch(runtime,symbol,'daily',src,a,b) for src in ['qmt_file','qmt_online']))

    @router.get('/history')
    @guarded
    def history(symbol:str,as_of:date,kind:Literal['index','st','finance'],table:int=7002):
        hub=ResearchData(runtime)
        d=iso(as_of)
        if as_of>datetime.now(CHINA).date():
            raise ValueError('不能查询未来状态。')
        code=symbol_of(symbol)
        notes=['当前本机历史文件推导，文件可能滞后。需要核验查询日是否仍在有效覆盖范围。']
        if kind=='index':
            members=hub.get_index_stocks(code,d)
            summary=f'{d} · {code} 历史成分 {len(members)} 只'
            fields={str(i+1):s for i,s in enumerate(members)}
        elif kind=='st':
            result=hub.history.st_status(code,d)
            summary=f'{d} · {code} 历史风险警示'
            fields={'状态':result or '未见生效的风险警示，不能据此证明当日上市或可交易。'}
        else:
            if table not in (7001,7002,7003,7004,7008):
                raise ValueError('财务表编号不支持。')
            try:
                rec=hub.get_fundamentals(code,d,table)
            except ValueError as exc:
                if str(exc).startswith('Unverified QMT 7008 announcement date'):
                    raise Missing('7008 的公告日与报告期末相同，无法确认该日已公开。已停止读取。') from None
                raise
            summary=f"{code} · 截至 {d} · 报告期 {rec['report_date']} · 公告日 {rec['announce_date']}"
            fields=rec['fields']
            notes=['仅纳入查询日前公布的报表。当前大 QMT 文件可能缺少历史修订版本。',
                   '快照指纹 '+rec['fingerprint']]
        return dict(summary=summary,notes=notes,rows=[dict(label=str(k),value=str(v) if v is not None else '缺失') for k,v in fields.items()])

    @router.get('/check')
    @guarded
    def check(symbol:str,start:date,end:date,needs:str=Query(min_length=1,max_length=160)):
        return coverage(ResearchData(runtime),symbol_of(symbol),*period(start,end),needs)

    return router
