"""Dependency-free MCP stdio bridge to the local QuantRadar research API."""
import json
import re
import sys
import urllib.error
from v2_research import request

ID={'type':'string','pattern':'^[0-9a-f]{32}$'}


def tool(name,description,properties=None,required=None):
    return dict(name=name,description=description,inputSchema=dict(type='object',properties=properties or {},required=required or [],additionalProperties=False))


TOOLS=[
    tool('check_research_data','Programmatic data eligibility and limitations; models cannot waive blocks.',{'study_id':ID},['study_id']),
    tool('list_research','List research questions and recorded notes.'),
    tool('get_research','Read all experiments and notes. Call check_research_data before proposing a run; do not waive or remove required data.',{'study_id':ID},['study_id']),
    tool('create_experiment','Create an ETF parameter experiment; preserves a fixed revision and dates.',
         {'study_id':ID,'label':{'type':'string'},'reason':{'type':'string'},'parameters':{'type':'object'},'submission_key':{'type':'string'}},['study_id','label','reason','parameters','submission_key']),
    tool('run_experiment','Idempotently queue an experiment and return its run id.',{'experiment_id':ID},['experiment_id']),
    tool('get_result','Read run state and independently calculated metrics.',{'experiment_id':ID},['experiment_id']),
    tool('record_analysis','Save an evidence-linked research conclusion and next step.',
         {'study_id':ID,'conclusion':{'type':'string'},'next_step':{'type':'string'},'experiment_ids':{'type':'array','items':ID}},['study_id','conclusion','next_step','experiment_ids']),
    tool('get_report','Read the complete Markdown research handoff including failures.',{'study_id':ID},['study_id']),
]


def call(name,args):
    definition=next((t for t in TOOLS if t['name']==name),None)
    if not definition:raise ValueError('Unknown tool')
    schema=definition['inputSchema']
    if not isinstance(args,dict) or set(args)-set(schema['properties']) or set(schema['required'])-set(args):
        raise ValueError('Invalid tool arguments')
    for key,value in args.items():
        expected=schema['properties'][key]['type']
        if expected=='string' and not isinstance(value,str) or expected=='object' and not isinstance(value,dict) or expected=='array' and not isinstance(value,list):
            raise ValueError('Invalid argument type')
        if key.endswith('_id') and not re.fullmatch('[0-9a-f]{32}',value):raise ValueError('Invalid id')
    if name=='list_research':return request('/research')
    if name=='check_research_data':return request('/research/'+args['study_id']+'/data-check')
    if name in {'get_research','get_report'}:return request('/research/'+args['study_id']+('/report' if name=='get_report' else ''))
    if name=='create_experiment':return request('/research/'+args['study_id']+'/experiments',{k:v for k,v in args.items() if k!='study_id'})
    if name=='record_analysis':return request('/research/'+args['study_id']+'/notes',dict({k:v for k,v in args.items() if k!='study_id'},author='hermes'))
    if name=='run_experiment':return request('/research/experiments/'+args['experiment_id']+'/run',{})
    return request('/research/experiments/'+args['experiment_id']+'/result')


def dispatch(message):
    if 'id' not in message:return None
    response=dict(jsonrpc='2.0',id=message['id'])
    method=message.get('method');params=message.get('params',{})
    try:
        if method=='initialize':result=dict(protocolVersion=params.get('protocolVersion','2024-11-05'),capabilities={'tools':{}},serverInfo={'name':'quantradar-research','version':'1.0.0'})
        elif method=='ping':result={}
        elif method=='tools/list':result={'tools':TOOLS}
        elif method=='tools/call':
            try:result={'content':[{'type':'text','text':call(params['name'],params.get('arguments',{}))}]}
            except (ValueError,KeyError,urllib.error.URLError) as error:
                result={'isError':True,'content':[{'type':'text','text':str(error)}]}
        else:return dict(response,error={'code':-32601,'message':'Method not found'})
        return dict(response,result=result)
    except (KeyError,TypeError,ValueError):return dict(response,error={'code':-32602,'message':'Invalid params'})


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stdin,'reconfigure'):sys.stdin.reconfigure(encoding='utf-8')
    for line in sys.stdin:
        try:
            message=json.loads(line)
            response=dispatch(message) if isinstance(message,dict) else {'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Invalid request'}}
        except ValueError:response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if response is not None:print(json.dumps(response,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
