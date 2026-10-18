"""Run actual isolated Qlib operators against the production formula adapter.

Only data/cache/logging imports are replaced. Numerical operator classes execute
unchanged from the fixed reference wheel; no Qlib service or platform is started.
"""
import ast
import hashlib
import json
from pathlib import Path
import re
import sys
import types
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.pattern_research.features import compute, WINDOWS
REF = ROOT/'var/research-v2/qlib-reference/qlib'


def load(path, namespace):
    class Imports(ast.NodeTransformer):
        def visit_ImportFrom(self,node):
            return None if node.level else node
    tree = ast.parse(path.read_text(encoding='utf-8'))
    tree.body = [node for node in tree.body if isinstance(node,(ast.ClassDef, ast.FunctionDef))]
    tree = Imports().visit(tree)
    exec(compile(tree,str(path),'exec'),namespace)


def main():
    import abc
    from typing import Union,List,Type
    from scipy.stats import percentileofscore
    ns = dict(abc=abc,np=np,pd=pd,Union=Union,List=List,Type=Type,
              percentileofscore=percentileofscore,
              get_module_logger=lambda *args:types.SimpleNamespace(warning=lambda *a:None))
    load(REF/'data/base.py',ns)
    # Bypass only provider/cache plumbing, not numerical expressions.
    ns['Expression'].load = lambda self,instrument,start,end,*args:self._load_internal(instrument,start,end,*args)
    load(REF/'data/ops.py',ns)
    ns['QlibDataLoader'] = object
    load(REF/'contrib/data/loader.py',ns)
    rng = np.random.default_rng(811)
    c = 30+rng.normal(0,.2,240).cumsum()
    frame = pd.DataFrame(dict(open=c-.1,high=c+.3,low=c-.4,close=c,
                              volume=rng.integers(0,1000,240)))
    frame.loc[20:23,'volume']=0
    ns['Feature']._load_internal = lambda self,instrument,start,end,*args:frame[self._name].copy()
    config = dict(kbar={},price=dict(windows=[0],feature=['OPEN','HIGH','LOW']),
                  rolling=dict(windows=list(WINDOWS),include=['ROC','MA','STD','MAX','LOW','QTLU','QTLD','RSV','VMA','VSTD']))
    expressions,names = ns['Alpha158DL'].get_feature_config(config)
    pinned = dict(QlibDataLoader=object)
    load(ROOT/'var/research-v2/upstream/qlib/qlib/contrib/data/loader.py',pinned)
    assert pinned['Alpha158DL'].get_feature_config(config)==(expressions,names)
    actual = compute(frame)
    rows = []
    for expr,name in zip(expressions,names):
        code = re.sub(r'\$(\w+)',r"Feature('\1')",expr)
        # Development-only evaluation of fixed, audited upstream formulas.
        expected = eval(code,dict(ns,__builtins__={}
                                 )).load('reference',0,len(frame)-1,'day')
        np.testing.assert_allclose(actual[name],expected,rtol=1e-10,atol=1e-12,equal_nan=True)
        rows.append(dict(name=name,expression=expr,max_abs_error=float((actual[name]-expected).abs().max())))
    assert set(names)==set(actual.columns)
    evidence = dict(reference='pyqlib==0.9.7',method='actual upstream operator classes; provider/cache imports replaced',
                    reference_hashes={str(p.relative_to(REF)):hashlib.sha256(p.read_bytes()).hexdigest()
                                      for p in [REF/'data/ops.py',REF/'data/base.py',REF/'contrib/data/loader.py']},
                    rtol=1e-10,atol=1e-12,features=rows)
    target=ROOT/'var/research-v2/feature-parity.json'
    target.write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    print(f'PASS {len(rows)} features against actual Qlib operators')


if __name__=='__main__':
    main()
