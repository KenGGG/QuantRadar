"""Resolve bounded historical equity universes without executing user code."""
import ast
import re

CODE = re.compile(r'\d{6}\.(?:XSHG|XSHE)$')


def plan(source, benchmark=None):
    tree = ast.parse(source)
    constants = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name): constants.setdefault(target.id, set()).add(node.value.value)
    def literal(node):
        if isinstance(node, ast.Constant): return node.value
        if isinstance(node, ast.Name) and len(constants.get(node.id, ())) == 1:
            return next(iter(constants[node.id]))
        raise ValueError('历史动态选股的指数代码需为可静态识别的代码；请使用字面量或固定变量')
    indexes = set(); dynamic = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call): continue
        name = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, 'attr', '')
        if name == 'get_index_stocks':
            dynamic = True
            arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in {'index_symbol', 'index_id'}), None)
            index = literal(arg)
            if not isinstance(index, str) or not CODE.fullmatch(index): raise ValueError('Invalid historical index code')
            indexes.add(index)
        if name == 'get_all_securities':
            raise ValueError('全市场证券主表尚未接入；目前动态选股支持历史指数成分池')
        if name == 'get_fundamentals': dynamic = True
    if not dynamic: return None
    if not indexes: raise ValueError('财务选股需要可确定的历史指数范围；当前没有指定 get_index_stocks 指数')
    fixed = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
             and isinstance(node.value, str) and CODE.fullmatch(node.value)} - indexes
    if benchmark: fixed.add(benchmark)
    from .qmt_quarterly import FEATURES, PROFILE
    requested = {node.value.id + '.' + node.attr for node in ast.walk(tree)
                 if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)}
    if requested.intersection(FEATURES):
        return {'kind': 'historical_equity', 'version': 2, 'indexes': sorted(indexes),
                'securities': sorted(fixed | indexes), 'warmup_bars': 220,
                'financial_profile': PROFILE, 'financial_fields': FEATURES}
    return {'kind': 'historical_equity', 'version': 1, 'indexes': sorted(indexes),
            'securities': sorted(fixed), 'warmup_bars': 60,
            'financial_fields': ['market_cap', 'pb_ratio', 'inc_return', 'ocf_to_revenue']}
