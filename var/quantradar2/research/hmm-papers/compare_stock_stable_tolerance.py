from pathlib import Path
import json
base=Path(__file__).resolve().parent
files={'old':'PAPER1_COMPARISON_JUNE2007_PROXY.json','stable':'PAPER1_COMPARISON_LABEL_STABLE_JUNE2007_PROXY.json'}
result={}
for label,file in files.items():
    data=json.loads((base/file).read_bytes())
    comparable=[r for r in data['targets'] if r['status'] in ('different','matched_display_precision') and r['metric'].endswith('_pct')]
    result[label]={'counts':data['counts'],'comparable_pct':len(comparable),'within_half_pp':sum(abs(r['difference_display_units'])<=.5 for r in comparable)}
print(result)

