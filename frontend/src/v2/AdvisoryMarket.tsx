import { useEffect, useState } from 'react';
import { Alert, Button, Spin, Tag } from 'antd';
import { advisoryRequest, scoped } from './advisoryApi';
import { formatNumber as num, formatPercent as pct } from './advisoryLogic';
import { TrendButton, TrendDialog, usePriceTrends } from './PriceTrend';
import type { TrendScope } from './advisoryTrends';

type Security = { symbol: string; name: string };
type Candidate = Security & {
  rank: number;
  price: number;
  pb: number;
  roa: number;
  score: number;
  held: boolean;
};
export type Diagnostics = {
  index: {
    name: string;
    symbol: string;
    close: number;
    change_pct: number;
    low: number;
    high: number;
    position_pct: number;
    close_position_pct: number;
    mean_5: number;
    regime: 'cold' | 'warm' | 'hot';
    reason: string;
    start: string;
    end: string;
  };
  as_of: string;
  pool_count: number;
  complete_count: number;
  missing: Security[];
  qualified_count: number;
  ranking: Candidate[];
  score_formula: string;
  target_count: number;
  retention_limit: number;
  holdings: (Security & { shares: number; rank: number | null })[];
  next_session: string | null;
  next_rebalance: boolean | null;
  next_rebalance_date?: string | null;
  last_rebalance: { date: string; complete: number; pool: number };
  partial: boolean;
  rank_changes?: { summary: string; lines: string[] };
};

const regimeText = { cold: '冷市', warm: '温市', hot: '热市' };

type PanelProps = TrendScope & { data: Diagnostics; historical: boolean };

export function MarketPanel(props: PanelProps) {
  const { portfolioId, signal } = props;
  // A refreshed observation can replace the previous signal on the same date.
  return (
    <MarketSnapshot
      key={[portfolioId, signal.id, signal.workpaper_digest, signal.trade_date].join(':')}
      {...props}
    />
  );
}

export function MarketDetails(props: PanelProps) {
  const [open, setOpen] = useState(false);
  return (
    <details className="adv-source" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>当日指数、持仓与排名</summary>
      {open && <MarketPanel {...props} />}
    </details>
  );
}

