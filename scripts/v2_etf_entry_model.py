"""Actual bounded entry review; only development aggregates leave workspace."""
import json
from v2_etf_entry_research import OUT
from quantradar2.hermes import analyze
p=OUT/'models/development-review';p.mkdir(parents=True,exist_ok=True)
trace=json.loads((OUT/'SEQUENTIAL_TRACE.json').read_text())
evidence=dict(task='Review the registered sequential entry experiments using DEVELOPMENT aggregates only. Do not request or infer historical-review results. Assess trade/exposure gates, uncertainty and whether to keep original baseline or either frozen candidate for further research. Return parameters with candidate only. Explain falsifiable mechanism and whether the five families are exhausted; do not claim formal qualification or optimization success. Existing authorization covers the three sequential research stages. Cooldown anchors accepted signals, not exits. Model stop ends this bounded entry search, not the authorized exit stage.',trace=trace,candidates={'baseline':'original20/2/60/any','return':'20/1.5/40/down','risk':'20/1.5/80/down'},prior_history_seen=True,formal_qualified=False)
(p/'MINIMIZED_EVIDENCE.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
if not (p/'response.json').exists():
    response=analyze(json.dumps(evidence),p,allowed={'candidate':['baseline','return','risk']},timeout=180)
    (p/'response.json').write_text(json.dumps(response,ensure_ascii=False,indent=2),encoding='utf-8')
print('Model feedback saved')
