"""Ten-ETF hindsight excursion study from frozen files; never queries QMT."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'docs/research/hj-etf-01-phase2'
OUT = ROOT / 'docs/research/hj-etf-01-peak-study'


def excursion(frame, entry_index):
    """Raw-price buy stop, T+1; daily ordering creates a bounded peak."""
    entry = frame.iloc[entry_index]
    buy = float(entry.open); barrier = buy * .92
    stop_index = None; price = None; reason = None
    entry_breach = float(entry.low) <= barrier
    if entry_index + 1 >= len(frame):
        raise ValueError('No future T+1 sellable bar; mark separately rather than infer a high')
    if entry_breach:
        stop_index = entry_index + 1
        price = float(frame.iloc[stop_index].open)
        reason = 't1_deferred_entry_breach'
    for j in range(entry_index + 1, len(frame)) if not entry_breach else []:
        row = frame.iloc[j]
        if float(row.open) <= barrier:
            stop_index = j; price = float(row.open); reason = 'gap_open'; break
        if float(row.low) <= barrier:
            stop_index = j; price = barrier; reason = 'intraday_touch_model'; break
    end = stop_index if stop_index is not None else len(frame)-1
    before = frame.iloc[entry_index+1:end] if stop_index is not None else frame.iloc[entry_index+1:]
    if len(before):
        peak_index = before.high.idxmax()
        certain = float(frame.loc[peak_index, 'high'])
        certain_date = str(frame.loc[peak_index, 'date'])
    else:
        certain = float(frame.iloc[end].open)
        certain_date = str(frame.iloc[end].date)
    possible = certain; possible_date = certain_date
    if stop_index is not None:
        stop = frame.iloc[stop_index]
        # Opening liquidation precedes the day's high. An intraday barrier
        # touch can occur before or after that day's high: do not guess.
        last_possible = float(stop.high) if reason == 'intraday_touch_model' else float(stop.open)
        if last_possible > possible:
            possible = last_possible; possible_date = str(stop.date)
        if float(stop.open) > certain:
            certain = float(stop.open); certain_date = str(stop.date)
    unlimited = frame.iloc[entry_index+1:]
    top = unlimited.loc[unlimited.high.idxmax()]
    result = {'entry_date': str(entry.date), 'entry_open': buy, 'stop_barrier': barrier,
        'entry_day_breach_unsellable_t1': entry_breach,
        'stop_date': str(frame.iloc[stop_index].date) if stop_index is not None else None,
        'stop_model_price': price, 'stop_reason': reason,
        'stop_model_return': price/buy-1 if price is not None else None,
        'peak_before_stop_lower_price': certain, 'peak_before_stop_lower_date': certain_date,
        'peak_before_stop_upper_price': possible, 'peak_before_stop_upper_date': possible_date,
        'peak_before_stop_lower_return': certain/buy-1, 'peak_before_stop_upper_return': possible/buy-1,
        'daily_high_low_order_ambiguous': possible > certain,
        'unlimited_peak_price': float(top.high), 'unlimited_peak_date': str(top.date),
        'unlimited_peak_return': float(top.high)/buy-1,
        'records_to_unlimited_peak': int(unlimited.index.get_loc(top.name))+1,
        'status': 'stop_model_exit' if stop_index is not None else 'open_at_sample_end',
        'last_close_return': float(frame.iloc[-1].close)/buy-1,
        'observed_end': str(frame.iloc[-1].date)}
    return result


def build():
    import numpy as np
    import pandas as pd
    if (OUT / 'events.csv').exists():
        raise RuntimeError('Preserve existing study; use another output directory for revised definitions')
    OUT.mkdir(parents=True, exist_ok=True)
    source = SOURCE / 'ten_etf_raw.csv'
    data = pd.read_csv(source)
    calendar_path = ROOT / 'docs/research/etf-volume-event-study/calendar.csv'
    calendar = pd.read_csv(calendar_path).date.tolist()
    sessions = {d: i for i, d in enumerate(calendar)}
    actions = {p.name.split('-')[0]: json.loads(p.read_text(encoding='utf-8')) for p in (SOURCE/'evidence').glob('*-actions.json')}
    rows = []
    for symbol, original in data.groupby('symbol', sort=True):
        frame = original.sort_values('date').reset_index(drop=True)
        frame['session'] = frame.date.map(sessions)
        valid = np.isfinite(frame[['open','high','low','close','amount','volume']]).all(axis=1)
        valid &= (frame[['open','high','low','close','amount','volume']]>0).all(axis=1)
        ratio = frame.amount / frame.amount.shift(1).rolling(20).mean()
        last = -100000
        for i in range(20, len(frame)):
            if frame.iloc[i].date < '2019-01-01' or not valid.iloc[i-20:i+1].all(): continue
            if frame.iloc[i]['session'] - frame.iloc[i-20]['session'] != 20: continue
            if ratio.iloc[i] < 2 or i-last <= 60: continue
            last = i
            row = {'symbol': symbol, 'signal_date': str(frame.iloc[i].date), 'ratio': float(ratio.iloc[i])}
            if i+2 >= len(frame) or frame.iloc[i+1]['session']-frame.iloc[i]['session'] != 1:
                rows.append(dict(row,status='missing_next_official_open')); continue
            result = excursion(frame, i+1)
            stop_end = result['stop_date'] or result['observed_end']
            path = frame[(frame.date >= result['entry_date']) & (frame.date <= stop_end)]
            result['calendar_gap_before_stop_or_end'] = bool((path['session'].diff().dropna()!=1).any())
            known = actions.get(symbol)
            result['action_coverage'] = 'saved_QMT_actions' if known is not None else 'unqualified_missing_actions'
            result['known_actions_before_stop_or_end'] = ';'.join(a['date'] for a in known or [] if result['entry_date'] < a['date'] <= stop_end)
            result['known_actions_to_unlimited_peak'] = ';'.join(a['date'] for a in known or [] if result['entry_date'] < a['date'] <= result['unlimited_peak_date'])
            rows.append(dict(row, **result))
    events = pd.DataFrame(rows)
    events.to_csv(OUT/'events.csv', index=False, float_format='%.12g')
    summary = []
    for symbol, frame in events.groupby('symbol'):
        good = frame[frame.entry_open.notna()]
        summary.append({'symbol':symbol,'signals':len(frame),'valid_entries':len(good),
            'stopped':int(good.stop_date.notna().sum()),'still_open':int((good.status=='open_at_sample_end').sum()),
            'mean_peak_before_stop_lower':good.peak_before_stop_lower_return.mean(),
            'median_peak_before_stop_lower':good.peak_before_stop_lower_return.median(),
            'mean_peak_before_stop_upper':good.peak_before_stop_upper_return.mean(),
            'best_peak_before_stop_upper':good.peak_before_stop_upper_return.max(),
            'mean_unlimited_peak':good.unlimited_peak_return.mean(),
            'best_unlimited_peak':good.unlimited_peak_return.max()})
    pd.DataFrame(summary).to_csv(OUT/'summary.csv',index=False,float_format='%.12g')
    pct=lambda v:f'{v*100:.2f}%'
    sections=['# 十ETF放量事件：最高反弹与买入价下跌8%退出\n',
        '这是事后价格路径统计，不是最高点卖出的可执行回测。沿用成交额2倍、此前20日均值不含当日、60根记录冷却，2019年起至2026-10-14冻结样本。十只ETF逐只独立计算，不是十只合计成交额。\n',
        '**用户确认：8%是相对买入价亏损，不是从上涨高点回撤。** 次日开盘买入；从下一交易日起，若开盘已跌穿买入价92%，用该开盘价作为跳空退出模型；否则当日最低价触及92%时，用92%作为理想止损成交模型。实际可能滑点或不能成交，未扣费。买入日受T+1限制不能卖，若当日已触线则下一开盘延迟退出；所有可卖最高价统计均排除入场当日最高价。\n',
        '“止损前最高”给出上下界：下界只计已确定在止损前出现的价格；上界可能加入止损触发日最高价。日线不知道同日先高后低还是先低后高，所以不把上界当确定能拿到的收益。即便下界对应的高价已发生，也需要事后才知道它是高点。\n',
        '“完全不止损最高”允许从买入一直看到样本末日，哪怕中间已经跌过8%；与用户止损条件不兼容，只展示无限等待的历史价格上限。不同事件持有窗口会重叠，不能连乘成年化或组合收益。没有触及止损的事件仍为未平仓，后续最高点和结局未知。\n',
        '**口径限制：全部为未复权价格、未含现金分红的毛价格涨幅。四ETF有已保存QMT权益事件并标记跨事件路径；另外六ETF权益覆盖未获资格。拆分、分红可能制造价格下跌和假止损，不把这些行称为经济总回报。长年等待的最高价尤其不能直接当投资收益。额外六ETF量额单位及缺失交易日仍有资格限制。**\n',
        '数据只读第二阶段已保存的ten_etf_raw.csv，不调用QMT、不刷新源文件。相同日历缺口沿用门禁；缺少次日官方开盘不补价。信号冷却不随止损提前结束；并列事件不是实际资金组合。\n',
        '## 各ETF汇总\n',
        '| ETF | 信号/可入场 | 已触止损/未结束 | 止损前最高涨幅均值（下界—上界） | 单次最高上界 | 不止损单次最高 |',
        '|---|---:|---:|---:|---:|---:|']
    for r in summary:
        sections.append(f"| {r['symbol']} | {r['signals']}/{r['valid_entries']} | {r['stopped']}/{r['still_open']} | {pct(r['mean_peak_before_stop_lower'])}—{pct(r['mean_peak_before_stop_upper'])} | {pct(r['best_peak_before_stop_upper'])} | {pct(r['best_unlimited_peak'])} |")
    for symbol, group in events.groupby('symbol'):
        sections += ['\n## '+symbol+'逐次事件\n',
            '| 信号日 | 次日买入日/开盘 | 止损前最高日/价下界—上界 | 最高涨幅下界—上界 | 止损日/模型价/收益 | 不止损最高日/价格/涨幅 | 标记 |',
            '|---|---|---:|---:|---|---|---|']
        for _,r in group.iterrows():
            if pd.isna(r.entry_open):
                sections.append(f'| {r.signal_date} | 缺少次日官方开盘 | — | — | — | — | 缺失 |');continue
            stop=f'{r.stop_date} / {r.stop_model_price:.4f} / {pct(r.stop_model_return)}' if pd.notna(r.stop_date) else '未触及，期末仍持有'
            flags=[]
            if r.entry_day_breach_unsellable_t1: flags.append('入场日触线但T+1不可卖')
            if r.daily_high_low_order_ambiguous: flags.append('同日顺序不明')
            if r.calendar_gap_before_stop_or_end: flags.append('跨日历缺口')
            if r.known_actions_before_stop_or_end: flags.append('止损路径跨权益事件')
            if r.known_actions_to_unlimited_peak: flags.append('无限等待路径跨权益事件')
            if r.action_coverage=='unqualified_missing_actions':flags.append('权益未验证')
            sections.append(f'| {r.signal_date} | {r.entry_date} / {r.entry_open:.3f} | {r.peak_before_stop_lower_date} / {r.peak_before_stop_lower_price:.3f}—{r.peak_before_stop_upper_date} / {r.peak_before_stop_upper_price:.3f} | {pct(r.peak_before_stop_lower_return)}—{pct(r.peak_before_stop_upper_return)} | {stop} | {r.unlimited_peak_date} / {r.unlimited_peak_price:.3f} / {pct(r.unlimited_peak_return)} | {"；".join(flags) or "—"} |')
    sections += ['\n## 文件与复核\n',
        '`events.csv`保存全部日期、价格、触发原因、T+1、日线顺序、权益和缺口标记；`summary.csv`保存完整分ETF统计。脚本为scripts/v2_hj_etf_peaks.py。最高价统计尚非独立验证，未修改历史策略或选择更优参数。']
    (OUT/'REPORT.md').write_text('\n'.join(sections),encoding='utf-8')
    manifest={'input_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
        'calendar_sha256':hashlib.sha256(calendar_path.read_bytes()).hexdigest(),
        'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'definition':'entry-price minus 8%, raw daily OHLC, T+1, gap-open or ideal barrier fill; hindsight peak bounds',
        'event_rows':len(events),'snapshot_end':'2026-10-14',
        'outputs':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.iterdir() if p.is_file()}}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(pd.DataFrame(summary).to_string(index=False))


if __name__=='__main__':build()
