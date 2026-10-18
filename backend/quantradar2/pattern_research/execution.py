"""One causal decision function shared by BulletTrade strategy and scan."""
from dataclasses import asdict,dataclass


@dataclass
class State:
    phase: str = 'OBSERVE'
    held_bars: int = 0
    peak_close: float = 0.
    cooldown_left: int = 0
    waiting_bars: int = 0


def decide(state, observation, rules, held=False):
    state=State(**asdict(state))
    score=observation.get('score')
    close=observation.get('close')
    if held:
        state.phase='HOLD';state.held_bars+=1
        if close is not None:state.peak_close=max(state.peak_close,close)
        family=rules.get('exit','fixed')
        exit_now=state.held_bars>=rules.get('max_hold',60)
        if family=='fixed':exit_now|=state.held_bars>=rules.get('hold',20)
        elif family=='ma':exit_now|=close is not None and close<observation.get('ma',close)
        elif family=='trailing':exit_now|=close is not None and close<state.peak_close*(1-rules.get('trail',.08))
        else:raise ValueError('Unknown exit family')
        if exit_now:
            state.phase='EXIT';state.cooldown_left=rules.get('cooldown',5)
            return 'SELL',state
        return 'HOLD',state
    if state.phase=='EXIT':
        state.phase='COOLDOWN';state.held_bars=0;state.peak_close=0
    if state.cooldown_left>0:
        state.cooldown_left-=1;state.phase='COOLDOWN'
        return 'WAIT',state
    if score is not None and score>=rules.get('threshold',.6):
        state.waiting_bars+=1
        if state.waiting_bars<=rules.get('max_wait',3):
            state.phase='ENTRY';return 'BUY',state
        state.phase='COOLDOWN';state.cooldown_left=rules.get('cooldown',5);state.waiting_bars=0
        return 'WAIT',state
    state.phase='OBSERVE';state.waiting_bars=0
    return 'WAIT',state


STRATEGY = '''"""QuantRadar2 fixed research template; predictions contain no future scores."""
from quantradar2.pattern_research.execution import State, decide

DATA_REQUIREMENTS = __REQUIREMENTS__

def initialize(context):
    context.pool = DATA_REQUIREMENTS['securities']
    extras = context.run_params.get('extras', {})
    context.research_rules = extras['rules']
    context.research_schedule = extras['schedule']
    context.research_states = {s:State() for s in context.pool}
    set_universe(context.pool)
    set_option('avoid_future_data', True)
    set_slippage(FixedSlippage(0.001))
    set_order_cost(OrderCost(open_tax=0, close_tax=0.001, open_commission=0.0003,
                            close_commission=0.0003, min_commission=5), type='stock')
    run_daily(research_rebalance, time='09:30')

def research_rebalance(context):
    today = str(context.current_dt.date())
    observations = context.research_schedule.get(today, {})
    decisions = []
    for security in context.pool:
        position = context.portfolio.positions.get(security)
        held = position is not None and position.total_amount > 0
        obs = observations.get(security, {})
        if obs and (obs['as_of'] >= today or obs['trained_until'] >= obs['as_of']):
            raise ValueError('Noncausal research prediction')
        action, state = decide(context.research_states[security],obs,context.research_rules,held)
        context.research_states[security] = state
        if action == 'SELL':
            order_target(security, 0)
        elif action == 'BUY':
            decisions.append((obs['score'],security))
    occupied = sum(1 for p in context.portfolio.positions.values() if p.total_amount > 0)
    slots = max(0,context.research_rules.get('max_positions',3)-occupied)
    for score,security in sorted(decisions,reverse=True)[:slots]:
        value = context.portfolio.total_value * context.research_rules.get('allocation',.9) / context.research_rules.get('max_positions',3)
        order_target_value(security,value)
'''


def source(securities):
    import inspect
    # Freeze the exact shared implementation into each immutable revision.
    prelude='from dataclasses import asdict,dataclass\n'+inspect.getsource(State)+'\n'+inspect.getsource(decide)+'\n'
    template=STRATEGY.replace('from quantradar2.pattern_research.execution import State, decide','')
    return prelude+template.replace('__REQUIREMENTS__',repr(dict(securities=sorted(securities),warmup_bars=84)))


def schedule(panel,predictions):
    result={}
    for row in predictions:
        s=row['security'];frame=panel[s];day=row['as_of'][:10]
        historical=frame.loc[:day]
        if historical.empty:raise ValueError('Prediction lacks source bar')
        obs=dict(row,close=float(historical.close.iloc[-1]),ma=float(historical.close.tail(20).mean()))
        result.setdefault(row['earliest_execution_time'][:10],{})[s]=obs
    return result
