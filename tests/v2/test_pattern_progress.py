from quantradar2.pattern_research.progress import progress


def body(stage,status='RUNNING'):
    return dict(stage=stage,status=status,config={'rounds':2},rounds=[{'metrics':{'annual_return':.01},'prediction':{}}],
                matches={'600519.XSHG':[]},logs=[dict(stage=stage,message='actual work')])


def test_draft_does_not_pretend_to_have_executed():
    result=progress(dict(status='DRAFT',stage='TARGET'))
    assert all(p['state']=='waiting' for p in result['steps'])


def test_validation_is_still_backtesting_not_output():
    result=progress(body('VALIDATION'))
    assert result['current_index']==4
    assert result['steps'][4]['state']=='running'
    assert result['steps'][5]['state']=='waiting'


def test_new_iteration_returns_to_hypothesis_and_training():
    result=progress(body('MODEL'))
    assert result['steps'][2]['state']=='running'
    assert result['steps'][3]['state']=='waiting'
    assert result['steps'][4]['state']=='waiting'
    trained=progress(body('TRAIN'))
    assert trained['steps'][3]['state']=='running'
    pending=body('MODEL');pending['active_iteration']=2
    assert progress(pending)['iteration']==2


def test_stop_failure_and_export_have_distinct_states():
    assert progress(body('TRAIN','STOPPED'))['steps'][3]['state']=='paused'
    failed=body('ERROR','FAILED');failed['logs'].insert(0,dict(stage='BACKTEST',message='running'))
    assert progress(failed)['steps'][4]['state']=='failed'
    assert progress(body('OUTPUT','SUCCEEDED'))['steps'][5]['state']=='running'
    assert all(p['state']=='complete' for p in progress(body('COMPLETE','SUCCEEDED'))['steps'])
