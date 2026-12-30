"""Probe configured JQData access without displaying credentials or SDK errors."""
import contextlib
import io
import json
import os
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'var/quantradar2/research/full-market-etf/jq-access.json'


def main():
    config = dict(os.environ)
    for path in [ROOT / '.env', ROOT / 'var/quantradar2/data-service.env',
                 Path('D:/Projects/BulletTrade/.env'), Path('D:/Projects/BulletTrade/.env.bigqmt')]:
        if path.is_file():
            config.update({k: v for k, v in dotenv_values(path).items() if v})
    report = {'authenticated': False, 'probes': {}, 'credentials_disclosed': False}
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
        import jqdatasdk as jq
        try:
            jq.auth(config.get('JQDATA_USERNAME') or config.get('JQDATA_USER'),
                    config.get('JQDATA_PASSWORD') or config.get('JQDATA_PWD'))
            report['authenticated'] = bool(jq.is_auth())
        except Exception as error:
            report['auth_error_type'] = type(error).__name__
            # Classify known access failures without exposing the original message.
            message = str(error).lower()
            report['auth_failure_category'] = ('invalid_credentials' if any(x in message for x in
                ['password', '用户名', '密码', '账号']) else 'connection_or_access_failure')
        if report['authenticated']:
            probes = {
                'historical_etf_universe': lambda: jq.get_all_securities(['etf'], date='2025-12-31'),
                'fund_shares': lambda: jq.finance.run_query(jq.query(jq.finance.FUND_SHARE_DAILY)
                    .filter(jq.finance.FUND_SHARE_DAILY.date == '2025-12-31').limit(1)),
                'fund_index': lambda: jq.finance.run_query(jq.query(jq.finance.FUND_INVEST_TARGET).limit(1)),
                'fund_holdings': lambda: jq.finance.run_query(jq.query(jq.finance.FUND_PORTFOLIO_STOCK)
                    .filter(jq.finance.FUND_PORTFOLIO_STOCK.pub_date <= '2025-12-31').limit(1)),
                'minute_prices': lambda: jq.get_price('510300.XSHG', start_date='2025-12-31 09:30:00',
                    end_date='2025-12-31 09:35:00', frequency='1m', fields=['close', 'volume']),
            }
            for name, probe in probes.items():
                try:
                    frame = probe()
                    report['probes'][name] = {'status': 'ok', 'rows': len(frame), 'columns': list(frame.columns)}
                except Exception as error:
                    report['probes'][name] = {'status': 'failed', 'error_type': type(error).__name__}
            jq.logout()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
