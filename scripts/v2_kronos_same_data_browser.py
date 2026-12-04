"""Read-only real API/browser verification of the completed Kronos comparison."""
import argparse
import hashlib
import json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[1]
DOCS=ROOT/'docs/research/china-etf-policy/kronos-same-data'
OUT=ROOT/'var/china-etf-policy/kronos-same-data-v1/browser'
IDENTITY='kronos-same-data-comparison'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',default='http://127.0.0.1:7242')
    args=parser.parse_args();OUT.mkdir(parents=True,exist_ok=True)
    package=json.loads((DOCS/'RESULT.json').read_text(encoding='utf-8'))
    assert package['audit']['passed'] and package['native']['audit']['passed'] and package['gpu_replay']['passed']
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport=dict(width=1440,height=1000));errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        response=page.request.get(args.url+'/api/v2/report-reproduction/reports/'+IDENTITY)
        assert response.status==200
        report=response.json()
        assert len(report['steps'])==7 and len(report['evidence_files'])==4
        assert '历史诊断' in report['status_label'] and report['actual_return'] is None
        for link,name in zip(report['evidence_files'],['REPORT.md','RESULT.json','protocol.json','accounts.csv']):
            result=page.request.get(args.url+link['url'])
            assert result.status==200
            assert hashlib.sha256(result.body()).hexdigest()==hashlib.sha256((DOCS/name).read_bytes()).hexdigest()
        page.goto(args.url+'/?section=reproduction&report='+IDENTITY,wait_until='networkidle')
        expect(page.get_by_role('heading',name=report['title'],exact=True)).to_be_visible()
        expect(page.get_by_text('10 万元',exact=True)).to_be_visible()
        expect(page.get_by_text('权重晚于回测日期',exact=False).first).to_be_visible()
        for item in package['native']['accounts']:
            if item['model']=='trained' and item['cost_bps']==20:
                identity=item['symbol'].lower().replace('.','-')
                content=page.locator('#report-step-'+identity).inner_text()
                assert f"{item['annual_return']*100:.2f}%" in content
                assert f"{item['max_drawdown']*100:.2f}%" in content
        assert page.locator('.comparison-step').count()==7
        page.screenshot(path=str(OUT/'desktop.png'))
        page.set_viewport_size(dict(width=390,height=844))
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        page.screenshot(path=str(OUT/'mobile.png'))
        page.get_by_role('button',name='返回研报列表',exact=True).click()
        expect(page.locator('.report-list-card').filter(has_text=report['title'])).to_be_visible()
        assert not errors,errors
        (OUT/'result.json').write_text(json.dumps(dict(passed=True,url=args.url,real_api=True,
            fixture_free=True,models=2,indexes=7,account_downloads_verified=4,
            numerical_comparison=True,training_time_warning_visible=True,
            mobile_no_overflow=True,no_mutations=True,page_errors=errors),indent=2)+'\n',encoding='utf-8')
        browser.close()
    print('Real same-data Kronos comparison: numbers, evidence downloads, desktop/mobile passed.')


if __name__=='__main__':main()
