"""Register the unchanged supplied strategy and record real execution blockers.

Does not weaken data gates or publish an empty backtest as a successful run.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
OUT = ROOT / 'var/quantradar2/research/full-market-etf'


def api(path, body=None):
    request = urllib.request.Request('http://127.0.0.1:7242/api/v2' + path,
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def main():
    source_path = ROOT / 'examples/v2/full_market_etf_rotation_joinquant.py'
    source = source_path.read_text(encoding='utf-8-sig')
    tree = ast.parse(source)
    import bullet_trade.compat.jqdata as jq
    from quantradar2.run_config import data_mode
    from dotenv import dotenv_values
    OUT.mkdir(parents=True, exist_ok=True)
    name = '全市场ETF轮动买卖调优版（无ETF池）·聚宽82617原版'
    existing = [s for s in api('/strategies') if s['name'] == name]
    strategy = api('/strategies/' + existing[0]['id']) if existing else api('/strategies', {'name': name, 'source': source})
    if strategy['source'] != source:
        raise ValueError('Existing strategy differs; refusing to overwrite it')
    namespaces = {}
    exec(compile(source, str(source_path), 'exec'), namespaces)
    tables = sorted({n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                     and isinstance(n.value, ast.Name) and n.value.id == 'finance'})
    credentials = dict(os.environ)
    inspected = []
    for path in [ROOT / '.env', ROOT / 'var/quantradar2/data-service.env',
                 Path('D:/Projects/BulletTrade/.env'), Path('D:/Projects/BulletTrade/.env.bigqmt')]:
        if path.is_file():
            inspected.append(str(path))
            credentials.update({k: v for k, v in dotenv_values(path).items() if v})
    report = {'status': 'BLOCKED_EXTERNAL_DATA_AND_ADAPTER',
        'strategy_id': strategy['id'], 'revision_id': strategy['revision_id'],
        'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
        'module_load': 'passed', 'source_unchanged': True,
        'finance_tables': tables,
        'engine_exports': {key: hasattr(jq, key) for key in ['finance', 'query', 'get_fund_info']},
        'credential_config_paths_inspected': inspected,
        'joinquant_credentials_configured': bool(
            (credentials.get('JQDATA_USERNAME') or credentials.get('JQDATA_USER')) and
            (credentials.get('JQDATA_PASSWORD') or credentials.get('JQDATA_PWD'))),
        'execution_gate_checks': {}, 'run_created': False,
        'required_inputs': ['point-in-time ETF universe including delisted funds',
            'historical daily fund shares', 'historical traced-index assignments',
            'fund portfolio holdings with publication dates',
            'adjusted daily prices and unadjusted minute prices/volume with corporate actions'],
        'limitations': ['No daily approximation authorized for this intraday strategy',
            'QMT equity financial statements are not fund finance tables',
            'Current fund shares or holdings cannot replace historical observations']}
    for frequency in ['day', 'minute']:
        try:
            data_mode(source, 'prepared', frequency, benchmark='510300.XSHG')
        except ValueError as error:
            report['execution_gate_checks'][frequency] = str(error)
    try:
        run = api('/runs', {'revision_id': strategy['revision_id'], 'start_date': '2019-01-01',
            'end_date': '2025-12-31', 'initial_cash': 100000, 'frequency': 'minute',
            'benchmark': '510300.XSHG', 'data_mode': 'prepared'})
        report.update(run_created=True, run_id=run['id'])
    except urllib.error.HTTPError as error:
        report['actual_submission'] = {'http_status': error.code, 'response': json.load(error)}
    (OUT / 'intake.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