function MarketSnapshot({ data, historical, portfolioId, signal }: PanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [stock, setStock] = useState<Security>();
  const { batch, loading, failed, retry } = usePriceTrends({ portfolioId, signal });
  const { index, ranking, holdings, last_rebalance: prior } = data;
  const enabled = !!signal.workpaper_digest;
  const rankedSymbols = new Set(ranking.map((s) => s.symbol));
  const stocks = [...ranking, ...holdings.filter((s) => !rankedSymbols.has(s.symbol))];
  const available = stocks.filter((s) => batch?.series[s.symbol]?.closes.some((v) => v !== null));
  const controls = { batch, loading, onOpen: setStock };
  const top = ranking.slice(0, data.target_count);
  const overlap = top.filter((r) => r.held);
  const rows = expanded ? ranking : ranking.slice(0, 10);
  return (
    <section className="adv-market" aria-label="白马市场温度与入选排名">
      <div className="adv-market-head">
        <div>
          <strong>{historical ? '历史收盘快照' : '收盘快照'}</strong> <time>{data.as_of}</time>
        </div>
        <div>
          <Tag color={historical ? 'default' : data.partial ? 'orange' : 'green'}>
            {historical
              ? '历史快照 · 仅供回看'
              : data.partial
                ? '仅供观察 · 未生成操作建议'
                : '通过数据核验'}
          </Tag>
          <span>
            财务覆盖 {data.complete_count}/{data.pool_count}
          </span>
          <a href="/?section=validation&view=white">月调排名检验</a>
        </div>
      </div>
      {data.partial && (
        <div className="adv-gap">
          {data.missing.length > 0 && (
            <span>
              待核验{' '}
              {data.missing
                .slice(0, 5)
                .map((s) => (s.name === s.symbol ? s.symbol : s.name + ' ' + s.symbol))
                .join('、')}
              {data.missing.length > 5 ? ' 等 ' + data.missing.length + ' 只' : ''}。
            </span>
          )}
          {prior.pool !== prior.complete && (
            <span>
              {prior.date} 调仓时财务覆盖 {prior.complete}/{prior.pool}。
            </span>
          )}
          排名仅含完整样本，飞书只发预警。
        </div>
      )}
      <div className="adv-market-grid">
        <div className="adv-temperature">
          <div className="adv-index-top">
            <div>
              <span>
                {index.name} · {index.symbol}
              </span>
              <div>
                <strong>{num(index.close)}</strong>{' '}
                <b className={index.change_pct >= 0 ? 'adv-up' : 'adv-down'}>
                  {index.change_pct > 0 ? '+' : ''}
                  {pct(index.change_pct)}
                </b>
              </div>
            </div>
            <div className={'adv-climate is-' + index.regime}>{regimeText[index.regime]}</div>
          </div>
          <div className="adv-meter">
            <div>
              <b>220 日位置　{pct(index.position_pct)}</b>
              <span>
                {index.start} 至 {index.end}
              </span>
            </div>
            <div
              className="adv-range"
              role="meter"
              aria-label="五日均值在 220 日区间的位置"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={index.position_pct}
            >
              <i style={{ left: index.position_pct + '%' }} />
            </div>
            <div className="adv-scale">
              <span>低 {num(index.low)}</span>
              <span>高 {num(index.high)}</span>
            </div>
            <p>
              5 日均值 <b>{num(index.mean_5)}</b>　单日收盘位置 {pct(index.close_position_pct)}
            </p>
            <small>{index.reason}。高于 90% 判热，中间区间还要看反弹幅度。</small>
          </div>
          <div className="adv-compare">
            <div>
              <b>模拟仓持有 · {holdings.length} 只</b>
              {enabled && holdings.length > 0 && <small>近一个月走势</small>}
              <div className={enabled ? 'adv-held-trends' : ''}>
                {holdings.map((s) =>
                  enabled ? (
                    <TrendButton
                      key={s.symbol}
                      security={s}
                      holding={{
                        shares: s.shares,
                        retained: s.rank !== null && s.rank <= data.retention_limit,
                      }}
                      {...controls}
                    />
                  ) : (
                    <span
                      key={s.symbol}
                      title={s.symbol + ' · ' + num(s.shares, 0) + ' 股'}
                      className={s.rank && s.rank <= data.retention_limit ? 'matched' : ''}
                    >
                      {s.name}
                    </span>
                  ),
                )}
                {!holdings.length && '空仓'}
              </div>
            </div>
            <div>
              <b>评分前五 · 与持仓重合 {overlap.length} 只</b>
              <div>
                {top.map((s) => (
                  <span key={s.symbol} className={s.held ? 'matched' : ''}>
                    {s.name}
                  </span>
                ))}
                {!top.length && '暂无候选'}
              </div>
            </div>
          </div>
          <p className="adv-rebalance">
            <b>
              {data.next_session
                ? data.next_session + (data.next_rebalance ? ' 为月初调仓日' : ' 非调仓日')
                : '下个交易日待确认'}
            </b>
            。
            {!data.next_rebalance && data.next_rebalance_date && (
              <b>下次调仓日 {data.next_rebalance_date}。</b>
            )}
            月初首个交易日才调仓，目标 {data.target_count} 只。已有持股进入前 {data.retention_limit}{' '}
            可保留，还需复核涨停保护与开盘条件。
          </p>
          {data.rank_changes && (
            <section className="adv-rank-changes" aria-label="排名变化原因">
              <strong>排名变化原因</strong>
              <p>{data.rank_changes.summary}</p>
              {data.rank_changes.lines.slice(0, 3).map((line, i) => (
                <p key={i}>{line}</p>
              ))}
              {data.rank_changes.lines.length > 3 && (
                <details className="adv-source" key={data.as_of}>
                  <summary>还有 {data.rank_changes.lines.length - 3} 只变动</summary>
                  {data.rank_changes.lines.slice(3).map((line, i) => (
                    <p key={i}>{line}</p>
                  ))}
                </details>
              )}
            </section>
          )}
          <details className="adv-source">
            <summary>查看模拟仓股数与评分口径</summary>
            {holdings.map((s) => (
              <p key={s.symbol}>
                {s.name} · {s.symbol}　{num(s.shares, 0)} 股{' '}
                {s.rank ? ' · 第 ' + s.rank + ' 名' : ''}
              </p>
            ))}
            <p>
              沪深 300 中的沪深主板，剔除 ST。使用当日已公告财报，扣非利润和经营现金流入须为正。
            </p>
            <p>
              {index.regime === 'cold'
                ? '冷市 PB 保留两位小数后在 0 与 1 之间。现金流入与扣非利润之比大于 2，单季 ROE 大于 1.5%，利润同比大于 −15%。'
                : index.regime === 'hot'
                  ? '热市 PB 大于 3，现金流入与扣非利润之比大于 0.5，单季 ROE 大于 3%，利润同比大于 20%。'
                  : '温市 PB 在 0 与 1 之间，现金流入与扣非利润之比大于 1，单季 ROE 大于 2%，利润同比大于 0%。'}
            </p>
            <p>
              按{data.score_formula}降序，同分按代码升序。中间区间内，近 60
              日最高收盘价超过区间低点的 1.2 倍判温，否则沿用上次调仓温度。
            </p>
          </details>
        </div>
        <div className={enabled ? 'adv-ranking with-trends' : 'adv-ranking'}>
          <div className="adv-panel-heading">
            <div>
              <h2>
                {expanded ? '全部入选' : '入选前十'} <small>共 {data.qualified_count} 只</small>
              </h2>
              <small>评分 = {data.score_formula}　·　前五为候选，第六为保留缓冲</small>
            </div>
            {ranking.length > 10 && (
              <Button type="link" size="small" onClick={() => setExpanded(!expanded)}>
                {expanded ? '收起' : '全部 ' + ranking.length + ' 只'}
              </Button>
            )}
          </div>
          {enabled && (
            <div className="adv-trend-caption" role="status">
              {failed ? (
                <>
                  该日行情快照暂不可用。
                  <Button type="link" size="small" onClick={retry}>
                    重试
                  </Button>
                </>
              ) : batch ? (
                <>
                  <span>
                    {batch.dates[0]} 至 {batch.trade_date}　不复权收盘价
                  </span>
                  {available.length > 0 && <span>点按走势查看每日价格</span>}
                  {available.length < stocks.length && (
                    <span>{stocks.length - available.length} 只股票暂无有效行情</span>
                  )}
                </>
              ) : (
                '正在读取近一个月的收盘价…'
              )}
            </div>
          )}
          <table aria-label="入选股票及评分" className={enabled ? 'has-trends' : ''}>
            <thead>
              <tr>
                <th>排名</th>
                <th>证券</th>
                <th>收盘</th>
                {enabled && <th className="adv-trend-cell">近一月走势</th>}
                <th className="adv-pb">PB</th>
                <th className="adv-roa">ROA (%)</th>
                <th>评分</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr
                  key={r.symbol}
                  className={r.rank <= 5 ? 'is-top' : r.rank === 6 ? 'is-buffer' : ''}
                >
                  <td>
                    <b>{String(r.rank).padStart(2, '0')}</b>
                  </td>
                  <td>
                    {r.name} {r.held && <em>持有</em>}
                    <small>{r.symbol}</small>
                  </td>
                  <td>{num(r.price)}</td>
                  {enabled && (
                    <td className="adv-trend-cell">
                      <TrendButton security={r} {...controls} />
                    </td>
                  )}
                  <td className="adv-pb">{num(r.pb)}</td>
                  <td className="adv-roa">{num(r.roa, 4)}</td>
                  <td>{num(r.score, 5)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.length && <p>未筛选出满足条件的候选。</p>}
        </div>
      </div>
      {stock && batch && (
        <TrendDialog
          stock={stock}
          stocks={available}
          batch={batch}
          onSelect={setStock}
          onClose={() => setStock(undefined)}
        />
      )}
    </section>
  );
}

type Preview = {
  title: string;
  template: string;
  subtitle: string;
  groups: { label: string; lines: string[] }[];
};
export function FeishuPreview({
  signalId,
  portfolioId,
}: {
  signalId: string | number;
  portfolioId: string;
}) {
  const [card, setCard] = useState<Preview>();
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    advisoryRequest<Preview>(
      scoped('/signals/' + encodeURIComponent(signalId) + '/card', portfolioId),
      'GET',
      undefined,
      controller.signal,
    )
      .then(setCard)
      .catch((e: Error) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [portfolioId, signalId]);
  if (error) return <Alert type="error" message={error} />;
  if (!card) return <Spin />;
  return (
    <div className="adv-card-preview" aria-label="飞书卡片预览">
      <header className={'is-' + card.template}>
        <b>{card.title}</b>
        <div>{card.subtitle}</div>
      </header>
      {card.groups.map((group, i) => (
        <section key={i}>
          <b>{group.label}</b>
          {group.lines.map((line, j) => (
            <div key={j}>{line}</div>
          ))}
        </section>
      ))}
      <footer>飞书样式预览 · 查看不会发送消息</footer>
    </div>
  );
}
