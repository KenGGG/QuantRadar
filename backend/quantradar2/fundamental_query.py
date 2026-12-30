"""Small typed JoinQuant query DSL, evaluated only against frozen local tables."""
from dataclasses import dataclass
import operator
import pandas as pd
from .qmt_quarterly import FEATURES as QUARTERLY_FEATURES

FIELDS = {
    'valuation': {'code', 'market_cap', 'pb_ratio', 'capitalization'},
    'indicator': {'code', 'inc_return', 'ocf_to_revenue', 'adjusted_profit', 'roe'},
    'income': {'code', 'operating_revenue', 'net_profit', 'np_parent_company_owners'},
    'balance': {'code', 'equities_parent_company_owners'},
    'cash_flow': {'code', 'net_operate_cash_flow'},
}
for _field in QUARTERLY_FEATURES:
    _table, _name = _field.split('.')
    FIELDS[_table].add(_name)


@dataclass(eq=False, frozen=True)
class Field:
    table: str
    name: str

    @property
    def key(self):
        return 'code' if self.name == 'code' else self.table + '.' + self.name

    def __gt__(self, value): return Predicate(self, 'gt', value)
    def __ge__(self, value): return Predicate(self, 'ge', value)
    def __lt__(self, value): return Predicate(self, 'lt', value)
    def __le__(self, value): return Predicate(self, 'le', value)
    def __eq__(self, value): return Predicate(self, 'eq', value)
    def __ne__(self, value): return Predicate(self, 'ne', value)
    def in_(self, values): return Predicate(self, 'in', tuple(values))
    def asc(self): return Sort(self, True)
    def desc(self): return Sort(self, False)


@dataclass(frozen=True)
class Predicate:
    field: Field
    op: str
    value: object

    def evaluate(self, frame):
        left = frame[self.field.key]
        right = frame[self.value.key] if isinstance(self.value, Field) else self.value
        if self.op == 'in': return left.isin(right)
        return getattr(operator, self.op)(left, right).fillna(False)


@dataclass(frozen=True)
class Sort:
    field: Field
    ascending: bool


class Table:
    def __init__(self, name): self.name = name
    def __getattr__(self, name):
        if name not in FIELDS[self.name]:
            raise ValueError('尚未支持的财务字段：' + self.name + '.' + name)
        return Field(self.name, name)


class Query:
    def __init__(self, fields, predicates=(), sorts=(), count=None):
        if not fields or not all(isinstance(f, Field) for f in fields):
            raise ValueError('query requires supported financial fields')
        if len({f.name for f in fields}) != len(fields):
            raise ValueError('query contains ambiguous duplicate column names')
        self.fields, self.predicates, self.sorts, self.count = tuple(fields), tuple(predicates), tuple(sorts), count

    def filter(self, *conditions):
        if not all(isinstance(p, Predicate) for p in conditions):
            raise ValueError('Unsupported financial query condition')
        return Query(self.fields, self.predicates + conditions, self.sorts, self.count)

    def order_by(self, *sorts):
        sorts = tuple(Sort(s, True) if isinstance(s, Field) else s for s in sorts)
        if not all(isinstance(s, Sort) for s in sorts): raise ValueError('Unsupported financial query order')
        return Query(self.fields, self.predicates, sorts, self.count)

    def limit(self, count):
        if type(count) is not int or not 0 <= count <= 20000: raise ValueError('Invalid query limit')
        return Query(self.fields, self.predicates, self.sorts, count)

    def execute(self, frame):
        result = frame
        for predicate in self.predicates:
            result = result.loc[predicate.evaluate(result)]
        if self.sorts:
            result = result.sort_values([s.field.key for s in self.sorts],
                    ascending=[s.ascending for s in self.sorts], kind='stable', na_position='last')
        if self.count is not None: result = result.head(self.count)
        return result.loc[:, [f.key for f in self.fields]].rename(columns={f.key: f.name for f in self.fields}).reset_index(drop=True)


def query(*fields): return Query(fields)


def namespace():
    return dict(query=query, **{name: Table(name) for name in FIELDS})
