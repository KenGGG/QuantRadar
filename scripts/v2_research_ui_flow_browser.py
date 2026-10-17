"""UI flow regression: real stock data/history plus explicit phase fixtures.

Phase fixtures test rendering only; no model calls or simulated backtest claims.
"""
import json
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.pattern_research.progress import progress
OUT=ROOT/'var/research-v2/ui-flow'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport=dict(width=1536,height=1100))
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto('http://127.0.0.1:7242/',wait_until='domcontentloaded')
        page.get_by_role('menuitem',name='自动研究',exact=True).click()
        real=page.request.get('http://127.0.0.1:7242/api/v2/pattern-research/71311b96d5604f7eb8c2346967091189').json()
        symbol=page.get_by_role('combobox',name='目标证券')
        symbol.wait_for();assert symbol.is_enabled()
        assert page.get_by_label('区间开始').is_enabled()
        assert page.locator('.pr-steps [data-state=running]').count()==0
        page.locator('.pr-candles').wait_for()
        symbol.fill('尚未选择的股票')
        expect(page.get_by_role('button',name='开始自动研究')).to_be_disabled()
        # Select another real stock from the catalog; don't launch research.
        symbol.fill('000001')
        page.get_by_title('平安银行 · 000001.XSHE',exact=True).click(timeout=60000)
        page.locator('.pr-candles').wait_for()
        assert symbol.input_value()=='000001.XSHE'
        symbol.fill('平安银行')
        page.get_by_title('平安银行 · 000001.XSHE',exact=True).click(timeout=60000)
        page.get_by_label('行情显示年份').first.click()
        with page.expect_response(lambda r:'/data/offline-preview?' in r.url and 'start=2019-01-01' in r.url):
            page.get_by_title('2019年',exact=True).click()
        page.keyboard.press('Escape')
        page.locator('.pr-candles').wait_for()
        expect(page.get_by_role('button',name='开始自动研究')).to_be_enabled()
        assert page.get_by_label('区间开始').input_value()=='2019-01-01'
        chart=page.locator('.pr-candles');box=chart.bounding_box()
        page.mouse.move(box['x']+box['width']*.25,box['y']+60)
        page.mouse.down();page.mouse.move(box['x']+box['width']*.6,box['y']+80,steps=6);page.mouse.up()
        assert page.get_by_label('区间开始').input_value()!='2019-01-01'
        assert page.get_by_label('区间开始').input_value().startswith('2019-')
        page.screenshot(path=str(OUT/'new-research-desktop.png'))
        # Verify that the start button submits the selected real target. These
        # are explicit UI fixtures, not new server studies or research evidence.
        sent={};fake=dict(real,id='f'*32,status='RUNNING',stage='DATA',rounds=[],logs=[])
        fake['progress']=progress(fake)
        def create(route):
            if route.request.method!='POST':return route.continue_()
            sent.update(route.request.post_data_json['config'])
            fake['config']=dict(real['config'],**sent)
            route.fulfill(json=dict(fake,status='DRAFT'))
        page.route('**/api/v2/pattern-research',create)
        page.route('**/api/v2/pattern-research/'+fake['id']+'/start',lambda route:route.fulfill(json=fake))
        page.route('**/api/v2/pattern-research/'+fake['id'],lambda route:route.fulfill(json=fake))
        page.route('**/api/v2/pattern-research/'+fake['id']+'/view',lambda route:route.fulfill(json=dict(candles=[],equity=[],feature_importance=[],samples=[])))
        selected_start=page.get_by_label('区间开始').input_value()
        page.get_by_role('button',name='开始自动研究').click()
        page.locator('.pr-steps [data-phase=TARGET][data-state=running]').wait_for()
        assert sent['seed_security']=='000001.XSHE' and sent['seed_start']==selected_start
        page.get_by_role('button',name='以此目标新建研究',exact=True).click()
        # Open actual history explicitly; no automatic lock on page entry.
        history=page.get_by_label('研究历史').first
        history.click();page.locator('.ant-select-item-option').filter(has_text='71311b96').click()
        page.keyboard.press('Escape')
        page.locator('.pr-sample-grid .pr-security-name').first.wait_for()
        assert symbol.is_disabled()
        samples=page.locator('.pr-sample-grid .pr-security-name').all_text_contents()
        assert any('平安银行' in text and '000001' in text for text in samples),samples
        assert page.locator('.pr-steps [data-state=complete]').count()==6
        page.screenshot(path=str(OUT/'history-desktop.png'))
        for tab in ['相似形态','特征分析','模型表现','策略回测','候选股票','研究报告']:
            page.locator('.pr-results .pr-tabs').get_by_role('button',name=tab,exact=True).click()
        assert page.get_by_role('link',name='下载完整研究包（模型、策略、原始回测）').count()==1
        page.locator('.pr-results .pr-tabs').get_by_role('button',name='研究结果',exact=True).click()
        fixtures=[]
        for stage in ['DATA','MATCH','MODEL','TRAIN','BACKTEST','VALIDATION','OUTPUT']:
            fixture=dict(real,stage=stage,status='RUNNING',logs=[dict(time=real['created_at'],stage=stage,message='Explicit UI stage fixture')])
            fixture['progress']=progress(fixture);fixtures.append(fixture)
        pointer={'value':fixtures[0]}
        page.route('**/api/v2/pattern-research/71311b96d5604f7eb8c2346967091189',lambda route:route.fulfill(json=pointer['value']))
        for fixture in fixtures:
            pointer['value']=fixture
            expected=fixture['progress']['steps'][fixture['progress']['current_index']]['key']
            page.locator(f'.pr-steps [data-phase="{expected}"][data-state="running"]').wait_for(timeout=10000)
            if fixture['stage']=='VALIDATION':assert page.locator('.pr-steps [data-phase=OUTPUT]').get_attribute('data-state')=='waiting'
        page.unroute('**/api/v2/pattern-research/71311b96d5604f7eb8c2346967091189')
        page.get_by_role('button',name='以此目标新建研究',exact=True).click()
        assert symbol.is_enabled() and page.get_by_label('区间开始').is_enabled()
        page.set_viewport_size(dict(width=390,height=844))
        assert page.locator('.pr-shell').evaluate('(e)=>e.scrollWidth<=window.innerWidth')
        page.screenshot(path=str(OUT/'mobile.png'))
        assert not errors,errors
        result=dict(default_editable=True,real_security_selection=True,year_and_drag_selection=True,
                    selected_target_submission_fixture=True,
                    named_real_samples=True,frozen_history_and_clone=True,actual_phase_contract=True,
                    phase_fixture_states=[f['stage'] for f in fixtures],mobile_no_overflow=True,page_errors=errors)
        (OUT/'RESULTS.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        browser.close()
    print(json.dumps(result))


if __name__=='__main__':main()
