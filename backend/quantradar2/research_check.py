"""One programmatic eligibility gate. Models cannot waive data requirements."""
from .core.errors import DomainValidationError
import ast
from datetime import datetime
from .data_health import CHINA

UNQUALIFIED={
    'get_fundamentals':'Historical financial publication/revision semantics are unverified',
    'get_financial_data':'Historical financial publication/revision semantics are unverified',
    'get_index_stocks':'Historical index membership is unverified',
    'get_all_securities':'Historical universe/delisted coverage is unverified',
    'get_industry':'Historical industry membership is unverified',
    'get_industry_stocks':'Historical industry membership is unverified',
    'get_extras':'Historical ST/status coverage is unverified',
}


def assess(source,request,plan=None):
    report={'checked_at':datetime.now(CHINA).isoformat(),'status':'pending','requirements':[],
            'limitations':[],'reasons':[],'data_cutoff':None,
            'next_step':'Clarify requirements or prepare and validate the exact experiment data'}
    try:tree=ast.parse(source)
    except SyntaxError:
        report['reasons']=['Strategy syntax does not permit data requirement identification'];return report
    aliases={}
    for node in ast.walk(tree):
        if isinstance(node,ast.ImportFrom):
            for alias in node.names:aliases[alias.asname or alias.name]=alias.name
    calls=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Call):
            name=node.func.id if isinstance(node.func,ast.Name) else node.func.attr if isinstance(node.func,ast.Attribute) else ''
            calls.append(aliases.get(name,name))
    requirements=sorted(set(calls)&set(UNQUALIFIED))
    if set(calls)&{'get_index_stocks','get_fundamentals'}:
        from .dynamic_plan import plan as dynamic_plan
        try: dynamic=dynamic_plan(source,request.get('benchmark'))
        except ValueError as error:
            report.update(status='blocked',reasons=[str(error)]);return report
        if dynamic is not None:
            remaining=set(requirements)-{'get_index_stocks','get_fundamentals'}
            declared=set(request.get('research_requirements',[]))
            supported={'daily_price','trade_calendar','security_metadata','corporate_actions',
                       'historical_financial','historical_constituents','historical_st'}
            if remaining or declared-supported:
                report.update(status='blocked',reasons=['尚未接入的动态数据需求：'+', '.join(sorted(remaining|(declared-supported)))]);return report
            if request.get('execution_model')!='daily_open_approximation' or request.get('frequency','day')!='day':
                report.update(status='blocked',requirements=requirements,
                    reasons=['历史动态选股请明确选择“日线开盘近似成交”；真实分钟准备尚未接入']);return report
            from .dynamic_prepared import LIMITATIONS
            if dynamic.get('financial_profile'):
                from .qmt_quarterly import LIMITATIONS
            report.update(status='limited',requirements=['historical_constituents','historical_financial','historical_st','daily_price'],
                indexes=dynamic['indexes'],limitations=LIMITATIONS,final_check_required=True,
                next_step='Prepare frozen QMT historical universe, publication-aligned financials and daily prices')
            return report
    declared=request.get('research_requirements',[])
    known={'daily_price','trade_calendar','security_metadata','corporate_actions','historical_financial',
           'historical_constituents','historical_st','historical_industry','tick'}
    if set(declared)-known:
        report['reasons']=['Unknown declared research requirement'];return report
    unsupported=set(declared)-{'daily_price','trade_calendar','security_metadata','corporate_actions'}
    if unsupported:
        report.update(status='blocked',requirements=sorted(unsupported),reasons=['Unqualified requirement: '+n for n in sorted(unsupported)])
        return report
    if requirements:
        report.update(status='blocked',requirements=requirements,reasons=[UNQUALIFIED[n] for n in requirements],
                      next_step='Supply verified historical data or create a separate current cross-sectional study; do not change this goal automatically')
        return report
    if request.get('frequency','day')!='day':
        report.update(status='blocked',reasons=['Minute preparation is not qualified']);return report
    if plan is None:
        try:
            from .auto_plan import resolve_requirements
            plan,_=resolve_requirements(source,request.get('data_requirements'),request.get('extras'),request.get('benchmark'))
        except (ValueError,TypeError,SyntaxError) as error:
            report['reasons']=[str(error)];return report
    if not plan or not plan.get('securities'):
        report['reasons']=['Research securities could not be determined'];return report
    report.update(status='limited',requirements=['daily_price','trade_calendar','security_metadata','corporate_actions'],
                  securities=plan['securities'],start_date=request.get('start_date'),end_date=request.get('end_date'),
                  warmup_bars=plan['warmup_bars'],
                  limitations=['Fixed security pool only; no whole-market or historical-universe inference',
                               'Historical price limits use existing engine estimates; historical ST is unqualified'],
                  next_step='Prepare exact data and perform final checks before any backtest executes',
                  final_check_required=True)
    return report


