"""Exercise the actual completed QuantRadar run, its labels and downloads."""
import argparse,json
from pathlib import Path
import pandas as pd
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/quantradar2/research/small-three-positive/browser'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('run_id');args=ap.parse_args();OUT.mkdir(exist_ok=True)
    run=ROOT/'var/quantradar2/runs'/args.run_id
    daily=pd.read_csv(run/'daily_records.csv');total=(daily.total_value.iloc[-1]/100000-1)*100
    base='http://127.0.0.1:7242';url=base+'/?run='+args.run_id;errors=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(url,wait_until='networkidle')
        expect(page.get_by_text('日线近似回测 · 按开盘价模拟成交',exact=True)).to_be_visible()
        expect(page.locator('.jq-headline-metric').first.locator('strong')).to_have_text(f'{total:.4f}%',timeout=30000)
        expect(page.get_by_role('img',name='策略和基准收益、每日盈亏及持仓市值')).to_be_visible()
        page.screenshot(path=str(OUT/'desktop.png'),full_page=True)
        page.get_by_role('button',name='导出 ▾',exact=True).click()
        with page.expect_download() as download:
            page.get_by_role('link',name='approximation.json',exact=True).click()
        dest=OUT/'downloaded-approximation.json';download.value.save_as(dest)
        approximation=json.loads(dest.read_text(encoding='utf-8'))
        assert approximation['execution_model']=='daily_open_approximation'
        assert any('沪深A股' in value for value in approximation['limitations'])
        report=page.context.new_page();report.goto(base+'/api/v2/runs/'+args.run_id+'/report',wait_until='load')
        expect(report.get_by_text('日线近似回测',exact=False).first).to_be_visible()
        report.screenshot(path=str(OUT/'native-report.png'),full_page=True);report.close()
        page.set_viewport_size({'width':390,'height':844});page.goto(url,wait_until='networkidle')
        expect(page.get_by_text('日线近似回测 · 按开盘价模拟成交',exact=True)).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        page.screenshot(path=str(OUT/'mobile.png'),full_page=True)
        assert not errors,errors
        browser.close()
    result={'run_id':args.run_id,'url':url,'desktop':True,'mobile':True,'daily_approximation_label':True,
            'actual_metric_matched_csv':True,'artifact_download':True,'native_report_label':True,'browser_errors':errors,'status':'PASSED'}
    (OUT/'ACCEPTANCE.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result))

if __name__=='__main__':main()
