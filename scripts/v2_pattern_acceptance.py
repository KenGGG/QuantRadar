"""Run the bounded research coordinator against the existing live FIFO worker."""
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.api import create_app


def main():
    app=create_app(worker=False)
    service=app.state.pattern_automation
    body=service.create({},'arv2-acceptance-20261017-validated')
    if body['status']=='SUCCEEDED' and 'sealed_trend_baseline' not in body.get('validation',{}):
        service.update(body['id'],status='INTERRUPTED')
    service.start(body['id'])
    print('SESSION',body['id'],flush=True)
    previous=None
    while service.thread.is_alive():
        current=service.get(body['id'])
        if current['logs'] and current['logs'][-1]!=previous:
            previous=current['logs'][-1];print(json.dumps(previous,ensure_ascii=False),flush=True)
        time.sleep(1)
    current=service.get(body['id'])
    print(json.dumps(dict(id=body['id'],status=current['status'],error=current['error']),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
