"""Read-only HMM paper evidence adapter; never fits models or contacts QMT."""
from .core.errors import NotFoundError
from pathlib import Path
from functools import lru_cache
import hashlib,json
import pandas as pd

PAPERS={'hmm-stock-selection':1,'hmm-market-timing':2}
TITLES={1:'再探西蒙斯投资之道：基于隐马尔科夫模型的选股策略研究',2:'基于隐马尔科夫模型的市场指数量化择时研究'}

@lru_cache(maxsize=128)
def _cached(path,modified):return json.loads(Path(path).read_text(encoding='utf-8'))
def read(path,default=None):return _cached(str(path),path.stat().st_mtime_ns) if path.is_file() else default
def base(root, runtime_root=None):return (runtime_root or root/'var/quantradar2')/'research/hmm-papers'

STABLE_STOCK_ACCOUNTS = 'stock-accounts-label-stable-v1'
STABLE_INDUSTRY_ACCOUNTS = 'industry-accounts-label-stable-v1'
STABLE_RAW_INDUSTRY_ACCOUNTS = 'industry-accounts-raw-label-stable-v1'


def stable_stock_audited(study):
    proof = read(study/'stock-model-label-stable-v1/independent-factor-audit.json', {})
    return (proof.get('passed') and proof.get('audited_decisions') == 562
            and proof.get('label_rule') == 'relative-32eps-v1')


def stable_industry_audited(study,folder):
    return bool(read(study/folder/'independent-allocation-audit.json', {}).get('passed'))


def stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns


@lru_cache(maxsize=32)
def _digest(path, signature):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=32)
def _native_metrics(daily_path, daily_stamp, trades_path, trades_stamp):
    daily=pd.read_csv(daily_path);value=daily.total_value
    ret=float(value.iloc[-1]/100000.-1);peak=value.cummax().clip(lower=100000.)
    trades=pd.read_csv(trades_path) if trades_stamp is not None else pd.DataFrame()
    metrics={'return_pct':ret*100,'drawdown_pct':float((value/peak-1).min()*100),'ending_cny':float(value.iloc[-1]),
      'fees_cny':float(trades.cost.sum()) if 'cost' in trades else 0.,'fills':len(trades),
      'annual_pct':float(((1+ret)**(250/len(daily))-1)*100),'annualization':'250 sessions compound; native ETF separate from index actual-calendar CAGR'}
    return metrics


