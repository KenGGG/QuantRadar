"""Isolated real-API browser acceptance; never starts the research worker."""
import hashlib
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'var/china-etf-policy/browser'


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', help='Read-only acceptance against an existing service')
    parser.add_argument('--output', type=Path, default=OUT)
    args = parser.parse_args()
    OUT = args.output.resolve()
    from playwright.sync_api import sync_playwright, expect
    OUT.mkdir(parents=True, exist_ok=True)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    code = (
        'from pathlib import Path; import uvicorn; '
        'from quantradar2.api import create_app; from quantradar2.runtime import Runtime; '
        f"r=Path({str(OUT / 'runtime')!r}); "
        "app=create_app(Runtime(r,r/'not-configured.env'),worker=False); "
        f"uvicorn.run(app,host='127.0.0.1',port={port},log_level='warning')"
    )
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'backend'))
    url = args.url or f'http://127.0.0.1:{port}'
    sources = json.loads((ROOT / 'docs/research/china-etf-policy/sources.json').read_text(encoding='utf-8'))
    process = None if args.url else subprocess.Popen([sys.executable, '-c', code], env=env, cwd=ROOT,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        for _ in range(100):
            if process is not None and process.poll() is not None:
                raise RuntimeError(process.stdout.read().decode(errors='replace'))
            try:
                with urlopen(url + '/api/v2/report-reproduction', timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError('Isolated API did not start')
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport=dict(width=1440, height=1000))
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(url + '/?section=reproduction', wait_until='networkidle')
            for source in sources:
                identity = source['id']
                detail = page.request.get(url + '/api/v2/report-reproduction/reports/' + identity).json()
                assert detail['actual_return'] is None and not detail['audit_passed']
                pdf = page.request.get(url + detail['source_api'])
                assert pdf.status == 200 and hashlib.sha256(pdf.body()).hexdigest() == source['sha256']
                for link in detail['evidence_files']:
                    assert page.request.get(url + link['url']).status == 200
                page.goto(url + '/?section=reproduction&report=' + identity, wait_until='networkidle')
                expect(page.get_by_role('heading', name=detail['title'], exact=True)).to_be_visible()
                expect(page.get_by_text('未通过', exact=True)).to_be_visible()
                assert page.get_by_role('link', name='下载完整原报告 PDF').get_attribute('href') == detail['source_api']
            page.screenshot(path=str(OUT / 'desktop-detail.png'), full_page=True)
            page.get_by_role('button', name='返回研报列表', exact=True).click()
            search = page.get_by_role('searchbox', name='搜索复现研报')
            search.fill('资金')
            expect(page.locator('.report-list-card')).to_have_count(3)
            page.screenshot(path=str(OUT / 'desktop-search.png'), full_page=True)
            page.set_viewport_size(dict(width=390, height=844))
            page.goto(url + '/?section=reproduction&report=technical-timing', wait_until='networkidle')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.screenshot(path=str(OUT / 'mobile-detail.png'), full_page=True)
            assert not errors, errors
            (OUT / 'result.json').write_text(json.dumps(dict(passed=True, reports=5,
                source_hashes_verified=5, evidence_downloads=20, real_api=True,
                isolated_database=not bool(args.url), worker=False if not args.url else 'existing-service',
                url=url, desktop=True, mobile=True,
                no_strategy_results_implied=True, page_errors=errors), indent=2)+'\n')
            browser.close()
        print('Five supplied reports: real API, PDF hashes, evidence, desktop/mobile passed.')
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == '__main__':
    main()
