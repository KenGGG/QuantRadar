"""Historical acquisition source retained for audit, DISABLED.

Although the client calls no downloader, the installed big-QMT gateway refreshes
its cache inside data.history. Do not execute this acquisition again. Use saved
evidence and qmt-parser. See phase-two GATE.json for the observed side effect.
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
OUT = ROOT / 'docs/research/hj-etf-01-phase2'


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


def audit():
    raise RuntimeError('Disabled: data.history implicitly refreshes QMT files; use archived evidence')
    import numpy as np
    import pandas as pd
    from dotenv import dotenv_values
    from quantradar2.provider import ResearchQmtProvider
    from quantradar2.runtime import Runtime, engine_identity
    from quantradar2.qmt_files import read_file, provenance
    from quantradar2.prepared import encode_frame
    if (OUT / 'audit.json').exists():
        raise RuntimeError('Audit exists; preserve evidence and choose another directory for a new acquisition')
    first = ROOT / 'docs/research/etf-volume-event-study'
    sources = json.loads((first / 'source_manifest.json').read_text(encoding='utf-8'))
    prices = pd.read_csv(first / 'prices_raw.csv', dtype={'date': str})
    config = dotenv_values(Runtime.from_env().data_config)
    provider = ResearchQmtProvider({'host': '127.0.0.1', 'port': int(config.get('QMT_SERVER_PORT', 58621)),
                                    'token': config.get('QMT_SERVER_TOKEN')})
    result = {'parser': provenance(), 'engine': engine_identity(), 'start': '2019-01-01',
              'end': '2026-10-14', 'securities': [], 'downloads': False,
              'scope': 'same-QMT cross-interface evidence, not independent vendor validation'}
    try:
        for source in sources['sources']:
            symbol = source['symbol']
            print('AUDIT', symbol, flush=True)
            path = Path(source['source'])
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            raw = pd.DataFrame(read_file(path))
            raw = raw[(raw.date >= '2018-11-01') & (raw.date <= '2026-10-14')].set_index('date')
            fields = ['open', 'high', 'low', 'close', 'volume', 'money', 'paused']
            official = provider.get_price(symbol, start_date='2018-11-01', end_date='2026-10-14',
                                          fields=fields, fq='none', skip_paused=False)
            events = provider.get_split_dividend(symbol, '2018-11-01', '2026-10-14')
            # Retain exact service responses; never repair actions or raw values here.
            dump(OUT / 'evidence' / (symbol + '-official.json'), encode_frame(official))
            dump(OUT / 'evidence' / (symbol + '-actions.json'), events)
            official.index = pd.DatetimeIndex(official.index).strftime('%Y-%m-%d')
            common = raw.index.intersection(official.index)
            ratios = pd.DataFrame(index=common)
            for left, right in [('amount', 'money'), ('volume', 'volume')]:
                ratios[left + '_official_over_parser'] = official.loc[common, right] / raw.loc[common, left]
            ratios.to_csv(OUT / 'evidence' / (symbol + '-unit-ratios.csv'), index_label='date')
            years = []
            for year, frame in ratios.groupby(ratios.index.str[:4]):
                years.append({'year': year, 'rows': len(frame), **{
                    col: {'min': float(frame[col].min()), 'median': float(frame[col].median()),
                          'max': float(frame[col].max())} for col in frame}})
            mismatch = {field: float(np.max(np.abs(official.loc[common, field] - raw.loc[common, field])))
                        for field in ['open', 'high', 'low', 'close']}
            archived = prices[prices.symbol == symbol].set_index('date')
            same_subset = list(archived.index) == list(raw.index) and all(
                np.allclose(archived[col], raw[col], rtol=1e-12, atol=1e-12)
                for col in ['open', 'high', 'low', 'close', 'volume', 'amount'])
            endhash = hashlib.sha256(path.read_bytes()).hexdigest()
            result['securities'].append({'symbol': symbol, 'parser_rows': len(raw),
                'official_rows': len(official), 'only_parser': raw.index.difference(official.index).tolist(),
                'only_official': official.index.difference(raw.index).tolist(),
                'source_matches_phase1': before == source['sha256'], 'source_unchanged': before == endhash,
                'archived_subset_matches_fresh_parse': same_subset, 'ohlc_max_absolute_difference': mismatch,
                'unit_ratio_by_year': years, 'actions': events,
                'paused_counts': official.paused.value_counts().to_dict()})
            dump(OUT / 'audit-progress.json', result)
        result['acquired_at'] = pd.Timestamp.now(tz='Asia/Shanghai').isoformat()
        result['gate'] = 'REQUIRES_ACTION_AND_UNIT_REVIEW'
        dump(OUT / 'audit.json', result)
    finally:
        provider._connection.close()


if __name__ == '__main__':
    audit()
