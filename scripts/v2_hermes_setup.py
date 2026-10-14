"""Register the local research MCP with the installed Hermes configuration."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]


def server_config():
    return {'command':str(ROOT/'.venv-v2/Scripts/python.exe'),
            'args':['-B',str(ROOT/'scripts/v2_research_mcp.py')],
            'tools':{'include':['list_research','get_research','create_experiment','run_experiment','get_result','record_analysis','get_report']}}


def configure(path):
    import yaml
    path=Path(path)
    if not path.is_file():raise ValueError('Hermes config does not exist')
    config=yaml.safe_load(path.read_text(encoding='utf-8')) or {}
    servers=config.setdefault('mcp_servers',{})
    if not isinstance(servers,dict):raise ValueError('Hermes mcp_servers must be a mapping')
    current=server_config()
    if servers.get('quantradar_research')==current:return {'configured':True,'changed':False}
    backup=path.with_name(path.name+'.quantradar-backup-'+datetime.now().strftime('%Y%m%d%H%M%S'))
    shutil.copy2(path,backup)
    servers['quantradar_research']=current
    pending=path.with_suffix('.quantradar.tmp')
    pending.write_text(yaml.safe_dump(config,allow_unicode=True,sort_keys=False),encoding='utf-8')
    pending.replace(path)
    return {'configured':True,'changed':True,'backup':str(backup),'server':'quantradar_research'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=Path(os.environ.get('LOCALAPPDATA',''))/'hermes/config.yaml')
    parser.add_argument('--print-only',action='store_true')
    args=parser.parse_args()
    print(json.dumps(server_config() if args.print_only else configure(args.config),indent=2))