def accounts(root,paper,runtime_root=None):
    study=base(root,runtime_root);rows=[];paths={}
    def add(identity,label,market,kind,metrics,directory,*,mode=None,future=False,qualified=True,variant=None):
        rows.append({'id':identity,'label':label,'market':market,'kind':kind,'mode':mode,'metrics':metrics,
          'future_information':future,'arithmetic_audited':qualified,'strict_reproduction_accepted':False})
        paths[identity]=(directory,variant)
    if paper==1:
        for folder,kind in [('stock-accounts-v2','理论账户'),('industry-accounts-v1','行业缺口诊断'),
                            ('industry-accounts-june2007-v1','行业临时填补情景'),
                            ('industry-accounts-june2007-raw-v1','行业原始因子排序情景'),
                            ('hedge-round-trip-fee-v1','往返千二费率诊断'),
                            (STABLE_STOCK_ACCOUNTS,'稳定标签理论账户'),
                            (STABLE_INDUSTRY_ACCOUNTS,'稳定标签行业代理账户'),
                            (STABLE_RAW_INDUSTRY_ACCOUNTS,'稳定标签行业原始排序账户')]:
            result=read(study/folder/'result.json',{})
            audited=bool(read(study/folder/'independent-account-audit.json',{}).get('passed'))
            stable=folder in (STABLE_STOCK_ACCOUNTS,STABLE_INDUSTRY_ACCOUNTS,STABLE_RAW_INDUSTRY_ACCOUNTS)
            if stable and (not audited or not stable_stock_audited(study)
                           or folder!=STABLE_STOCK_ACCOUNTS and not stable_industry_audited(study,folder)):
                continue
            labels={'long_short':'最高档／最低档多空 · 零成本','buffered_long':'持仓保留多头 · 买卖各千二','buffered_index_hedge':'持仓保留＋实际中证500对冲 · 买卖各千二','CSI500_INDEX':'实际中证500指数','equal_eligible_universe':'合格成员等权对照'}
            for record in result.get('accounts',[]):
                name=record['id'];label=labels.get(name,name)
                if folder=='hedge-round-trip-fee-v1':
                    label={'industry_float_june2007_proxy_hedge_round_trip_fee':'流通市值行业中性',
                           'industry_total_june2007_proxy_hedge_round_trip_fee':'总市值行业中性',
                           'buffered_index_hedge_round_trip_fee':'非行业中性'}[name]+' · 指数对冲 · 单边千一'
                if name.startswith('decile'):label='因子第'+name[6:]+'档 · 零成本'
                if name.startswith('industry_') and folder!='hedge-round-trip-fee-v1':
                    policy='六月末分类代理' if '_june2007_proxy' in name else '未知留现金'
                    label=('流通市值' if '_float_' in name else '总市值')+'行业分配 · '+policy+('＋指数对冲' if name.endswith('_hedge') else '')
                identity=name
                if folder in ('industry-accounts-june2007-raw-v1',STABLE_RAW_INDUSTRY_ACCOUNTS):
                    identity=name+'_raw_rank'
                    label+=' · 原始因子排序'
                if stable:
                    identity+='_label_stable'
                    label+=' · 稳定标签'
                add(identity,label,'CSI500',kind,record['metrics'],study/folder/name,qualified=audited)
        native=[('native-next-open',study/'native-run-v3','实际股票 · 下一开盘 · 整手／T+1')]
        rights=study/'native-rights-v3'
        if read(rights/'INDEPENDENT_AUDIT.json',{}).get('independent_rights_lifecycle_checks',0)>0:
            native.append(('native-rights-subscription',rights,'实际股票 · 两笔配股全额认购情景'))
        for identity,folder,label,requires_rights in (
                ('native-next-open-label-stable','native-label-stable-v1','实际股票 · 稳定标签 · 下一开盘 · 整手／T+1',False),
                ('native-rights-subscription-label-stable','native-label-stable-rights-v1',
                 '实际股票 · 稳定标签 · 配股全额认购情景',True)):
            directory=study/folder
            audit=read(directory/'INDEPENDENT_AUDIT.json',{})
            if (audit.get('arithmetic_and_causality_passed') and audit.get('days')==2808
                    and audit.get('decisions')==562
                    and (not requires_rights or audit.get('independent_rights_lifecycle_checks',0)>0)):
                native.append((identity,directory,label))
    else:
        result=read(study/'timing-models-v3/result.json',{})
        audited=bool(read(study/'timing-models-v3/independent-account-audit.json',{}).get('passed'))
        for r in result.get('records',[]):
            for mode,v in r.get('variants',{}).items():
                label=f"{r['market']} · {','.join(r['features'])} · {r['states']}状态 · {mode}"
                add(r['id']+'-'+mode,label,r['market'],'HMM理论账户',v['metrics'],study/'timing-models-v3'/r['id'],mode=mode,future=mode=='oracle',qualified=audited,variant=mode)
        for folder,kind in [('timing-controls-v2','对照账户'),('timing-interpretations-v2','公式歧义诊断'),
                            ('timing-append-only-v2','动态状态池仅增不减诊断')]:
            audited=bool(read(study/folder/'independent-account-audit.json',{}).get('passed'))
            for r in read(study/folder/'result.json',{}).get('records',[]):
                add(r['id'],r['id'],r['market'],kind,r['metrics'],study/folder/r['id'],future=r.get('future_information',False),qualified=audited)
        native=[('ETF-'+mode,study/'timing-native-v5'/mode,'510300实际ETF · '+mode) for mode in ['static','dynamic','oracle']]
    for name,directory,label in native:
        if not (directory/'DONE.json').is_file():continue
        daily_path = directory/'daily_records.csv'
        trades_path = directory/'trades.csv'
        metrics = dict(_native_metrics(daily_path, stamp(daily_path), trades_path,
                                       stamp(trades_path) if trades_path.is_file() else None))
        proof=read(directory/'INDEPENDENT_AUDIT.json',{}) if paper==1 else read(directory.parent/'independent-audit.json',{})
        add(name,label,'CSI500' if paper==1 else 'CSI300','原生实际份额',metrics,directory,future=name=='ETF-oracle',qualified=bool(proof.get('arithmetic_and_causality_passed') or proof.get('passed')))
    return rows,paths

