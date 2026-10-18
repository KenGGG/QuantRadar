"""Behavioral comparison with the actual pinned RD-Agent source classes."""
import ast
import __future__
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.pattern_research.contracts import Hypothesis,ExperimentFeedback,Trace


def main():
    path=ROOT/'var/research-v2/upstream/rdagent/rdagent/core/proposal.py'
    tree=ast.parse(path.read_text(encoding='utf-8'))
    tree.body=[n for n in tree.body if isinstance(n,ast.ClassDef) and n.name in ['Hypothesis','ExperimentFeedback']]
    ns={'Feedback':object}
    exec(compile(tree,str(path),'exec',flags=__future__.annotations.compiler_flag),ns)
    fields=['hypothesis','reason','concise_reason','concise_observation','concise_justification','concise_knowledge']
    upstream=ns['Hypothesis'](*fields);adapted=Hypothesis(*fields)
    assert vars(upstream)==vars(adapted) and str(upstream)==str(adapted)
    for decision in [True,False]:
        a=ns['ExperimentFeedback']('evidence',decision=decision,code_change_summary='changed features')
        b=ExperimentFeedback('evidence',decision=decision,code_change_summary='changed features')
        assert bool(a)==bool(b) and str(a)==str(b)
    trace=Trace();trace.record(dict(hypothesis='h1'),ExperimentFeedback('low score',False))
    trace.record(dict(hypothesis='h2'),ExperimentFeedback('improvement',True))
    assert trace.dag_parent==[(),(0,)]
    assert trace.get_sota_hypothesis_and_experiment()[0]=='h2'
    (ROOT/'var/research-v2/contract-parity.json').write_text(json.dumps(dict(
        commit='484776c211e4fbbeef03e0ec00d6bbee7362a4f4',hypothesis_fields=True,
        feedback_bool_and_string=True,single_parent_trace=True)),encoding='utf-8')
    print('PASS RD-Agent source object behavior and adapted trace')


if __name__=='__main__':main()
