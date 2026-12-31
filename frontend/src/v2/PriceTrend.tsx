import { useEffect, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { Button, Modal } from 'antd';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import { advisoryRequest, scoped } from './advisoryApi';
import { formatNumber as num } from './advisoryLogic';
import {
  direction,
  matchesSnapshot,
  pricePlot,
  sessionIndex,
  signedPercent,
  type Trend,
  type TrendBatch,
  type TrendScope,
} from './advisoryTrends';
import './priceTrend.css';

type Security = { symbol: string; name: string };
type Plot = NonNullable<ReturnType<typeof pricePlot>>;

export function usePriceTrends({ portfolioId, signal }: TrendScope) {
  const { id, trade_date, workpaper_digest } = signal;
  const [batch, setBatch] = useState<TrendBatch>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!workpaper_digest) return;
    const controller = new AbortController();
    const path = scoped('/signals/' + encodeURIComponent(id) + '/trends', portfolioId);
    advisoryRequest<TrendBatch>(path, 'GET', undefined, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        if (
          !matchesSnapshot(result, { portfolioId, signal: { id, trade_date, workpaper_digest } })
        ) {
          throw new Error('行情与当前快照不一致');
        }
        setBatch(result);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [portfolioId, id, trade_date, workpaper_digest, attempt]);

  return {
    batch,
    loading: !!workpaper_digest && !failed && !batch,
    failed,
    retry: () => {
      setFailed(false);
      setAttempt((v) => v + 1);
    },
  };
}

function TraceLine({ plot }: { plot: Plot }) {
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      {plot.paths.map((d, i) => (
        <path
          key={i}
          d={d}
          fill="none"
          stroke="currentColor"
          vectorEffect="non-scaling-stroke"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      ))}
    </svg>
  );
}

export function TrendButton({
  security,
  batch,
  loading,
  onOpen,
  holding,
}: {
  security: Security;
  batch?: TrendBatch;
  loading: boolean;
  onOpen: (s: Security) => void;
  holding?: { shares: number; retained: boolean };
}) {
  const trend = batch?.series[security.symbol];
  const plot = trend && pricePlot(trend.closes);
  const change = trend?.change_pct ?? null;
  const tone = direction(change);
  const movement = loading ? '…' : signedPercent(change);
  const label =
    security.name +
    ' ' +
    security.symbol +
    (holding ? ' · ' + num(holding.shares, 0) + ' 股' : '') +
    ' 近一个月走势';
  const available = plot
    ? change === null
      ? '首日或末日缺价'
      : movement
    : loading
      ? '加载中'
      : '暂无行情';
  return (
    <button
      type="button"
      className={'adv-trend-link ' + (holding ? 'is-holding' : 'is-ranked')}
      data-retained={holding?.retained}
      data-direction={tone}
      disabled={!plot}
      aria-busy={loading}
      aria-label={label + '，' + available}
      aria-haspopup="dialog"
      title={label + ' · ' + available}
      onClick={() => onOpen(security)}
    >
      {holding && <strong>{security.name}</strong>}
      {plot && (
        <span className="adv-trend-spark">
          <TraceLine plot={plot} />
        </span>
      )}
      <span className="adv-trend-change">{movement}</span>
    </button>
  );
}