def add_benchmark_grid(study, targets):
    controls = read(study/'STOCK_INDEX_560_GRID_ACCOUNT_CONTROLS.json', {})
    official = controls.get('official_benchmark')
    if not isinstance(official, dict):
        return
    grid_file = study/'STOCK_INDEX_560_GRID_RECONCILIATION.json'
    grid = read(grid_file, {})
    matches = grid.get('display_matches', [])
    if len(matches) != 1:
        return
    sample = matches[0]
    provenance = official.get('provenance', {})
    if not isinstance(sample, dict) or not isinstance(provenance, dict):
        return
    periods = grid.get('paper', {}).get('periods')
    if (provenance.get('start'), provenance.get('end'), provenance.get('periods')) != (
        sample.get('start'), sample.get('end'), periods
    ) or periods != 560:
        return
    sources = {
        'grid_sha256': grid_file,
        'qmt_sha256': study/'intake/000905.SH.csv',
        'official_sha256': study/'csi-000905-official-20070201-20180815.json',
    }
    for key, path in sources.items():
        if not path.is_file() or _digest(path, stamp(path)) != provenance.get(key):
            return
    annual = official['annualized_49_pct']
    for target in targets:
        if target.get('row') != '中证500' or target['table'] not in ('table1', 'table3', 'table5'):
            continue
        volatility = official['volatility_49_pct' if target['table'] == 'table1' else 'volatility_24_5_pct']
        values = {'return_pct': official['compound_pct'], 'annual_pct': annual,
                  'volatility_pct': volatility, 'information_ratio': annual/volatility,
                  'drawdown_pct': official['drawdown_pct'], 'win_pct': official['win_pct']}
        value = values.get(target['metric'])
        if value is None:
            continue
        difference = value-target['displayed_value']
        target['benchmark_grid'] = {'local_value': value, 'difference_display_units': difference,
            'matches_display': abs(difference) <= target['tolerance_display_units']+1e-12,
            'start': sample['start'], 'end': sample['end'], 'periods': periods,
            'source': '中证指数公司冻结日线 · 每五个交易日收盘采样'}


