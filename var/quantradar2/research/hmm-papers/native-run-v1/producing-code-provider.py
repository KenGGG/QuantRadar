"""Study-specific offline native provider; no increase to generic UI pool limits."""
import hashlib
import json
from pathlib import Path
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
