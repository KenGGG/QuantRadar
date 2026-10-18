"""Headless UI acceptance against an isolated local API runtime."""
from pathlib import Path
import argparse,json
from playwright.sync_api import sync_playwright

OUT=Path('var/acceptance-data-reliability/ui-evidence');OUT.mkdir(parents=True,exist_ok=True)
parser=argparse.ArgumentParser();parser.add_argument('--url',default='http://127.0.0.1:7242/')
args=parser.parse_args()
with sync_playwright() as playwright:
    browser=playwright.chromium.launch(channel='msedge',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1000})
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(args.url,wait_until='networkidle')
    page.get_by_text('数据与连接',exact=True).first.click()
    page.get_by_text('qmt-parser · QMT 离线文件',exact=True).wait_for(timeout=60000)
    with page.expect_response(lambda r:'/api/v2/data/overview' in r.url,timeout=60000) as response:
        page.get_by_role('button',name='刷新读取情况',exact=True).click()
    report=response.value.json()
    assert response.value.ok and report['network_used'] is False
    assert len(report['offline'])==10 and len(report['native'])==6
    assert report['offline'][0]['parsed_files']>0
    assert report['native'][0]['details']
    page.get_by_text('BulletTrade · 原生大 QMT 连接路径',exact=True).wait_for()
    assert page.get_by_role('button',name='读取离线文件',exact=True).count()==0
    page.screenshot(path=str(OUT/'desktop.png'),full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=str(OUT/'mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'), 'Mobile overflow'
    assert not errors,errors
    (OUT/'result.json').write_text(json.dumps({'passed':True,'url':args.url,'page_errors':errors}),encoding='utf-8')
    browser.close()
