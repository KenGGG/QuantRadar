"""Isolated, loopback-only data center with local research workers, no live orders."""
from pathlib import Path
import argparse
import os
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=7268)
    args=parser.parse_args()
    if not 1024<=args.port<=65535 or args.port in (5174,7242,7258,58621):
        parser.error('Choose an unoccupied port outside existing services.')
    preview=ROOT/'var/qdata1'
    if not (preview/'web/v2.html').is_file():
        parser.error('Build with npm.cmd --prefix frontend run build -- --outDir ../var/qdata1/web')
    data_config=Path(os.environ.get('QUANTRADAR2_DATA_CONFIG', ROOT/'var/quantradar2/data-service.env'))
    storage=preview/'runtime'
    storage.mkdir(parents=True,exist_ok=True)
    os.environ['QUANTRADAR2_RUNTIME']=str(storage)
    os.environ['QUANTRADAR2_DATA_CONFIG']=str(storage/'no-legacy-connection.env')
    os.environ['LOG_DIR']=str(storage/'logs')
    import uvicorn
    from quantradar2.api import create_app
    from quantradar2.runtime import Runtime
    app=create_app(Runtime.from_env(), worker=True, ui_build=preview/'web',
                   hub_runtime=Runtime(storage,data_config))
    uvicorn.run(app,host='127.0.0.1',port=args.port,access_log=False)


if __name__=='__main__':
    main()
