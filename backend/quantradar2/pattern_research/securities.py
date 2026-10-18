"""Display-only security names. Never used to choose historical training universes."""
import re
import time
import threading


class SecurityCatalog:
    def __init__(self,runtime):
        self.runtime=runtime;self.names={};self.loaded=False;self.remote_at=float('-inf');self.lock=threading.RLock()

    @staticmethod
    def name(info,security):
        for field in ['display_name','InstrumentName','name']:
            value=info.get(field)
            if isinstance(value,str) and value.strip() and value.strip()!=security.split('.')[0]:
                return value.strip()
        return None

    def cached(self):
        with self.lock:
            if self.loaded:return self.names
            from ..offline_validation import latest_prepared
            from ..prepared import load_snapshot
            identity=latest_prepared(self.runtime)
            if identity:
                dataset,_=load_snapshot(self.runtime.run_dir(identity)/'prepared')
                for security,dates in dataset.get('info',{}).items():
                    info=next(reversed(dates.values()),{})
                    name=self.name(info,security)
                    if name:self.names[security]=name
            self.loaded=True
            return self.names

    @classmethod
    def decode(cls,payload):
        """Display-only adapter for the current directory's implicit index.

        The service returns a leading security column in each record while its
        columns list describes only metadata. Do not apply this convention to
        price/history readers or treat this current directory as a PIT universe.
        """
        columns=payload.get('columns');records=payload.get('records')
        if payload.get('dtype')!='dataframe' or not isinstance(columns,list) or not isinstance(records,list):
            raise ValueError('证券名称目录格式不正确')
        names={}
        for row in records:
            if not isinstance(row,list) or len(row)!=len(columns)+1:
                raise ValueError('证券名称目录缺少明确的代码索引')
            security=str(row[0]).replace('.SH','.XSHG').replace('.SZ','.XSHE')
            if not re.fullmatch(r'\d{6}\.(XSHG|XSHE)',security):continue
            name=cls.name(dict(zip(columns,row[1:])),security)
            if name:names[security]=name
        return names

    def search(self,query=''):
        query=query.strip();self.cached()
        if len(query)>=2 and time.monotonic()-self.remote_at>3600:
            from dotenv import dotenv_values
            from ..provider import ResearchQmtProvider
            config=dotenv_values(self.runtime.data_config)
            if config.get('QMT_SERVER_TOKEN'):
                with self.lock:
                    if time.monotonic()-self.remote_at>3600:
                        provider=ResearchQmtProvider(dict(host='127.0.0.1',port=int(config.get('QMT_SERVER_PORT',58621)),token=config['QMT_SERVER_TOKEN']))
                        try:
                            payload=provider._connection.request('data.get_all_securities',dict(types='stock',date=None))
                            self.names.update(self.decode(payload))
                            self.remote_at=time.monotonic()
                        finally:provider._connection.close()
        return [dict(security=s,name=n) for s,n in sorted(self.names.items()) if not query or query.lower() in (s+' '+n).lower()][:40]
