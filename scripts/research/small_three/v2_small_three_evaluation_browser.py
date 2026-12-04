"""Real QuantRadar evaluation page, actual figures and exported cost ledger."""
import json,sys,zipfile
from pathlib import Path
import pandas as pd
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'var/quantradar2/research/small-three-positive-evaluation/browser'

def main():
    OUT.mkdir(exist_ok=True);errors=[]
    base='http://127.0.0.1:7242';endpoint=base+'/api/v2/strategy-evaluations/small-three-positive'
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':1000});page=context.new_page()
        page.on('pageerror',lambda e:errors.append(str(e)))
        data=context.request.get(endpoint).json();assert data['status']=='COMPLETED' and len(data['cases'])==11
        cases={c['id']:c for c in data['cases']}
        page.goto(base+'/?section=strategy-evaluation',wait_until='networkidle')
        expect(page.get_by_role('heading',name='小盘三正：收益归因与执行压力')).to_be_visible()
        expect(page.get_by_text('全部完成',exact=True)).to_be_visible()
        expect(page.locator('.eval-cards strong').first).to_have_text(f"{cases['baseline']['return_pct']:.2f}%")
        controls=page.locator('.ant-tabs-tabpane-active .ant-table-row')
        expect(controls).to_have_count(3)
        for identity in ['baseline','etf_equal_hold','etf_original_funding']:
            expect(page.locator(f'.ant-tabs-tabpane-active tr[data-row-key="{identity}"]')).to_contain_text(f"{cases[identity]['annual_pct']:.2f}%")
        expect(page.get_by_role('img',name='原策略、ETF组合与压力场景收益曲线').locator('polyline')).to_have_count(3)
        page.screenshot(path=str(OUT/'comparison-desktop.png'),full_page=True)
        option=page.get_by_role('checkbox',name='佣金3倍',exact=True)
        option.locator('..').locator('..').click()
        expect(option).to_be_checked()
        expect(page.get_by_role('img',name='原策略、ETF组合与压力场景收益曲线').locator('polyline')).to_have_count(4)
        page.get_by_role('tab',name='股票 / ETF净利润归因',exact=True).click()
        for item in data['attribution_groups']:
            expect(page.locator(f'.ant-tabs-tabpane-active tr[data-row-key="{item["group"]}"]')).to_contain_text(f"{item['net_profit']:,.2f}")
        for item in data['attribution_etfs']:
            expect(page.locator(f'.ant-tabs-tabpane-active tr[data-row-key="{item["code"]}"]')).to_contain_text(item['code'])
        expect(page.get_by_role('img',name='股票和ETF累计贡献').locator('polyline')).to_have_count(2)
        page.screenshot(path=str(OUT/'attribution-desktop.png'),full_page=True)
        page.get_by_role('tab',name='费用 / 滑点 / 延迟压力',exact=True).click()
        expect(page.locator('.ant-tabs-tabpane-active .ant-table-row')).to_have_count(8)
        row=page.locator('.ant-tabs-tabpane-active tr[data-row-key="combined"]')
        expect(row).to_contain_text(f"{cases['combined']['annual_pct']:.2f}%")
        with page.expect_download() as download:row.get_by_role('link',name='成交费用',exact=True).click()
        path=OUT/'combined-trades.csv';download.value.save_as(path)
        ledger=pd.read_csv(path);assert {'佣金','基础印花税','额外成交成本','总费用'}<=set(ledger.columns)
        assert ledger['额外成交成本'].sum()>0 and abs(ledger['总费用'].sum()-cases['combined']['fees'])<.00001
        page.screenshot(path=str(OUT/'stress-desktop.png'),full_page=True)
        page.get_by_role('tab',name='数据与验证',exact=True).click()
        expect(page.get_by_text(data['plan']['identity']['source_sha256'],exact=True)).to_be_visible()
        assert context.request.get(endpoint+'/artifacts/case_summary.csv').status==200
        page.set_viewport_size({'width':390,'height':844});page.goto(base+'/?section=strategy-evaluation',wait_until='networkidle')
        expect(page.get_by_role('heading',name='小盘三正：收益归因与执行压力')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        page.screenshot(path=str(OUT/'comparison-mobile.png'),full_page=True)
        assert not errors,errors
        browser.close()
    package=OUT.parent/'evaluation.zip'
    with zipfile.ZipFile(package) as archive:
        assert {'summary.json','plan.json','cases/combined/complete.json','derived/combined_trades.csv'}<=set(archive.namelist())
    result={'status':'PASSED','cases_displayed':11,'actual_metrics_checked':True,'attribution_checked':True,
        'interactive_curve_selection':True,'cost_breakdown_download':True,'desktop':True,'mobile_no_overflow':True,'browser_errors':errors}
    (OUT/'ACCEPTANCE.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result))

if __name__=='__main__':main()
