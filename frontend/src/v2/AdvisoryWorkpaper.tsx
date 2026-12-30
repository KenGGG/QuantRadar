import { useEffect, useState } from 'react';
import { Alert, Button, Input, Modal, Select, Spin } from 'antd';
import { DownloadOutlined, FileSearchOutlined } from '@ant-design/icons';
import { advisoryRequest, scoped } from './advisoryApi';
import { formatNumber as num } from './advisoryLogic';
import {
  climate,
  dateText,
  selectRows,
  states,
  tradeState,
  type Paper,
  type PaperReference,
  type Stage,
  type Trace,
} from './workpaperLogic';
import './workpaper.css';

function pct(v: number | null | undefined) {
  return v == null ? '—' : num(v, 4) + '%';
}
function Why({ row: r, paper: p }: { row: Trace; paper: Paper }) {
  const f = r.facts;
  const rules = p.rules;
  const test = (k: keyof NonNullable<Trace['checks']>) =>
    r.checks?.[k] === true ? '通过' : r.checks?.[k] === false ? '未过' : '未计算';
  const facts = [
    ['风险标记', r.st === null ? '未判断' : r.st || '正常'],
    ['当日状态', tradeState(r)],
    ['收盘价（元）', num(r.close)],
    ['成交量（股）', num(r.volume, 0)],
    ['模拟仓（股）', num(r.held_shares, 0)],
  ];
  if (f)
    facts.push(
      ['报告期', dateText(f.report_period)],
      ['公告日', dateText(f.publication_date)],
      ['原始 PB', num(f.pb_mrq, 8)],
      ['采用 PB', num(r.pb_used, rules.pb_rounded ? 2 : 6), test('pb')],
      ['单季 ROA', pct(f.quarterly_roa)],
      ['单季 ROE', pct(f.quarterly_roe), test('roe')],
      ['净利润同比', pct(f.quarterly_profit_growth), test('growth')],
      ['单季扣非归母净利润（元）', num(f.quarterly_adjusted_profit), test('profit')],
      ['单季经营现金流入（元）', num(f.quarterly_operating_inflow), test('inflow')],
      ['流入比', num(r.cash_ratio, 6), test('cash')],
    );
  return (
    <div className="wp-why">
      <strong>
        {r.name}　{r.symbol}　{r.board}
      </strong>
      <p>{r.reasons.length ? r.reasons.join('，') : '基础条件与财务条件全部通过。'}</p>
      <dl>
        {facts.map(([label, n, status]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              {n}
              {status && <span data-status={status}>{status}</span>}
            </dd>
          </div>
        ))}
      </dl>
      {r.score !== null && f && (
        <div className="wp-equation">
          第 {r.rank} 名　{rules.score}　{num(f.quarterly_roa, 8)}
          {p.index.regime !== 'hot' && ' ÷ ' + num(r.pb_used, rules.pb_rounded ? 2 : 8)} ≈{' '}
          {num(r.score, 8)}
        </div>
      )}
    </div>
  );
}
function Temperature({ paper: p }: { paper: Paper }) {
  const i = p.index;
  return (
    <>
      <div className="wp-explain">
        <b>
          沪深 300 收盘 {num(i.close, 3)}　{climate[i.regime]}市
        </b>
        <p>
          区间低点 {num(i.low, 3)}，高点 {num(i.high, 3)}。近 5 日均值 {num(i.mean_5, 4)}
          ，在区间内的位置为 {pct(i.position_pct)}。单日收盘位置为 {pct(i.close_position_pct)}。
        </p>
        <p>
          用近 5 日均值减去区间低点，再除以高低点之差。低于 20% 为冷，高于 90% 为热。其余情况看近 60
          日最高收盘较低点的反弹，本次为 {pct(i.rebound_pct)}。超过 20% 则为温，否则沿用上次的
          {climate[i.prior]}市。
        </p>
      </div>
      <div className="wp-scroll">
        <table>
          <thead>
            <tr>
              <th>交易日</th>
              <th>收盘点位</th>
              <th>计算用途</th>
            </tr>
          </thead>
          <tbody>
            {p.closes
              .slice()
              .reverse()
              .map(({ day, close }, n) => (
                <tr key={day}>
                  <td>{day}</td>
                  <td>{num(close, 3)}</td>
                  <td>
                    {close === i.high
                      ? '区间最高'
                      : close === i.low
                        ? '区间最低'
                        : n < 5
                          ? '近 5 日均值'
                          : n < 60
                            ? '近 60 日'
                            : '220 日区间'}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function WorkbookTable({ paper: p, stage }: { paper: Paper; stage: Stage }) {
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('');
  const [active, setActive] = useState<string>();
  const rows = selectRows(p.rows, stage, query, filter);
  const { rules, index, exclusions: e } = p;
  const opts =
    stage === 'members'
      ? ['base', 'excluded', 'unknown', '创业板', '科创板', '北交所']
      : stage === 'ranked'
        ? ['held']
        : ['missing', 'rejected', 'ranked', '沪市主板', '深市主板', 'held'];
  const base = stage === 'base',
    all = stage === 'members',
    financial = stage === 'financial',
    ranked = stage === 'ranked';
  const labels: Record<string, string> = { ...states, held: '模拟持有', base: '保留' };
  return (
    <>
      <div className="wp-explain">
        {base && <>按代码升序列出全部基础股，序号不代表名次。选中证券名称可查完整计算过程。</>}
        {all && (
          <>
            按顺序筛除创业板 {e.growth || 0} 只、科创板 {e.star || 0} 只、北交所 {e.bj || 0}{' '}
            只、其他板块 {e.other || 0} 只、风险标记 {e.st || 0} 只、停牌或无成交 {e.paused || 0}{' '}
            只。行情待核验 {e.unknown || 0} 只。已剔除的股票不再判断后续条件。
          </>
        )}
        {(financial || ranked) && (
          <>
            <b>{climate[index.regime]}市</b>　{rules.pb}
            {rules.pb_rounded ? '（取两位小数，正中取偶）' : '（原值）'}，单季 ROE &gt; {rules.roe}
            %，净利润同比 &gt; {rules.growth}%。单季经营现金流入与扣非归母净利润均为正，前者除以后者
            &gt; {rules.cash}。
            {financial ? (
              <p>
                报告期不早于 {dateText(p.minimum_period)}
                ，公告日介于报告期与计算日之间。缺项不计分。
              </p>
            ) : (
              <p>
                按{rules.score}从高到低排，同分看证券代码升序。前五是评分目标，原持仓在前六可保留。
              </p>
            )}
          </>
        )}
      </div>
      <div className="wp-filter">
        <Input
          allowClear
          aria-label="搜索底稿"
          placeholder="代码、名称或原因"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <Select
          aria-label="底稿筛选"
          value={filter}
          onChange={setFilter}
          options={['', ...opts].map((key) => ({
            value: key,
            label: key ? labels[key] || key : '全部',
          }))}
        />
        <span aria-live="polite">{rows.length} 只</span>
      </div>
      <div className="wp-scroll" key={query + filter}>
        <table className="wp-table">
          <thead>
            <tr>
              <th>{ranked ? '排名' : '序号'}</th>
              <th>证券</th>
              {(base || all) && (
                <>
                  <th>板块</th>
                  <th>风险标记</th>
                  <th>交易状态</th>
                  <th>收盘价</th>
                </>
              )}
              {base && <th>成交量（股）</th>}
              {financial && (
                <>
                  <th>采用 PB</th>
                  <th>单季 ROE</th>
                  <th>净利润同比</th>
                  <th>流入比</th>
                </>
              )}
              {ranked && (
                <>
                  <th>得分</th>
                  <th>单季 ROA</th>
                  <th>采用 PB</th>
                  <th>流入比</th>
                  <th>收盘价</th>
                </>
              )}
              <th>{all ? '基础结论' : ranked ? '模拟持有（股）' : '财务结论'}</th>
            </tr>
          </thead>
          {rows.map(({ row: r, index: n }) => (
            <tbody key={r.symbol} className={active === r.symbol ? 'is-open' : ''}>
              <tr
                data-outcome={r.status}
                data-top={ranked && n <= 5}
                onClick={() => setActive((a) => (a === r.symbol ? undefined : r.symbol))}
              >
                <td>{n}</td>
                <td>
                  <button type="button" aria-expanded={active === r.symbol}>
                    {r.name}
                    <small>{r.symbol}</small>
                  </button>
                </td>
                {(base || all) && (
                  <>
                    <td>{r.board}</td>
                    <td>{r.st === null ? '未判断' : r.st || '正常'}</td>
                    <td>{tradeState(r)}</td>
                    <td>{num(r.close)}</td>
                  </>
                )}
                {base && <td>{num(r.volume, 0)}</td>}
                {financial && (
                  <>
                    <td>{num(r.pb_used, rules.pb_rounded ? 2 : 4)}</td>
                    <td>{pct(r.facts?.quarterly_roe)}</td>
                    <td>{pct(r.facts?.quarterly_profit_growth)}</td>
                    <td>{num(r.cash_ratio, 3)}</td>
                  </>
                )}
                {ranked && (
                  <>
                    <td>{num(r.score, 6)}</td>
                    <td>{pct(r.facts?.quarterly_roa)}</td>
                    <td>{num(r.pb_used, rules.pb_rounded ? 2 : 4)}</td>
                    <td>{num(r.cash_ratio, 3)}</td>
                    <td>{num(r.close)}</td>
                  </>
                )}
                <td>
                  {all
                    ? r.base
                      ? '保留'
                      : r.reasons.join('，')
                    : ranked
                      ? r.held_shares
                        ? num(r.held_shares, 0)
                        : '—'
                      : r.rank
                        ? '入选 #' + r.rank
                        : states[r.status]}
                  {financial && r.status === 'rejected' && <small>{r.reasons.join('，')}</small>}
                </td>
              </tr>
              {active === r.symbol && (
                <tr>
                  <td colSpan={financial || all ? 7 : 8}>
                    <Why row={r} paper={p} />
                  </td>
                </tr>
              )}
            </tbody>
          ))}
        </table>
        {!rows.length && <div className="wp-empty">当前范围内没有匹配的证券。</div>}
      </div>
    </>
  );
}

function PaperView({ paper: p }: { paper: Paper }) {
  const [stage, setStage] = useState<Stage>('base');
  const c = p.counts;
  const tabs: [Stage, string, number][] = [
    ['base', '基础名单', c.base],
    ['members', '成分核对', c.members],
    ['financial', '财务计算', c.base],
    ['ranked', p.complete_for_delivery ? '入选排名' : '入选暂排', c.ranked || 0],
    ['temperature', '指数温度', p.closes.length],
  ];
  return (
    <>
      <div className="wp-nav">
        {tabs.map(([id, title, count]) => (
          <button type="button" key={id} aria-pressed={stage === id} onClick={() => setStage(id)}>
            {title} <b>{count}</b>
          </button>
        ))}
      </div>
      {!p.complete_for_delivery && (
        <div className="wp-warning">待核验，仅供观察　{p.blockers.join('。')}</div>
      )}
      {stage === 'temperature' ? (
        <Temperature paper={p} />
      ) : (
        <WorkbookTable key={stage} paper={p} stage={stage} />
      )}
      <details className="wp-source">
        <summary>查看冻结数据来源及校验值</summary>
        <div>
          本机 QMT 冻结快照　策略 v{p.revision_number}　{p.trade_date}{' '}
          收盘　简称由本机行情服务提供，缺少简称时显示代码。
        </div>
        <div>运行编号　{p.run_id}</div>
        <div>底稿 SHA-256　{p.digest}</div>
      </details>
    </>
  );
}

function Download({ url, day }: { url: string; day: string }) {
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  async function get(type: string) {
    setBusy(type);
    setError('');
    try {
      const r = await fetch('/api/v2/advisory' + url + '&download=' + type, {
        cache: 'no-store',
        credentials: 'same-origin',
      });
      if (!r.ok) {
        const failed = await r.json().catch(() => null);
        throw new Error(failed?.detail || '底稿下载失败');
      }
      const link = document.createElement('a');
      link.href = URL.createObjectURL(await r.blob());
      link.download = '白马冷热切换底稿-' + day.replace(/-/g, '') + '.' + type;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    } catch (e) {
      setError(e instanceof Error ? e.message : '底稿下载失败');
    } finally {
      setBusy('');
    }
  }
  return (
    <div className="wp-export">
      {error && <span role="alert">{error}</span>}
      {['xlsx', 'csv', 'json'].map((type) => (
        <Button
          key={type}
          loading={busy === type}
          disabled={Boolean(busy) && busy !== type}
          icon={type === 'xlsx' ? <DownloadOutlined /> : undefined}
          onClick={() => void get(type)}
        >
          {type === 'xlsx' ? (busy === type ? '正在生成 Excel' : '下载 Excel') : type.toUpperCase()}
        </Button>
      ))}
    </div>
  );
}

export function Workpaper({
  signal: s,
  portfolioId,
  compact = false,
  historical = false,
}: {
  signal: PaperReference;
  portfolioId: string;
  compact?: boolean;
  historical?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [paper, setPaper] = useState<Paper>();
  const [error, setError] = useState('');
  const counts = s.workpaper_counts;
  const url = scoped('/signals/' + encodeURIComponent(String(s.id)) + '/workpaper', portfolioId);
  useEffect(() => {
    if (!open || !s.workpaper_digest) return;
    const ctrl = new AbortController();
    advisoryRequest<Paper>(url, 'GET', undefined, ctrl.signal)
      .then((p) => {
        if (
          p.digest !== s.workpaper_digest ||
          p.portfolio_id !== portfolioId ||
          p.trade_date !== s.trade_date
        )
          throw new Error('底稿与当前记录不一致，请重新加载');
        if (!ctrl.signal.aborted) setPaper(p);
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(e.message || '无法打开底稿');
      });
    return () => ctrl.abort();
  }, [open, portfolioId, s.trade_date, s.workpaper_digest, url]);
  if (!counts || !s.workpaper_digest)
    return compact ? <span className="wp-legacy">此记录没有保存计算底稿。</span> : null;
  const valid = paper?.digest === s.workpaper_digest && paper?.portfolio_id === portfolioId;
  const steps = [
    ['原始成分', counts.members],
    ['基础池', counts.base],
    ['财务完整', counts.complete],
    ['条件通过', counts.ranked || 0],
  ];
  return (
    <div className={compact ? 'wp-mini' : 'wp-overview'}>
      {!compact && (
        <>
          <div className="wp-label">
            <b>{historical ? '历史计算底稿' : '选股计算底稿'}</b>
            <time>{s.trade_date}</time>
          </div>
          <div className="wp-steps">
            {steps.map(([title, count]) => (
              <span key={title}>
                {title}
                <b>{count}</b>
              </span>
            ))}
          </div>
        </>
      )}
      <Button
        onClick={() => {
          setPaper(undefined);
          setError('');
          setOpen(true);
        }}
        type={compact ? 'default' : 'primary'}
        icon={<FileSearchOutlined />}
      >
        查看计算底稿
      </Button>
      <Modal
        title={(historical ? '历史计算底稿' : '白马冷热切换计算底稿') + '　' + s.trade_date}
        open={open}
        width={1100}
        onCancel={() => setOpen(false)}
        footer={valid ? <Download url={url} day={s.trade_date} /> : null}
        className="wp-modal"
      >
        {open &&
          (error ? (
            <Alert type="error" message={error} />
          ) : valid && paper ? (
            <PaperView key={url} paper={paper} />
          ) : (
            <Spin />
          ))}
      </Modal>
    </div>
  );
}
