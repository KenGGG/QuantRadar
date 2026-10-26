"""Read-only browser acceptance against actual Kronos result artifacts."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'var/kronos/browser-acceptance'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--url',default='http://127.0.0.1:7243')
    args=parser.parse_args();OUT.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as p:
        browser=p.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':1100})
        errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        result=page.request.get(args.url+'/api/v2/report-reproduction/kronos').json()
        assert result['variants'] and result['full_reproduction'] is False
        if result.get('full_pipeline_executed'):
            assert result['variants'][0]['id']=='finetuned-rolling'
            assert {v['id'] for v in result['variants']}>={'finetuned-fixed','finetuned-rolling','base','rolling-base'}
            assert len(result['training']['evidence']['epochs'])==20
        source=page.request.get(args.url+'/api/v2/report-reproduction/kronos/source')
        assert source.status==200 and hashlib.sha256(source.body()).hexdigest()==result['protocol']['report_sha256']
        expected=result['variants'][0]['accounts'][0]['summary']['total_return']
        page.goto(args.url,wait_until='domcontentloaded')
        page.get_by_role('menuitem',name='研报复现',exact=True).click()
        page.get_by_role('button',name='查看复现结果与逐步对照',exact=True).click()
        page.get_by_role('tab',name='预测、回测与训练明细',exact=True).click()
        expect(page.get_by_role('heading',name='本地预测与回测',exact=True)).to_be_visible()
        if result.get('parser_repair',{}).get('passed'):
            expect(page.get_by_text('002605解析问题已修复，原始文件未被手工改写',exact=True)).to_be_visible()
            if not result.get('training',{}).get('config'):
                expect(page.get_by_text('尚未复现研报33.9%收益与9%年化超额',exact=True)).to_be_visible()
            assert result['offline_inspection']['readable']==1000
        expect(page.get_by_text(f'{expected*100:.2f}%',exact=True).first).to_be_visible()
        expect(page.get_by_role('img',name='Kronos真实回测净值')).to_be_visible()
        page.get_by_role('tab',name='真实预测',exact=True).click()
        first=result['variants'][0]['predictions'][0]
        expect(page.get_by_text(f"{first['predicted_close']:.4f}",exact=True)).to_be_visible()
        page.get_by_role('tab',name='成交与持仓',exact=True).click()
        expect(page.get_by_text('已平仓交易',exact=True)).to_be_visible()
        download=page.request.get(args.url+'/api/v2/report-reproduction/kronos/export')
        assert download.status==200
        with zipfile.ZipFile(io.BytesIO(download.body())) as archive:
            assert archive.testzip() is None
            assert 'predictions/base.csv' in archive.namelist()
            assert 'accounts/base/cost0/daily.csv' in archive.namelist()
            assert not any(name.endswith(('.env','.safetensors','.pdf')) for name in archive.namelist())
            assert not any('/cache/' in name for name in archive.namelist())
            if result.get('revision')=='canonical-v3':
                assert 'legacy/finetuned/predictions/finetuned-rolling.csv' in archive.namelist()
                assert 'repair/independent-audit.json' in archive.namelist() and 'REPAIR.md' in archive.namelist()
                assert 'stability/seed-20251015/predictions/finetuned-rolling.csv' in archive.namelist()
            bars=archive.read('bars.csv')
            assert hashlib.sha256(bars).hexdigest()==result['data']['bars_sha256']
            if result.get('full_pipeline_executed'):
                assert result['trained_audit']['passed']
                assert 'finetuned/predictions/finetuned-rolling.csv' in archive.namelist()
                assert 'training/finetune-v2/predictor-selection.json' in archive.namelist()
        page.get_by_role('tab',name='净值与逐日账户',exact=True).click()
        if len(result['variants'])>1:
            page.get_by_text(result['variants'][0]['label'],exact=True).click()
            page.get_by_text(result['variants'][1]['label'],exact=True).last.click()
            rolling=result['variants'][1]
            value=rolling['accounts'][0]['summary']['total_return']
            expect(page.get_by_text(f'{value*100:.2f}%',exact=True).first).to_be_visible()
            page.get_by_text('零成本（原文未披露成本）',exact=True).click()
            page.get_by_text('每边5bp成本敏感性',exact=True).last.click()
            net=rolling['accounts'][1]['summary']['total_return']
            expect(page.get_by_text(f'{net*100:.2f}%',exact=True).first).to_be_visible()
        page.screenshot(path=str(OUT/'desktop.png'),full_page=True)
        page.set_viewport_size({'width':390,'height':844})
        page.wait_for_function('document.documentElement.scrollWidth <= window.innerWidth',timeout=5000)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.get_by_role('tab',name='真实预测',exact=True).click()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.screenshot(path=str(OUT/'mobile.png'),full_page=True)
        assert not errors,errors
        (OUT/'result.json').write_text(json.dumps(dict(passed=True,api='real; no fixtures or writes',
            total_return_matches_account=expected,zip_bytes=len(download.body()),desktop=True,
            mobile_no_overflow=True,actual_prediction_matches=True,page_errors=errors),indent=2),encoding='utf-8')
        browser.close()
    print('Real Kronos UI numbers, prediction, ZIP and desktop/mobile checks passed.')


if __name__=='__main__':main()
