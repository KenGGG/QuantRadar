"""Validate audited canonical repair against the real local service, including archives."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'var/kronos/repair-browser'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport=dict(width=1440,height=1100));errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        result=page.request.get('http://127.0.0.1:7242/api/v2/report-reproduction/kronos').json()
        assert result['revision']=='canonical-v3' and result['trained_audit']['passed']
        assert len(result['variants'])==13 and len(result['seed_stability']['seeds'])==5
        assert result['inference_repair']['invariance']['full_signal_dates']==184
        assert all(isinstance(r['seed'],str) for r in result['variants'][0]['predictions'])
        page.goto('http://127.0.0.1:7242/?section=reproduction&report=kronos-a-share-timing')
        page.get_by_role('tab',name='随机修正与5组seed',exact=True).click()
        expect(page.get_by_text('随机身份已修正，整段一致性与独立核算通过',exact=True)).to_be_visible()
        for seed in result['seed_stability']['seeds']:
            expect(page.get_by_role('cell',name=str(seed),exact=False).first).to_be_visible()
        expect(page.get_by_text('预先固定的5组seed：全部报告，不挑最高收益',exact=True)).to_be_visible()
        page.screenshot(path=str(OUT/'desktop.png'),full_page=True)
        page.get_by_role('tab',name='预测、回测与训练明细',exact=True).click()
        original=result['variants'][0];archived=next(v for v in result['variants'] if v['id']=='legacy-finetuned-rolling')
        page.get_by_text(original['label'],exact=True).click()
        page.get_by_text(archived['label'],exact=True).last.click()
        expect(page.get_by_text(f"{archived['accounts'][0]['summary']['total_return']*100:.2f}%",exact=True).first).to_be_visible()
        page.get_by_role('tab',name='真实预测',exact=True).click()
        first=archived['predictions'][0]
        expect(page.get_by_text(f"{first['predicted_close']:.4f}",exact=True)).to_be_visible()
        page.get_by_role('tab',name='随机修正与5组seed',exact=True).click()
        page.set_viewport_size(dict(width=390,height=844))
        page.wait_for_function('document.documentElement.scrollWidth<=window.innerWidth')
        page.screenshot(path=str(OUT/'mobile.png'),full_page=True)
        assert not errors,errors
        (OUT/'result.json').write_text(json.dumps(dict(passed=True,real_api=True,revision=result['revision'],variants=13,primary_seed=20251011,seeds=5,legacy_numbers_preserved=True,mobile_no_overflow=True,page_errors=errors),indent=2),encoding='utf-8')
        browser.close()
    print('Audited canonical repair and legacy browser checks passed.')


if __name__=='__main__':main()