function PriceChart({ trend, dates, plot }: { trend: Trend; dates: string[]; plot: Plot }) {
  const last = dates.length - 1;
  const [index, setIndex] = useState(last);
  const cursor = plot.points[index];
  const quote = trend.closes[index];
  const label = dates[index] + (quote === null ? ' 暂无有效收盘价' : ' 收盘 ' + num(quote) + ' 元');
  const inspect = (e: PointerEvent<HTMLDivElement>) => {
    const { left, width } = e.currentTarget.getBoundingClientRect();
    if (width) setIndex(sessionIndex((e.clientX - left) / width, dates.length));
  };
  const navigate = (e: KeyboardEvent<HTMLDivElement>) => {
    const positions: Record<string, number> = {
      ArrowLeft: index - 1,
      ArrowDown: index - 1,
      ArrowRight: index + 1,
      ArrowUp: index + 1,
      Home: 0,
      End: last,
    };
    if (Object.prototype.hasOwnProperty.call(positions, e.key)) {
      e.preventDefault();
      setIndex(Math.min(last, Math.max(0, positions[e.key])));
    }
  };
  const flat = plot.high === plot.low;
  return (
    <>
      <div className="adv-price-inspect">
        <time>{dates[index]}</time>
        <span>{quote === null ? '暂无有效收盘价' : '收盘 ' + num(quote) + ' 元'}</span>
      </div>
      <div className="adv-price-grid">
        <div className="adv-price-axis" aria-hidden="true">
          <span>{!flat && num(plot.high)}</span>
          <span>{num((plot.high + plot.low) / 2)}</span>
          <span>{!flat && num(plot.low)}</span>
        </div>
        <div
          className="adv-price-plot"
          role="slider"
          tabIndex={0}
          aria-label="按交易日查看收盘价"
          aria-valuemin={1}
          aria-valuemax={dates.length}
          aria-valuenow={index + 1}
          aria-valuetext={label}
          onKeyDown={navigate}
          onPointerDown={inspect}
          onPointerMove={inspect}
          onPointerLeave={(e) => {
            if (e.pointerType === 'mouse') setIndex(last);
          }}
        >
          <TraceLine plot={plot} />
          <span className="adv-price-cursor" style={{ left: cursor.x + '%' }}>
            {cursor.y !== null && <i style={{ top: cursor.y + '%' }} />}
          </span>
        </div>
        <div className="adv-price-dates" aria-hidden="true">
          {(last > 1 ? [0, Math.round(last / 2), last] : [0, last]).map((i) => (
            <time key={i}>{dates[i].slice(5)}</time>
          ))}
        </div>
      </div>
      <div className="adv-price-notes">
        <span>不复权收盘价（元），未计分红。滑动、移动鼠标或按方向键逐日查看。</span>
        {plot.count < dates.length && (
          <span>
            有 {dates.length - plot.count} 个交易日停牌或缺价，图中留空。
            {trend.change_pct === null && '区间起止日缺价时不计算涨跌幅。'}
          </span>
        )}
      </div>
    </>
  );
}

export function TrendDialog({
  stock,
  stocks,
  batch,
  onSelect,
  onClose,
}: {
  stock: Security;
  stocks: Security[];
  batch: TrendBatch;
  onSelect: (stock: Security) => void;
  onClose: () => void;
}) {
  const trend = batch.series[stock.symbol];
  const plot = trend && pricePlot(trend.closes);
  if (!plot || !trend) return null;
  const { dates } = batch;
  const at = stocks.findIndex((s) => s.symbol === stock.symbol);
  const change = trend.change_pct;
  return (
    <Modal
      open
      centered
      width={626}
      footer={null}
      onCancel={onClose}
      title={
        <div className="adv-price-title">
          {stock.name} <small>{stock.symbol}</small>
        </div>
      }
    >
      <div className="adv-price-detail" data-direction={direction(change)}>
        <div className="adv-price-period">
          <div>
            <b>近一个月</b> <strong>{signedPercent(change)}</strong>
          </div>
          <span>
            {dates[0]} 至 {batch.trade_date}
          </span>
        </div>
        <dl className="adv-price-summary">
          <div>
            <dt>首日收盘</dt>
            <dd>{num(trend.closes[0])}</dd>
          </div>
          <div>
            <dt>末日收盘</dt>
            <dd>{num(trend.closes[dates.length - 1])}</dd>
          </div>
          <div>
            <dt>最高收盘</dt>
            <dd>{num(plot.high)}</dd>
          </div>
          <div>
            <dt>最低收盘</dt>
            <dd>{num(plot.low)}</dd>
          </div>
        </dl>
        <PriceChart key={stock.symbol} trend={trend} dates={dates} plot={plot} />
        <div className="adv-price-nav">
          <Button disabled={at <= 0} onClick={() => onSelect(stocks[at - 1])}>
            <LeftOutlined />
            上一只
          </Button>
          <span>
            {at + 1} / {stocks.length}
          </span>
          <Button disabled={at >= stocks.length - 1} onClick={() => onSelect(stocks[at + 1])}>
            下一只
            <RightOutlined />
          </Button>
        </div>
      </div>
    </Modal>
  );
}
