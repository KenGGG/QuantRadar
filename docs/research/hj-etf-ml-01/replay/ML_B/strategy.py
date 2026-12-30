"""Offline ML exit account. Native fills/cash/fees, saved models only."""
import builtins as _py
import json as _json
import math as _math
S='510500.XSHG'
DATA_REQUIREMENTS={'securities':[S],'warmup_bars':84}

def infer(model,features):
    if model['kind']=='constant':return model['constant']
    x=model['intercept']+_py.sum((features[k]-mean)/scale*coef for k,mean,scale,coef in zip(model['features'],model['mean'],model['scale'],model['coef']))
    return 1/(1+_math.exp(-_py.max(-40,_py.min(40,x)))) if model['kind']=='logistic' else x

def initialize(context):
    context.p=dict(context.run_params['extras']);context.entry_index=None;context.pending=False
    context.income=0.;context.peak=1.;context.last_high=None;context.event_id=None
    set_universe([S]);set_option('avoid_future_data',True);set_option('use_real_price',True);set_option('order_volume_ratio',.01)
    set_slippage(FixedSlippage(.001));set_order_cost(OrderCost(open_tax=0,close_tax=0,open_commission=.0003,close_commission=.0003,min_commission=5),type='fund')
    run_daily(on_open,time='09:30');run_daily(on_close,time='15:00')

def position(context):
    p=context.portfolio.positions.get(S)
    return p if p and p.total_amount>0 else None

def on_open(context):
    today=str(context.current_dt.date());p=position(context)
    if p:
        for a in context.p['actions']:
            if a['date']==today:context.income+=p.total_amount*float(a.get('cash_per_share',0))
    if p and context.pending:
        order_target(S,0);return
    if not p:
        context.entry_index=None;context.pending=False
        event=context.p['entries'].get(today)
        if event:
            context.event_id=event['event_id'];context.entry_model=str(today[:4]);context.entry_features=event['features'];context.horizon=event['horizon']
            order_target_value(S,context.portfolio.available_cash*.99)
            log.info('ML_ENTRY '+_json.dumps({'event_id':context.event_id,'date':today,'horizon':context.horizon}))

def on_close(context):
    p=position(context)
    if not p:return
    today=str(context.current_dt.date());i=context.p['sessions'].index(today)
    if context.entry_index is None:
        context.entry_index=i;context.notional=p.total_amount*p.avg_cost;context.income=0.;context.peak=1.;context.last_high=i
    close=float(get_price(S,end_date=context.current_dt,count=1,fields=['close'],fq='none').iloc[-1].close)
    wealth=(p.total_amount*close+context.income)/context.notional
    if wealth>context.peak:context.last_high=i
    context.peak=_py.max(context.peak,wealth);age=i-context.entry_index+1;nohigh=i-context.last_high
    rule=context.p['case'];reason=None;expiry=False
    if rule!='fixed20' and wealth<=.92:reason='initial_stop'
    if rule in ['fixed20','fixed60','ML_A']:
        cap=20 if rule=='fixed20' else 60 if rule=='fixed60' else context.horizon
        if age>=cap:reason='known_expiry';expiry=True
    elif rule=='nohigh10' and nohigh>=10:reason=reason or 'no_new_high'
    elif rule=='trail5' and wealth<=context.peak*.95:reason=reason or 'trailing5'
    elif rule=='ML_B':
        model=context.p['models'].get(context.entry_model,{}).get('B',{})
        f=dict(context.entry_features,**context.p['technical'][today],age=age,profit=wealth-1,peak_profit=context.peak-1,from_peak=wealth/context.peak-1,nohigh=nohigh)
        if model:
            up5=infer(model['y_up_5'],f);up=infer(model['y_up_10'],f);down=infer(model['y_down_10'],f)
            log.info('ML_PRED '+_json.dumps({'event_id':context.event_id,'date':today,'fold':context.entry_model,'p_up5':up5,'p_up10':up,'p_down10':down,'age':age,'wealth':wealth}))
            risk=context.p['risk']
            if up<risk['min_predicted_win']:reason=reason or 'ML_low_up_probability'
            elif down>risk['max_predicted_down_probability']:reason=reason or 'ML_down_risk'
        elif nohigh>=10:reason=reason or 'fallback_nohigh10'
    if reason and not context.pending:
        context.pending=True
        log.info('ML_EXIT '+_json.dumps({'event_id':context.event_id,'date':today,'reason':reason,'age':age,'expiry_close':expiry}))
        if expiry:order_target(S,0)
