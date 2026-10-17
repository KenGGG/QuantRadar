"""Small session-local capture using the existing audited QMT provider."""
import hashlib
import json
from pathlib import Path
import pandas as pd
from .learning import identity


def capture(runtime, securities, start, end, directory):
    from dotenv import dotenv_values
    from ..provider import ResearchQmtProvider
    from ..prepared import encode_frame,decode_frame
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    path=directory/'market.json'
    spec=dict(securities=sorted(securities),start=start,end=end,fq='pre',fields=['open','high','low','close','volume','money','paused'])
    marker=directory/'market-sha256.txt'
    if path.exists():
        if not marker.exists() or hashlib.sha256(path.read_bytes()).hexdigest()!=marker.read_text():
            raise ValueError('Session market cache identity changed')
        body=json.loads(path.read_bytes())
        if body['spec']!=spec:raise ValueError('Session data specification differs')
    else:
        config=dotenv_values(runtime.data_config)
        if not config.get('QMT_SERVER_TOKEN'):raise ValueError('Missing existing data-service credentials')
        provider=ResearchQmtProvider(dict(host='127.0.0.1',port=int(config.get('QMT_SERVER_PORT',58621)),token=config['QMT_SERVER_TOKEN']))
        try:
            calendar=[str(pd.Timestamp(d).date()) for d in provider.get_trade_days(start_date=start,end_date=end)]
            frames={}
            for s in securities:
                frame=provider.get_price(s,start_date=start,end_date=end,frequency='daily',fields=spec['fields'],fq='pre')
                frame.index=pd.DatetimeIndex(frame.index).normalize()
                frames[s]=encode_frame(frame)
            body=dict(spec=spec,calendar=calendar,frames=frames,acquired_at=pd.Timestamp.now(tz='UTC').isoformat(),
                      source='existing ResearchQmtProvider',scope='fixed securities; historical universe/ST unqualified')
            content=json.dumps(body,allow_nan=False).encode()
            pending=path.with_suffix('.tmp');pending.write_bytes(content);pending.replace(path)
            marker.write_text(hashlib.sha256(content).hexdigest())
        finally:
            provider._connection.close()
    panel={s:decode_frame(f) for s,f in body['frames'].items()}
    return panel,dict(spec=spec,calendar=body['calendar'],acquired_at=body['acquired_at'],sha256=marker.read_text(),scope=body['scope'])
