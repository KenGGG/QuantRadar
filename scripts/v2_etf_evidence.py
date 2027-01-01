"""Resumable, predeclared comparisons submitted through the real research API."""
import argparse
import ast
import hashlib
import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/acceptance/quantradar2-etf-evidence'
URL = 'http://127.0.0.1:7242/api/v2'
ORIGINAL = '20629e741dc54ccdbbe14397c642bca9'
ORIGINAL_SOURCE_SHA256 = '3765279ae890fa578f8fa4f6d7ead795e017707e0c2cd8a3cdea41d87b8b56bf'
BASELINE_RUN = '25f269697dd8400aafd87d6d248849da'
POOL = ['512890.XSHG','159949.XSHE','513100.XSHG','518880.XSHG']
BASE_COSTS = dict(open_commission=0.0003, close_commission=0.0003, min_commission=5, fixed_slippage=0.001)


@dataclass(frozen=True)
class CostScenario:
    multiplier: int
    commission_unit: str = 'notional_fraction'
    minimum_unit: str = 'CNY/order'
    slippage_unit: str = 'CNY/share'

    def evidence(self):
        if type(self.multiplier) is not int or self.multiplier not in (1, 2, 3):
            raise ValueError('Expected a predeclared ETF cost multiplier of 1, 2 or 3')
        if (self.commission_unit, self.minimum_unit, self.slippage_unit) != (
            'notional_fraction', 'CNY/order', 'CNY/share',
        ):
            raise ValueError('ETF cost units differ from the frozen baseline')
        return {
            'multiplier': self.multiplier,
            'units': dict(open_commission=self.commission_unit, close_commission=self.commission_unit,
                          min_commission=self.minimum_unit, fixed_slippage=self.slippage_unit),
            'baseline': BASE_COSTS.copy(),
            'effective': {name: value * self.multiplier for name, value in BASE_COSTS.items()},
            'fixed_slippage_basis': 'FixedSlippage price argument, half applied per side by BulletTrade',
        }


def _named_call(node, name):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def _setup_call(initializer, name):
    calls = [node for node in ast.walk(initializer) if _named_call(node, name)]
    if len(calls) != 1 or not any(isinstance(stmt, ast.Expr) and stmt.value is calls[0]
                                  for stmt in initializer.body):
        raise ValueError(f'Expected one direct {name} call in initialize')
    return calls[0]


def _literal(node, expected):
    return isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value == expected


def configure_cost(source: str, scenario: CostScenario) -> tuple[str, dict]:
    """Validate the frozen cost contract and edit only four numeric literal spans."""
    evidence = scenario.evidence()
    tree = ast.parse(source)
    initializers = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == 'initialize']
    if len(initializers) != 1 or not isinstance(initializers[0], ast.FunctionDef):
        raise ValueError('Expected one top-level initialize function')
    slippage = _setup_call(initializers[0], 'set_slippage')
    costs = _setup_call(initializers[0], 'set_order_cost')
    if (len(slippage.args) != 1 or slippage.keywords or not _named_call(slippage.args[0], 'FixedSlippage')
            or len(slippage.args[0].args) != 1 or slippage.args[0].keywords):
        raise ValueError('Expected the global FixedSlippage price argument in CNY/share')
    if (len(costs.args) != 1 or not _named_call(costs.args[0], 'OrderCost') or len(costs.keywords) != 1
            or costs.keywords[0].arg != 'type' or not isinstance(costs.keywords[0].value, ast.Constant)
            or costs.keywords[0].value.value != 'fund'):
        raise ValueError('Expected the fund OrderCost configuration')
    order_cost = costs.args[0]
    fields = {keyword.arg: keyword.value for keyword in order_cost.keywords}
    expected_fields = {'open_tax', 'close_tax', 'open_commission', 'close_commission', 'min_commission'}
    if (order_cost.args or fields.keys() != expected_fields or len(order_cost.keywords) != len(fields)
            or not all(_literal(fields[name], 0) for name in ('open_tax', 'close_tax'))):
        raise ValueError('Fund OrderCost fields or tax baseline differ from the frozen source')
    fields['fixed_slippage'] = slippage.args[0].args[0]
    for name, expected in BASE_COSTS.items():
        if not _literal(fields[name], expected):
            raise ValueError(f'{name} differs from the frozen ETF cost baseline')
    if scenario.multiplier == 1:
        return source, evidence

    # AST column offsets are UTF-8 byte offsets, including on lines containing Chinese text.
    lines = source.encode('utf-8').splitlines(keepends=True)
    edits = sorted(((fields[name], value) for name, value in evidence['effective'].items()),
                   key=lambda edit: (edit[0].lineno, edit[0].col_offset), reverse=True)
    for literal, value in edits:
        index = literal.lineno - 1
        lines[index] = lines[index][:literal.col_offset] + repr(value).encode('ascii') + lines[index][literal.end_col_offset:]
    configured = b''.join(lines).decode('utf-8')
    ast.parse(configured)
    return configured, evidence

def api(path, payload=None):
    request = urllib.request.Request(URL+path, data=None if payload is None else json.dumps(payload).encode(),
                                     headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)

def save(value):
    OUT.mkdir(parents=True, exist_ok=True)
    temp = OUT / 'manifest.tmp'
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(OUT/'manifest.json')