def require(report):
    if report['status'] in {'blocked','pending'}:
        raise DomainValidationError('Data check '+report['status']+': '+'; '.join(report['reasons']))
    return report


def prepared_check(dataset,request,plan):
    """Validate actual stored inputs, never mutate prices or fill missing bars."""
    from .prepared import decode_frame,dates
    if dataset.get('kind')=='historical_equity':
        reasons=[]
        if dataset.get('execution_model')!='daily_open_approximation': reasons.append('Dynamic execution approximation missing')
        if not dataset.get('metadata') or not dataset.get('calendar'): reasons.append('Dynamic snapshot incomplete')
        return {'status':'blocked' if reasons else 'limited','stage':'prepared','reasons':reasons,
                'limitations':dataset.get('limitations',[]),'source':'frozen QMT historical equity files',
                'missing_files':dataset.get('missing',[]),'securities':len(dataset.get('symbols',[]))}
    report={'checked_at':datetime.now(CHINA).isoformat(),'status':'limited','stage':'prepared',
            'requirements':['daily_price','trade_calendar','security_metadata','corporate_actions'],
            'reasons':[],'limitations':['Fixed-pool observation; historical ST and exact price limits remain unqualified'],
            'securities':[],'data_cutoff':None,'data_updated_at':None,
            'data_prepared_at':dataset.get('acquired_at'),
            'data_source':'existing prepared experiment attachment; file-reader units are not substituted'}
    calendar=dataset.get('calendar',[])
    run_days=[d for d in calendar if request['start_date']<=d<=request['end_date']]
    if not run_days:report['reasons'].append('No verified trading calendar for run interval')
    for symbol in sorted(set(plan['securities']+([request['benchmark']] if request.get('benchmark') else []))):
        try:
            frame=decode_frame(dataset['prices'][symbol]['raw'])
            metadata=dataset['info'][symbol]
            first_info=metadata.get(run_days[0],{}) if run_days else {}
            listed=str(first_info.get('start_date') or '')[:10] if isinstance(first_info,dict) else ''
            expected=[d for d in run_days if not listed or d>=listed]
            present=set(str(d.date()) for d in dates(frame))
            gaps=sorted(set(expected)-present)
            if gaps:report['reasons'].append(symbol+': missing prepared sessions (listing/suspension not established): '+','.join(gaps[:5]))
            if any(d not in metadata for d in run_days):report['reasons'].append(symbol+': missing date-specific metadata')
            if not isinstance(dataset['events'].get(symbol),list):report['reasons'].append(symbol+': corporate actions unavailable')
            before=frame.loc[dates(frame)<__import__('pandas').Timestamp(request['start_date'])]
            if len(before)<plan['warmup_bars']:
                report['limitations'].append(symbol+': shorter pre-run history; existing cash warmup behavior retained')
            if frame[['open','high','low','close','volume','money']].isna().any().any():
                report['reasons'].append(symbol+': null prepared market fields')
            cutoff=str(dates(frame).max().date()) if not frame.empty else None
            report['securities'].append({'security':symbol,'data_cutoff':cutoff,'gap_dates':gaps,
                                         'pre_run_bars':len(before)})
        except (KeyError,ValueError,TypeError) as error:report['reasons'].append(symbol+': invalid prepared input: '+str(error))
    cutoffs=[s['data_cutoff'] for s in report['securities'] if s['data_cutoff']]
    report['data_cutoff']=min(cutoffs) if cutoffs else None
    if report['reasons']:report['status']='blocked'
    return report