def overview(root,paper,runtime_root=None):
    if paper not in [1,2]:raise NotFoundError(paper)
    study=base(root,runtime_root)
    if paper==1:
        comparison=read(study/'PAPER1_COMPARISON_WITH_INDUSTRY_YEARLY_ANNUAL.json',None)
        if comparison is None:
            comparison=read(study/'PAPER1_COMPARISON_WITH_INDUSTRY_BENCHMARK_WINS.json',None)
        if comparison is None:
            comparison=read(study/'PAPER1_COMPARISON_WITH_INDUSTRY.json',{})
    else:
        comparison=read(study/'PAPER2_COMPARISON_BR.json',{})
    rows,paths=accounts(root,paper,runtime_root)
    targets=[dict(t) for t in comparison.get('targets',comparison.get('comparison',[]))]
    for t in targets:
        if t['status']=='diagnostic_not_comparable':t['reason']='历史行业仍缺97个成员交易日；未知／无合格股票的行业预算留现金。仅为完整日期诊断，不能直接验收原文行业结果。'
        elif t['status']=='unavailable':t['reason']='部分预设组合无闭合交易，胜率／评分未定义，或模型退化；保留空值，见特征筛选明细。'
        elif paper==2 and t['metric']=='annual_pct':t['reason']='本地采用实际日历年复利；原文年化数值与标准口径不一致。'
    if paper==1:
        add_benchmark_grid(study, targets)
        account_ids={row['id'] for row in rows}
        if {'long_short_label_stable','industry_float_june2007_proxy_hedge_label_stable'} <= account_ids:
            stable=read(study/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_YEARLY_ANNUAL.json',None)
            if stable is None:
                stable=read(study/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY_BENCHMARK_WINS.json',None)
            if stable is None:
                stable=read(study/'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY.json',{})
            stable_by_id={row['id']:row for row in stable.get('targets',[])}
            for target in targets:
                alternative=stable_by_id.get(target['id'])
                if alternative is not None:
                    target['stable_label']={key:alternative[key] for key in ('local_value','status',
                        'diagnostic_local_value','diagnostic_difference','difference_display_units') if key in alternative}
        tolerance_source=read(study/'PAPER1_COMPARISON_JUNE2007_PROXY_YEARLY_ANNUAL.json',None)
        if tolerance_source is None:
            tolerance_source=read(study/'PAPER1_COMPARISON_JUNE2007_PROXY_BENCHMARK_WINS.json',None)
        if tolerance_source is None:
            tolerance_source=read(study/'PAPER1_COMPARISON_JUNE2007_PROXY.json',comparison)
        factor=read(study/'stock-model-v2/result.json',{})
        diagnostic={'ic':[{'date':r['date'],'value':r.get('rank_IC'),'iterations':r['iterations']} for r in factor.get('records',[])],
          'deciles':[{'label':r['label'],'return_pct':r['metrics']['return_pct']} for r in rows if r['id'].startswith('decile')]}
    else:
        tolerance_source=comparison
        diagnostic={'states':read(study/'STATE_DIAGNOSTICS_BR.json',{}).get('series',[])}
    comparable_percentages=[t for t in tolerance_source.get('targets',tolerance_source.get('comparison',[]))
                            if t['metric'].endswith('_pct') and t['status'] in ('different','matched_display_precision')
                            and t.get('local_value') is not None]
    tolerance_by_id={t['id']:abs(t['local_value']-t['displayed_value'])<=0.5
                     for t in comparable_percentages}
    for target in targets:
        target['within_provisional_percentage_tolerance']=tolerance_by_id.get(target['id'])
    near=sum(tolerance_by_id.values())
    tolerance_note=(f'暂以 0.5 个百分点筛查可比百分比指标，{near}/{len(comparable_percentages)} 项在范围内。'
                    '不可比、未定义及其他单位的指标单独核对。')
    return {'paper':paper,'title':TITLES[paper],'strict_reproduction_accepted':False,'counts':comparison.get('counts',{}),
      'comparisons':targets,'accounts':rows,'diagnostic':diagnostic,'feature_screen':comparison.get('feature_screen',[]),
      'local_selected_features':comparison.get('locally_selected_features'),'pool_comparison':comparison.get('published_pool_cardinalities_not_forced',[]),
      'notes':[tolerance_note]+(['完整2007-02-01—2018-08-15；562次滚动训练均达预设正向收敛阈值。',
        '理论账户同日收盘调仓；原生账户下一交易日开盘、实际份额。两者分别展示。',
        '行业归类仍有97个成员交易日缺失；行业诊断保留未知预算现金，不作为原文完整行业结果。',
        ('两笔配股全额认购情景以首个缴款日扣款，待上市股份于上市日转入可卖持仓。作者认购口径待核。'
         if any(r['id']=='native-rights-subscription' for r in rows) else '原生持仓涉及两次配股，基线未模拟认购。'),
        '日线成交、限价估算及历史权益版本仍有资格限制。'] if paper==1 else [
        '原始国内外训练／测试日期；240个预设组合中238个有效、2个退化失败。',
        '评分中的无闭合交易胜率保留未定义；没有特征满足全部12个有效评分，不以论文六特征冒充本地筛选结果。',
        '本页使用已审计的意愿指标 BR 修正版。旧版 AR 情景单独留存。oracle 使用未来信息。',
        '论文要求每日移除不再合格的状态。仅增不减账户用于反事实对照。',
        '按原文权重和表2均值线性计分，无法重建表1得分。改用累计收益与平仓次数会缩小差距，主筛选仍使用原文列出的年化收益。',
        '六特征取自国内2014—2016筛选；美国2007—2016为回顾验证，不是事前完全未见样本外。',
        '本地年化为实际日历年复利。表4标普500年化与累计收益除以2518÷250吻合；表5国内均线和k-means与累计收益除以1094÷365相容。',
        '表3和表5的国内HMM年化与累计收益除以约3.128相容；冻结沪深300测试窗为733个交易日，该除数的来源待核实。',
        '指数连续份额和510300实际份额分别展示。']),
      'download_zip':f'/api/v2/hmm-papers/{paper}/export'}

def account_file(root,paper,identity,kind,runtime_root=None):
    _,paths=accounts(root,paper,runtime_root)
    if identity not in paths or kind not in ['daily','trades','states']:raise NotFoundError(identity)
    directory,variant=paths[identity]
    if variant:name=variant+'-'+kind+'.csv'
    elif (directory/'DONE.json').is_file():name={'daily':'daily_records.csv','trades':'trades.csv','states':'selection_audit.json'}[kind]
    else:name=kind+'.csv'
    path=directory/name
    if not path.is_file():raise NotFoundError(kind)
    return path

def series(root,paper,identity,runtime_root=None):
    frame=pd.read_csv(account_file(root,paper,identity,'daily',runtime_root))
    column='nav' if 'nav' in frame else 'total_value'
    values=frame[column] if column=='nav' else frame[column]/100000.
    return {'id':identity,'points':[{'date':str(d)[:10],'nav':float(v)} for d,v in zip(frame.date,values)],
      'files':{k:f'/api/v2/hmm-papers/{paper}/accounts/{identity}/files/{k}' for k in ['daily','trades']}}

def source(root,identity):
    paper=PAPERS[identity];entry=next(r for r in read(root/'docs/research/hmm-papers/sources.json',[]) if r['id']==paper)
    path=Path(entry['path'])
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('Original PDF missing or altered')
    return path

def reports(root,runtime_root=None):
    if not (root/'docs/research/hmm-papers/sources.json').is_file():return []
    rows=[]
    for identity,paper in PAPERS.items():
        view=overview(root,paper,runtime_root)
        rows.append({'id':identity,'title':TITLES[paper],'institution':'广发证券' if paper==1 else '厦门大学学报','published_date':'2018',
          'adapter':'paper','hmm_paper':paper,'scope':'完整原区间方法诊断与逐项差异；严格数值复现未通过。优先使用现有大QMT数据。',
          'source_api':f'/api/v2/report-reproduction/reports/{identity}/source','export_api':view['download_zip'],
          'study':{'status_label':'已运行 · 存在数值差异与资格缺口','metrics':[{'label':'显示数值目标','value':str(len(view['comparisons']))},
            {'label':'本地账户','value':str(len(view['accounts']))},{'label':'严格数值复现','value':'未通过'}]},
          'steps':[{'id':'method','title':'原文方法与本地执行','original':['按原文训练、测试区间和已披露模型规则复现；未披露约定独立标注。'],
            'local':view['notes'],'status':'different','verified':True,'difference':'核算通过不等于论文数值已复现。','evidence':view['counts']}],
          'reported_return':None})
    return rows
