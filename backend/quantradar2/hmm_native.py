"""Study-specific offline native provider; no increase to generic UI pool limits."""
import hashlib
import json
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
import pandas as pd

from .dynamic_prepared import DynamicProvider,jq
from .prepared import OfflineConnection
from .qmt_history import StHistory


class HMMNativeProvider(DynamicProvider):
    name='hmm-frozen-qmt-native'
    requires_live_data=False

    def __init__(self,directory):
        self.directory=Path(directory)
        self.manifest=json.loads((self.directory/'manifest.json').read_text(encoding='utf-8'))
        for name,identity in self.manifest['files'].items():
            path=(self.directory/name).resolve()
            if not path.is_relative_to(self.directory.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=identity:
                raise ValueError('Altered HMM native snapshot: '+name)
        self.dataset=json.loads((self.directory/'dataset.json').read_text(encoding='utf-8'))
        self.calendar=pd.DatetimeIndex(self.dataset['calendar'])
        self.symbols=self.dataset['symbols'];self.symbol_index={s:i for i,s in enumerate(self.symbols)}
        self.st=StHistory.from_file(self.directory/'st-transitions.csv')
        self.actions={jq(r['symbol']):r['events'] for r in json.loads(
            (self.directory/'corporate-actions.json').read_text(encoding='utf-8'))['rows']}
        self.indexes={};self._connection=OfflineConnection();self.config={};self.query_audit=[]
        self._tick_callback=None;self._tick_context=None

    def get_fundamentals(self,*args,**kwargs):
        self._connection.fail('HMM native account uses frozen decisions, not financial queries')

    def get_price(self,security,**kwargs):
        requested=kwargs.pop('fields',None)
        fields=list(dict.fromkeys((requested or ['open','high','low','close','volume','money'])+
            ['pre_close','high_limit','low_limit']))
        result=super().get_price(security,fields=fields,**kwargs)
        canonical=jq(security.replace('.XSHG','.SH').replace('.XSHE','.SZ'))
        raw=self._frame(canonical)
        kind=self.dataset['metadata'][canonical]['kind']
        tick=Decimal('.001') if kind=='fund' else Decimal('.01')
        for stamp in result.index:
            day=str(stamp.date())
            reference=Decimal(str(float(result.loc[stamp,'pre_close'])))
            for event in self.actions.get(canonical,[]):
                if event['date']!=day:continue
                prior=raw.loc[raw.index<pd.Timestamp(day),'close'].dropna()
                if prior.empty:continue
                previous=Decimal(str(float(prior.iloc[-1])))
                cash=Decimal(str(event['interest']));rights=Decimal(str(event['allot_num']))
                ratio=Decimal(1)+Decimal(str(event['stock_bonus']))+Decimal(str(event['stock_gift']))+rights
                reference=((previous-cash+rights*Decimal(str(event['allot_price'])))/ratio).quantize(tick,rounding=ROUND_HALF_UP)
            if not reference.is_finite() or reference<=0:continue
            rate=Decimal('.1')
            if kind=='stock':
                if canonical.startswith(('688','689')) or canonical.startswith('30') and day>='2020-08-24':rate=Decimal('.2')
                elif self.st.is_st(canonical.replace('.XSHG','.SH').replace('.XSHE','.SZ'),day):rate=Decimal('.05')
            result.loc[stamp,'high_limit']=float((reference*(1+rate)).quantize(tick,rounding=ROUND_HALF_UP))
            result.loc[stamp,'low_limit']=float((reference*(1-rate)).quantize(tick,rounding=ROUND_HALF_UP))
        return result.loc[:,requested or ['open','high','low','close','volume','money']]