def cases():
    controls = [(f'hold_{s[:6]}', {'mode':'hold','security':s}) for s in POOL]
    controls += [('equal_monthly', {'mode':'equal'}), ('momentum_25', {'mode':'momentum'})]
    result = [{'key':'original_full','kind':'original','extras':{},'bars':84}]
    result += [{'key':key,'kind':'control','extras':extras} for key,extras in controls]
    variants = [('bias_48', {'bias_n':48}), ('bias_72', {'bias_n':72}),
                ('momentum_20', {'momentum_n':20}), ('momentum_30', {'momentum_n':30}),
                ('switch_1.2', {'switch_ratio':1.2}), ('switch_1.8', {'switch_ratio':1.8}),
                ('weights_equal', {'weights':[1/3,1/3,1/3]}),
                ('weights_efficiency_60', {'weights':[.2,.2,.6]})]
    result += [{'key':key,'kind':'original','extras':extras} for key,extras in variants]
    result += [{'key':f'cost_{m}x','kind':'cost','multiplier':m,'extras':{}} for m in [2,3]]
    result += [{'key':'original_start_2022','kind':'original','extras':{},'start':'2022-01-01'}]
    result += [{'key':'followup_original','kind':'original','extras':{},'start':'2025-12-08','end':'2026-10-12'}]
    result += [{'key':'followup_'+key,'kind':'control','extras':extras,'start':'2025-12-08','end':'2026-10-12'} for key,extras in controls]
    assert len(result) == 25
    for case in result:
        case.setdefault('start', '2019-01-01')
        case.setdefault('end', '2025-12-05')
        case.setdefault('bars', 96)
    return result

def submit():
    if (OUT/'manifest.json').exists():
        raise RuntimeError('Manifest already exists; use monitor, do not duplicate submissions')
    original = api('/revisions/'+ORIGINAL)
    source = original['source']
    digest = hashlib.sha256(source.encode('utf-8')).hexdigest()
    if digest != ORIGINAL_SOURCE_SHA256:
        raise ValueError(f'Original ETF revision differs from archived baseline run {BASELINE_RUN}')
    baseline = (ROOT/'examples/v2/etf_evidence_baseline.py').read_text(encoding='utf-8')
    manifest = {'original_revision':ORIGINAL,'original_source_sha256':digest,'baseline_run_id':BASELINE_RUN,
                'design':'25 predeclared real API backtests; no parameter selection after observing results',
                'followup_is_retrospective':True,'cases':cases()}
    configured = {
        'original': configure_cost(source, CostScenario(1)),
        'control': configure_cost(baseline, CostScenario(1)),
        'cost_2x': configure_cost(source, CostScenario(2)),
        'cost_3x': configure_cost(source, CostScenario(3)),
    }
    sources = {}
    for case in manifest['cases']:
        variant = case['key'] if case['kind'] == 'cost' else case['kind']
        own, cost = configured[variant]
        if cost['multiplier'] != case.get('multiplier', 1):
            raise ValueError(f"Cost multiplier differs from case {case['key']}")
        sources[case['key']] = own
        case['cost_scenario'] = cost
        case['source_sha256'] = hashlib.sha256(own.encode('utf-8')).hexdigest()
    save(manifest)
    for case in manifest['cases']:
        strategy = api('/strategies', {'name':'验证ETF · '+case['key'],'source':sources[case['key']]})
        case['strategy_id'] = strategy['id']
        case['revision_id'] = strategy['revision_id']
        extras = dict(case['extras'])
        if case['kind']=='control':
            extras['earliest'] = max(case['start'], '2019-05-29')
        case['submitted_extras'] = extras
        save(manifest)
        request = {'revision_id':case['revision_id'],'start_date':case['start'],'end_date':case['end'],
                   'initial_cash':500000,'frequency':'day','benchmark':'000300.XSHG','extras':extras,
                   'data_mode':'prepared','reference_date':'2026-10-12',
                   'data_requirements':{'securities':POOL+['000300.XSHG'],'warmup_bars':case['bars']}}
        run = api('/runs', request)
        case['run_id'] = run['id']
        case['status'] = run['status']
        save(manifest)
        print('SUBMITTED', case['key'], run['id'], flush=True)
    monitor()

def monitor():
    manifest = json.loads((OUT/'manifest.json').read_text(encoding='utf-8'))
    if any('run_id' not in c for c in manifest['cases']):
        raise RuntimeError('Partial submission requires investigation; do not silently resubmit')
    last = None
    while True:
        pending = []
        for case in manifest['cases']:
            if case.get('status') in ['SUCCEEDED','FAILED','CANCELLED','INTERRUPTED']:
                continue
            run = api('/runs/'+case['run_id'])
            case['status'] = run['status']
            if run.get('error'): case['error'] = run['error']
            if run['status']=='SUCCEEDED':
                case['finished_at'] = run['finished_at']
            elif run['status'] in ['RUNNING','QUEUED']:
                pending.append(case)
        save(manifest)
        state = [(c['key'],c['status']) for c in manifest['cases']]
        if state != last:
            print('STATUS', json.dumps(state), flush=True)
            last = state
        if not pending:
            print('ALL TERMINAL', flush=True)
            return
        time.sleep(5)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['submit','monitor'])
    args=parser.parse_args()
    submit() if args.action=='submit' else monitor()
