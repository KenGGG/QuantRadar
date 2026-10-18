from quantradar2.pattern_research.execution import State,decide,source


def test_entry_hold_exit_cooldown_and_retry_window():
    rules=dict(threshold=.6,exit='trailing',trail=.1,max_hold=90,cooldown=2,max_wait=2)
    action,s=decide(State(),dict(score=.8,close=10),rules)
    assert (action,s.phase)==('BUY','ENTRY')
    action,s=decide(s,dict(score=.1,close=12),rules,held=True)
    assert action=='HOLD' and s.peak_close==12
    action,s=decide(s,dict(score=.9,close=10),rules,held=True)
    assert (action,s.phase)==('SELL','EXIT')
    for _ in range(2):
        action,s=decide(s,dict(score=.9,close=10),rules)
        assert action=='WAIT'
    assert decide(s,dict(score=.9,close=10),rules)[0]=='BUY'
    # Reject repeated unfilled entries after the explicit waiting limit.
    s=State()
    for _ in range(2):
        action,s=decide(s,dict(score=.8),rules)
        assert action=='BUY'
    assert decide(s,dict(score=.8),rules)[0]=='WAIT'


def test_state_is_pure_and_template_uses_shared_decision():
    s=State()
    decide(s,dict(score=.9),dict(threshold=.5))
    assert s==State()
    code=source(['600519.XSHG'])
    compile(code,'research-template','exec')
    namespace={};exec(code,namespace)
    # The exported strategy freezes the exact shared function, rather than a
    # mutable import that would silently change earlier strategy revisions.
    action,state=namespace['decide'](namespace['State'](),dict(score=.9),dict(threshold=.5))
    assert action=='BUY' and state.phase=='ENTRY'
