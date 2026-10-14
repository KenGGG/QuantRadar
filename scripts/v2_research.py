"""JSON-file entry point for the personal research loop; no extra dependencies."""
import argparse
import json
from pathlib import Path
import sys
import urllib.request
import urllib.error


def request(path, body=None, base='http://127.0.0.1:7242'):
    data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if body is not None else None
    req = urllib.request.Request(base+'/api/v2'+path, data=data, headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.read().decode('utf-8')
    except urllib.error.HTTPError as error:
        detail=error.read().decode('utf-8')
        raise ValueError('QuantRadar HTTP '+str(error.code)+': '+detail) from error


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://127.0.0.1:7242')
    sub=parser.add_subparsers(dest='action',required=True)
    sub.add_parser('list')
    for name in ['study','experiment','note']:
        command=sub.add_parser(name);command.add_argument('file',type=Path)
        if name!='study':command.add_argument('study_id')
    for name in ['run','result','report']:
        command=sub.add_parser(name);command.add_argument('id')
    args=parser.parse_args()
    body=json.loads(args.file.read_text(encoding='utf-8-sig')) if hasattr(args,'file') else None
    paths={'list':'/research','study':'/research'}
    if args.action=='experiment':path='/research/'+args.study_id+'/experiments'
    elif args.action=='note':path='/research/'+args.study_id+'/notes'
    elif args.action in ['run','result']:path='/research/experiments/'+args.id+'/'+args.action
    elif args.action=='report':path='/research/'+args.id+'/report'
    else:path=paths[args.action]
    print(request(path, {} if args.action=='run' else body, args.base))


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    main()
