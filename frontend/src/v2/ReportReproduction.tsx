import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Breadcrumb,
  Button,
  Card,
  Descriptions,
  Empty,
  Input,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import KronosResults from './KronosResults';
import KronosRepair from './KronosRepair';
import HmmPaperResults from './HmmPaperResults';
import ReportMethodComparison, {
  type ReportDetail,
  type ReportSummary,
} from './ReportMethodComparison';
import './reproduction.css';
const pct = (v: number | null | undefined) => (v == null ? '—' : `${(v * 100).toFixed(2)}%`);
function useReportData<T>(url: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let repairing = false;
    let inFlight = false;
    setData(null);
    setError('');
    setLoading(true);
    async function load() {
      if (controller.signal.aborted || inFlight) return;
      clearTimeout(timer);
      inFlight = true;
      try {
        const response = await fetch(url, { signal: controller.signal });
        if (!response.ok)
          throw Error(
            response.status === 404
              ? '当前服务未找到研报或研报接口（HTTP 404），请确认服务已加载最新版本。'
              : `研报读取失败（HTTP ${response.status}）`,
          );
        const result = await response.json();
        if (controller.signal.aborted) return;
        setData(result);
        setError('');
        repairing =
          result?.status === 'repair_in_progress' ||
          result?.items?.some((item: ReportSummary) => item.status === 'repair_in_progress');
      } catch (e) {
        if (!controller.signal.aborted) setError((e as Error).message);
      } finally {
        inFlight = false;
        if (!controller.signal.aborted) {
          setLoading(false);
          if (repairing && document.visibilityState === 'visible')
            timer = setTimeout(refreshVisible, 10000);
        }
      }
    }
    function refreshVisible() {
      if (repairing && document.visibilityState === 'visible') void load();
    }
    void load();
    document.addEventListener('visibilitychange', refreshVisible);
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', refreshVisible);
    };
  }, [url, retry]);
  return { data, error, loading, retry: () => setRetry((n) => n + 1) };
}
function PaperMetrics({ study }: { study: NonNullable<ReportSummary['study']> }) {
  return (
    <div className="report-outcome-strip">
      {study.metrics.map((metric) => (
        <div key={metric.label}>
          <span>{metric.label}</span>
          <strong>{metric.value}</strong>
        </div>
      ))}
    </div>
  );
}
function ReportDetailPage({ identity, onBack }: { identity: string; onBack: () => void }) {
  const {
    data: report,
    error,
    loading,
    retry,
  } = useReportData<ReportDetail>(
    '/api/v2/report-reproduction/reports/' + encodeURIComponent(identity),
  );
  return (
    <>
      <Breadcrumb
        items={[
          {
            title: (
              <button className="report-breadcrumb" onClick={onBack}>
                研报列表
              </button>
            ),
          },
          { title: report?.title ?? '复现详情' },
        ]}
      />
      <Button onClick={onBack} style={{ margin: '16px 0' }}>
        返回研报列表
      </Button>
      {error && (
        <Alert
          type="error"
          showIcon
          message={error}
          action={<Button onClick={retry}>重试</Button>}
        />
      )}
      {loading && !report && (
        <Spin tip="读取研报复现证据">
          <div style={{ height: 100 }} />
        </Spin>
      )}
      {report && (
        <>
          <div className="report-detail-heading">
            <Space wrap>
              <Tag>{report.institution ?? '研究报告'}</Tag>
              <span>{report.published_date}</span>
              <Tag color={report.status === 'result_differs' ? 'orange' : 'blue'}>
                {report.status_label}
              </Tag>
            </Space>
            <Typography.Title level={2}>{report.title}</Typography.Title>
            <p>{report.scope}</p>
            <Space wrap>
              {(report.source_api || report.source_url) && (
                <Button
                  href={report.source_api || report.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  下载完整原报告 PDF
                </Button>
              )}
              {report.export_api && (
                <Button href={report.export_api}>下载预测、回测与证据 ZIP</Button>
              )}
              {report.evidence_files?.map((file) => (
                <Button key={file.url} href={file.url}>
                  {file.label}
                </Button>
              ))}
            </Space>
          </div>
          {report.study ? (
            <PaperMetrics study={report.study} />
          ) : (
            <>
              <div className="report-outcome-strip">
                <div>
                  <span>原文主要策略区间收益</span>
                  <strong>{pct(report.reported_return)}</strong>
                </div>
                <div>
                  <span>本地主结果 · 零成本</span>
                  <strong
                    className={
                      report.actual_return != null && report.actual_return < 0
                        ? 'negative-result'
                        : ''
                    }
                  >
                    {pct(report.actual_return)}
                  </strong>
                </div>
                <div>
                  <span>本地减原文</span>
                  <strong>
                    {report.difference_pp == null
                      ? '—'
                      : `${report.difference_pp.toFixed(2)} 个百分点`}
                  </strong>
                </div>
              </div>
              <p className="result-context">
                本地主结果：{report.primary_label ?? '尚未执行'}
                。差值仅比较区间收益，不将原文9%年化超额混入同一指标。
              </p>
            </>
          )}
          {report.status === 'repair_in_progress' && (
            <Alert
              type="warning"
              showIcon
              message="旧随机身份问题已确认：当前收益为旧协议归档结果，修正重跑中"
              description={
                report.repair_progress?.completed_runs != null
                  ? `已完成 ${report.repair_progress.completed_runs}/${report.repair_progress.total_runs} 组冻结任务，其余任务独立推理；全部通过一致性和独立核算后发布，不重新训练权重。`
                  : `正在处理 ${report.repair_progress?.model ?? '准备'}，实验seed ${report.repair_progress?.experiment_seed ?? '—'}。修正结果通过整段一致性及独立核算后才发布；权重不重新训练。`
              }
            />
          )}
          <Tabs
            defaultActiveKey={report.hmm_paper ? 'hmm-results' : 'comparison'}
            items={[
              ...(report.hmm_paper
                ? [
                    {
                      key: 'hmm-results',
                      label: 'HMM完整结果、曲线与原文数值',
                      children: <HmmPaperResults paper={report.hmm_paper} />,
                    },
                  ]
                : []),
              {
                key: 'comparison',
                label: '逐步对照：原报告与本地',
                children: <ReportMethodComparison report={report} />,
              },
              ...(report.inference_repair
                ? [
                    {
                      key: 'randomness',
                      label: '随机修正与5组seed',
                      children: (
                        <KronosRepair
                          repair={report.inference_repair}
                          progress={report.repair_progress}
                          stability={report.seed_stability}
                          naive={report.naive_baseline}
                        />
                      ),
                    },
                  ]
                : []),
              ...(!report.study
                ? [
                    {
                      key: 'overview',
                      label: '全部版本结果',
                      children: (
                        <Table
                          rowKey="id"
                          dataSource={report.result_variants}
                          scroll={{ x: 750 }}
                          pagination={false}
                          columns={[
                            { title: '实验版本', dataIndex: 'label' },
                            {
                              title: '零成本收益',
                              render: (_, v) =>
                                pct(
                                  v.accounts.find((a) => a.cost_bps_each_side === 0)?.total_return,
                                ),
                            },
                            {
                              title: '每边5bp收益',
                              render: (_, v) =>
                                pct(
                                  v.accounts.find((a) => a.cost_bps_each_side === 5)?.total_return,
                                ),
                            },
                            {
                              title: '零成本最大回撤',
                              render: (_, v) =>
                                pct(
                                  v.accounts.find((a) => a.cost_bps_each_side === 0)?.max_drawdown,
                                ),
                            },
                          ]}
                        />
                      ),
                    },
                    {
                      key: 'results',
                      label: '预测、回测与训练明细',
                      children:
                        report.adapter === 'kronos' ? (
                          <KronosResults />
                        ) : (
                          <Empty description="该研报的预测和账户明细尚未接入；以步骤证据及版本结果为准" />
                        ),
                    },
                  ]
                : []),
            ]}
          />
        </>
      )}
    </>
  );
}
export default function ReportReproduction() {
  const [identity, setIdentity] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get('report'),
  );
  const [query, setQuery] = useState('');
  const { data, error, loading, retry } = useReportData<{ items: ReportSummary[] }>(
    '/api/v2/report-reproduction',
  );
  useEffect(() => {
    const url = new URL(window.location.href);
    if (!url.searchParams.has('section')) {
      url.searchParams.set('section', 'reproduction');
      window.history.replaceState(null, '', url);
    }
    const changed = () => setIdentity(new URLSearchParams(window.location.search).get('report'));
    window.addEventListener('popstate', changed);
    return () => window.removeEventListener('popstate', changed);
  }, []);
  const navigate = useCallback((id: string | null) => {
    const url = new URL(window.location.href);
    url.searchParams.set('section', 'reproduction');
    if (id) url.searchParams.set('report', id);
    else url.searchParams.delete('report');
    window.history.pushState(null, '', url);
    setIdentity(id);
    window.scrollTo({ top: 0 });
  }, []);
  const items = (data?.items ?? []).filter((r) =>
    `${r.title} ${r.institution ?? ''} ${r.scope ?? ''}`
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  return (
    <section className="reproduction-column" aria-label="研报复现专栏">
      {identity ? (
        <ReportDetailPage key={identity} identity={identity} onBack={() => navigate(null)} />
      ) : (
        <>
          <div className="reproduction-heading">
            <div>
              <Typography.Text type="secondary">RESEARCH / REPRODUCTION</Typography.Text>
              <Typography.Title level={2}>研报复现</Typography.Title>
              <p>先看报告与真实结果，再进入每一步的原文、本地执行和差异证据。</p>
            </div>
            <Tag color="blue">{data?.items.length ?? 0} 份研报</Tag>
          </div>
          <Input.Search
            aria-label="搜索复现研报"
            placeholder="搜索研报名称、研究机构或标的"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            allowClear
            style={{ maxWidth: 520, marginBottom: 20 }}
          />
          {error && (
            <Alert
              type="error"
              showIcon
              message={error}
              action={<Button onClick={retry}>重试</Button>}
            />
          )}
          {loading && !data && (
            <Spin tip="读取研报列表">
              <div style={{ height: 100 }} />
            </Spin>
          )}
          {data && !items.length && (
            <Empty description={query ? '没有匹配的复现研报' : '尚未登记研报复现专题'} />
          )}
          <div className="report-list" aria-label="研报列表">
            {items.map((report) => (
              <Card key={report.id} className="report-list-card">
                <Space wrap>
                  <Tag>{report.institution ?? '研究报告'}</Tag>
                  <span>{report.published_date}</span>
                  <Tag
                    color={
                      report.status === 'result_differs'
                        ? 'orange'
                        : report.status === 'not_run'
                          ? 'default'
                          : 'blue'
                    }
                  >
                    {report.status_label}
                  </Tag>
                  {report.audit_passed && <Tag color="green">本地核算通过</Tag>}
                </Space>
                <Typography.Title level={3}>{report.title}</Typography.Title>
                <p>{report.scope}</p>
                {report.study ? (
                  <PaperMetrics study={report.study} />
                ) : (
                  <>
                    <Descriptions
                      size="small"
                      column={{ xs: 1, sm: 3 }}
                      items={[
                        {
                          key: 'reported',
                          label: '原文区间收益',
                          children: pct(report.reported_return),
                        },
                        {
                          key: 'actual',
                          label: '本地主结果（零成本）',
                          children: (
                            <strong
                              className={
                                report.actual_return != null && report.actual_return < 0
                                  ? 'negative-result'
                                  : ''
                              }
                            >
                              {pct(report.actual_return)}
                            </strong>
                          ),
                        },
                        {
                          key: 'variants',
                          label: '已保存实验版本',
                          children: report.variant_count,
                        },
                      ]}
                    />
                    <p className="result-context">
                      {report.primary_label ?? '暂无已完成的主要策略结果'}
                      {report.difference_pp != null
                        ? ` · 与原文相差 ${report.difference_pp.toFixed(2)} 个百分点`
                        : ''}
                    </p>
                  </>
                )}
                <Button type="primary" onClick={() => navigate(report.id)}>
                  查看复现结果与逐步对照
                </Button>
              </Card>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
