"""Create local offline evidence bundles with per-file identities; no publishing."""
from pathlib import Path
import json,hashlib,zipfile,argparse
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/quantradar2/research/hmm-papers'

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--paper',type=int,choices=[1,2],required=True);args=parser.parse_args();paper=args.paper
    required=['stock-model-v2/independent-factor-audit.json','stock-accounts-v2/independent-account-audit.json','industry-accounts-v1/independent-allocation-audit.json','native-run-v3/INDEPENDENT_AUDIT.json','REPLAY-native-run-v3.json'] if paper==1 else [
      'timing-models-v3/independent-model-audit.json','timing-models-v3/independent-account-audit.json','timing-controls-v2/independent-account-audit.json','timing-interpretations-v2/independent-account-audit.json','timing-native-v5/independent-audit.json','REPLAY-timing-native-v5.json']
    for name in required:
        data=json.loads((BASE/name).read_text(encoding='utf-8'))
        assert data.get('passed') or data.get('arithmetic_and_causality_passed'),name
    directories=(['stock-panel-v2','stock-model-v2','stock-accounts-v2','industry-accounts-v1','industry-inputs-v1','native-prepared-v2','native-run-v3'] if paper==1 else [
      'timing-inputs-v1','timing-models-v3','timing-controls-v2','timing-interpretations-v2','timing-append-only-v2','timing-native-prepared-v3','timing-native-v5'])
    rights_audit=BASE/'native-rights-v3/INDEPENDENT_AUDIT.json'
    if paper==1 and rights_audit.is_file():
        rights=json.loads(rights_audit.read_text(encoding='utf-8'))
        assert rights['arithmetic_and_causality_passed'] and rights['independent_rights_lifecycle_checks']>0
        directories.append('native-rights-v3')
    if paper==1:
        for folder in ['native-label-stable-v1','native-label-stable-rights-v1']:
            native_audit=BASE/folder/'INDEPENDENT_AUDIT.json'
            if native_audit.is_file():
                proof=json.loads(native_audit.read_text(encoding='utf-8'))
                assert proof['arithmetic_and_causality_passed'] and proof['days']==2808
                if folder=='native-label-stable-rights-v1':
                    assert proof['independent_rights_lifecycle_checks']>0
                directories.append(folder)
        stable_audits={
            'stock-model-label-stable-v1':['independent-factor-audit.json'],
            'stock-accounts-label-stable-v1':['independent-account-audit.json'],
            'industry-accounts-label-stable-v1':['independent-account-audit.json','independent-allocation-audit.json'],
        }
        if all((BASE/directory/name).is_file() for directory,names in stable_audits.items() for name in names):
            for directory,names in stable_audits.items():
                for name in names:
                    assert json.loads((BASE/directory/name).read_text(encoding='utf-8'))['passed'],name
                directories.append(directory)
        raw_stable=BASE/'industry-accounts-raw-label-stable-v1'
        raw_audits=('independent-account-audit.json','independent-allocation-audit.json')
        if all((raw_stable/name).is_file() for name in raw_audits):
            for name in raw_audits:
                assert json.loads((raw_stable/name).read_text(encoding='utf-8'))['passed'],name
            directories.append(raw_stable.name)
        fee_audit=BASE/'hedge-round-trip-fee-v1/independent-account-audit.json'
        if fee_audit.is_file():
            assert json.loads(fee_audit.read_text(encoding='utf-8'))['passed']
            directories.append('hedge-round-trip-fee-v1')
        for folder in ['industry-accounts-june2007-v1','industry-accounts-june2007-raw-v1']:
            proxy=BASE/folder
            if (proxy/'result.json').is_file():
                for name in ['independent-account-audit.json','independent-allocation-audit.json']:
                    assert json.loads((proxy/name).read_text(encoding='utf-8'))['passed'],name
                directories.append(folder)
    files={}
    def include(path,archive=None):
        if not path.is_file() or path.suffix in ['.log','.pyc'] or '__pycache__' in path.parts:return
        name=archive or str(path.relative_to(ROOT)).replace('\\','/');files[name]=path
    for directory in directories:
        for path in (BASE/directory).rglob('*'):include(path)
        if directory in ('native-label-stable-v1','native-label-stable-rights-v1'):
            native=BASE/directory
            done=json.loads((native/'DONE.json').read_text(encoding='utf-8'))
            log=native/'backtest.log'
            assert hashlib.sha256(log.read_bytes()).hexdigest()==done['files'][log.name]
            files[log.relative_to(ROOT).as_posix()]=log
    for path in (BASE/'runtime-snapshot').glob('*'):include(path)
    if paper==1:
        include(BASE/'REPLAY-native-rights-v3.json')
        include(BASE/'check_native_rights_holdings.py')
        include(BASE/'RIGHTS_SCREEN_native-label-stable-v1.json')
        include(BASE/'compare_native_rights_stable.py')
        include(BASE/'RIGHTS_SCREEN_native-label-stable-rights-v1.json')
        include(BASE/'RIGHTS_COMPARISON_native-label-stable-rights-v1.json')
        include(BASE/'replay_decile_boundaries.py')
        include(BASE/'stock-decile-boundary-v1/result.json')
        include(BASE/'check_stock_win_counts.py')
        include(BASE/'STOCK_WIN_COUNT_RECONCILIATION.json')
        include(BASE/'check_stock_index_volatility.py')
        include(BASE/'STOCK_INDEX_VOLATILITY_RECONCILIATION.json')
        include(BASE/'check_stock_long_short_turnover.py')
        include(BASE/'STOCK_LONG_SHORT_TURNOVER_RECONCILIATION.json')
        include(BASE/'STOCK_CAGR_CONSTRAINTS.json')
        include(BASE/'check_stock_score_equation.py')
        include(BASE/'STOCK_SCORE_EQUATION_AUDIT.json')
        include(BASE/'check_stock_full_window_benchmark_win.py')
        include(BASE/'STOCK_FULL_WINDOW_BENCHMARK_WIN_AUDIT.json')
        include(BASE/'check_stock_year_win_mapping.py')
        include(BASE/'STOCK_YEAR_WIN_MAPPING_AUDIT.json')
        include(BASE/'check_stock_yearly_annual_mapping.py')
        include(BASE/'STOCK_YEARLY_ANNUAL_MAPPING_AUDIT.json')
        include(BASE/'check_stock_partial_year_annualization.py')
        include(BASE/'STOCK_PARTIAL_YEAR_ANNUALIZATION_AUDIT.json')
        include(BASE/'check_stock_stable_inferred_annual_grid.py')
        include(BASE/'STOCK_STABLE_INFERRED_ANNUAL_GRID.json')
        include(BASE/'check_stock_figure14_equal_weight.py')
        include(BASE/'STOCK_FIG14_EQUAL_WEIGHT_BENCHMARK.json')
        for name in ['check_stock_index_560_grid.py','check_stock_560_account_controls.py',
                     'STOCK_INDEX_560_GRID_RECONCILIATION.json','STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS.json']:
            include(BASE/name)
        include(BASE/'check_stock_560_ledger.py')
        include(BASE/'STOCK_560_LEDGER_CONSTRUCTION.json')
        include(BASE/'check_stock_560_decile_shape.py')
        include(BASE/'STOCK_560_DECILE_SHAPE.json')
        include(BASE/'check_stock_560_account_controls_label_stable.py')
        include(BASE/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS_LABEL_STABLE.json')
        include(BASE/'intake/000905.SH.csv')
        include(BASE/'csi-000905-official-20070201-20180815.json')
        for name in ['prepare_rawfirst.py','fit_rawfirst_2009.py','replay_rawfirst_2009_hedge.py']:
            include(BASE/name)
        for name in ['full_stock_batched.py','fit_fullcov_2009.py','replay_fullcov_2009_hedge.py']:
            include(BASE/name)
        include(BASE/'fit_training_eligibility_2009.py')
        include(BASE/'replay_training_eligibility_2009_hedge.py')
        include(BASE/'replay_unadjusted_return_2009_hedge.py')
        include(BASE/'replay_observed_label_close_2009_hedge.py')
        include(BASE/'STOCK_OBSERVED_LABEL_COUNTS.json')
        for name in ['fit_stock_seed_2009.py','select_stock_seed_likelihood_2009.py',
                     'replay_stock_seed_2009_hedge.py','replay_stock_seed_likelihood_2009_hedge.py']:
            include(BASE/name)
        for directory in ['stock-rawfirst-2009-v1','stock-fullcov-2009-v1','stock-training-eligibility-2009-v1',
                          'stock-unadjusted-return-2009-v1','stock-observed-label-close-2009-v1',
                          'stock-seed-2009-v1','stock-seed-likelihood-2009-v1']:
            diagnostic=BASE/directory
            if (diagnostic/'hedge-result.json').is_file():
                include(diagnostic/'result.json')
                include(diagnostic/'hedge-result.json')
                include(diagnostic/'top-decile-result.json')
                fits=json.loads((diagnostic/'result.json').read_text(encoding='utf-8'))
                dates={fit['date'] for fit in fits}
                assert len(dates)==len(fits)==49
                for date in sorted(dates):
                    score=diagnostic/'scores'/f'{date}.npz'
                    assert score.is_file(),score
                    include(score)
        for path in (BASE/'industry-capital-v1').glob('*'):include(path)
        for path in (BASE/'alias-intake-v1').glob('*.json'):include(path)
        membership=BASE/'stock-membership-2009-v1'
        audit=membership/'audit.json'
        if audit.is_file():
            proof=json.loads(audit.read_text(encoding='utf-8'))
            assert proof['passed'] and proof['decisions']==len(proof['score_hashes'])==49
            for name,identity in proof['score_hashes'].items():
                path=membership/name
                assert hashlib.sha256(path.read_bytes()).hexdigest()==identity
                include(path)
            for path in [audit,membership/'hedge-result.json',BASE/'replay_membership_2009.py',
                         BASE/'replay_membership_2009_hedge.py']:
                include(path)
    else:
        for pattern in ['csi-000300-official-????.json','csi-000300-official-boundary-????.json','CSI300_OFFICIAL_*.json']:
            for path in BASE.glob(pattern):include(path)
        for name in ['TIMING_VIRTUAL_FEE_SENSITIVITY.json','TIMING_FULL_COVARIANCE_SENSITIVITY.json',
                     'TIMING_SEED_SENSITIVITY.json','TIMING_RAW_FEATURE_SENSITIVITY.json',
                     'TIMING_BR_STATE_COUNT_SELECTION_DIAGNOSTIC.json','TIMING_BR_REALIZED_POOL_DIAGNOSTIC.json',
                     'TIMING_BENCHMARK_BOUNDARY_CANDIDATES.json','TIMING_BR_SP500_FIGURE7_SIGNATURES.json',
                     'TIMING_SOURCE_PREPARATION_REPLAY.json','TIMING_BR_POSITIVE_STATE_CONTROL.json',
                     'TIMING_BR_SIGN_LONG_SHORT_CONTROL.json','TIMING_TABLE2_ANNUALIZATION_CONSTRAINTS.json',
                     'TIMING_PUBLISHED_FEE_CAPITAL_BOUNDS.json','TIMING_TABLE3_EXCESS_RETURN_CONSTRAINT.json',
                     'TIMING_TABLE5_MA_TERMINAL_EXPOSURE.json','TIMING_TABLE5_MA_BOUNDARY_RULES.json',
                     'TIMING_BR_PRINTED_VITERBI_SUBSCRIPT.json',
                     'TIMING_BR_CSI300_JOINT_TRADE_SIGNATURE.json','TIMING_BR_SMA_ATR14_SENSITIVITY.json',
                     'TIMING_BR_MACD_LINE_SENSITIVITY.json','TIMING_BR_ATR_MACD_INTERACTION.json',
                     'TIMING_BR_MACD_LINE_REPLAY.json','TIMING_BR_SIGNED_EFFICIENCY20_SENSITIVITY.json',
                     'TIMING_BR_MFI10_SENSITIVITY.json','TIMING_BR20_WINDOW_SENSITIVITY.json',
                     'TIMING_BR_CSI300_WARMUP_EXCLUSION.json','CSI300_QMT_TURNOVER.csv',
                     'CSI300_QMT_TURNOVER_MANIFEST.json','TIMING_BR_MFI_TURNOVER_SENSITIVITY.json',
                     'TIMING_BR_PRIOR_CLOSE_POOL_ORDERING.json','TIMING_TABLE34_ANNUALIZATION_CONSTRAINTS.json',
                     'TIMING_BR_WEEKDAY_PADDING_DIAGNOSTIC.json']:
            include(BASE/name)
    for path in (ROOT/'docs/research/hmm-papers').glob('*'):include(path)
    for pattern in ['scripts/v2_hmm*.py','backend/quantradar2/hmm*.py','examples/v2/hmm*.py','tests/v2/test_hmm*.py']:
        for path in ROOT.glob(pattern):include(path)
    for name in required:include(BASE/name)
    for path in BASE.glob('PAPER*_COMPARISON*.json'):include(path)
    for name in ['STATE_DIAGNOSTICS_BR.json','US_CALENDAR_AUDIT.json','XNYS-2000-2016.json','REAL_EM_PARITY.json','REAL_CONTINUATION_PARITY.json','REGISTRATION.json']:
        include(BASE/name)
    for name in ['pyproject.toml','requirements.lock']:include(ROOT/name)
    for name in ['runtime.py','compat_engine.py','dynamic_prepared.py','prepared.py','qmt_history.py','qmt_files.py']:
        include(ROOT/'backend/quantradar2'/name)
    entry=next(r for r in json.loads((ROOT/'docs/research/hmm-papers/sources.json').read_text(encoding='utf-8')) if r['id']==paper)
    pdf=Path(entry['path']);assert hashlib.sha256(pdf.read_bytes()).hexdigest()==entry['sha256'];include(pdf,f'original/paper{paper}.pdf')
    manifest={'paper':paper,'strict_reproduction_accepted':False,'files':{name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in sorted(files.items())},
      'qualification':'Full-date method diagnostics, explicit differences/gaps, immutable prepared inputs and audited ledgers. Not strict numeric reproduction; no live orders.',
      'replay':'Offline native replay exports match byte-for-byte. Requirements and producing code included; original dataset acquisition is not rerun by opening this archive.'}
    target=BASE/f'paper{paper}-evidence.zip';temporary=BASE/f'paper{paper}-evidence-building.zip'
    with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=4) as archive:
        for name,path in sorted(files.items()):archive.write(path,name)
        archive.writestr('BUNDLE_MANIFEST.json',json.dumps(manifest,indent=2,ensure_ascii=False)+'\n')
        archive.writestr('README.txt','HMM paper reproduction evidence. Read docs/research/hmm-papers/REPORT.md and BUNDLE_MANIFEST.json first.\nStrict numerical reproduction is NOT accepted. Missing data and author conventions are preserved.\nNo credentials, live terminal DB, or orders are included.\n')
    with zipfile.ZipFile(temporary) as archive:
        assert archive.testzip() is None
        for name,identity in manifest['files'].items():assert hashlib.sha256(archive.read(name)).hexdigest()==identity
    temporary.replace(target)
    receipt={'paper':paper,'files':len(files),'bytes':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'all_member_hashes_verified':True}
    (BASE/f'paper{paper}-bundle-receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))

if __name__=='__main__':main()
