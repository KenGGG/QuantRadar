import { useEffect, useState } from 'react';
import { Alert, Button, Card, Space, Table, Tag, Typography } from 'antd';
import DataReliability from './DataReliability';

type Detail = {
  security: string;
  records: number;
  start: string | null;
  end: string | null;
  file?: string;
};
type Row = {
  type: string;
  start: string | null;
  end: string | null;
  files?: number;
  parsed_files?: number;
  records?: number;
  details: Detail[];
};
type Overview = {
  checked_at: string;
  offline: Row[];
  native: Row[];
  roots: string[];
  archive_run: string | null;
  acquired_at: string | null;
  scope: string[];
  errors: { file: string; error: string }[];
};
const range = (r: { start: string | null; end: string | null }) =>
  r.start ? `${r.start} → ${r.end}` : '暂无已读取记录';
export default function DataSources() {
  const [data, setData] = useState<Overview | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [connection, setConnection] = useState('正在检查'),
    [connectedAt, setConnectedAt] = useState(''),
    [quote, setQuote] = useState('');
  async function refresh() {
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/v2/data/overview');
      if (!response.ok)
        throw Error(
          response.status === 404
            ? '数据概览接口不存在，请重启 QuantRadar2 后端加载当前版本'
            : `读取数据概览失败（HTTP ${response.status}）`,
        );
      setData(await response.json());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function health() {
    setConnection('正在实测行情');
    setQuote('');
    try {
      const response = await fetch('/api/v2/data/quote-health', { cache: 'no-store' });
      if (!response.ok) throw Error();
      const bar = await response.json();
      setQuote(`510300 · ${bar.date} · 收盘 ${bar.close}`);
      setConnection('日线行情正常');
    } catch {
      setConnection('日线行情不可用');
    } finally {
      setConnectedAt(new Date().toLocaleString());
    }
  }
  useEffect(() => {
    void refresh();
    void health();
  }, []);
  const columns = [
    { title: '数据类型', dataIndex: 'type' },
    { title: '实际记录起止日期', render: (_: unknown, r: Row) => range(r) },
    {
      title: '读取情况',
      render: (_: unknown, r: Row) =>
        r.files !== undefined
          ? `发现 ${r.files} 个文件 / 已解析 ${r.parsed_files} 个样本文件`
          : r.details.length
            ? `${r.details.length} 只证券`
            : `${r.records ?? 0} 条记录`,
    },
  ];
  const expanded = (row: Row) => (
    <Table
      size="small"
      rowKey={(r) => r.file ?? r.security}
      dataSource={row.details}
      pagination={{ pageSize: 6 }}
      scroll={{ x: 600 }}
      columns={[
        { title: '证券 / 文件代码', dataIndex: 'security' },
        { title: '记录数', dataIndex: 'records' },
        { title: '记录起止日期', render: (_: unknown, r: Detail) => range(r) },
        {
          title: '源文件',
          dataIndex: 'file',
          render: (v: string) =>
            v ? (
              <Typography.Text style={{ maxWidth: 320 }} ellipsis={{ tooltip: v }}>
                {v}
              </Typography.Text>
            ) : (
              '实验数据附件'
            ),
        },
      ]}
    />
  );
  return (
    <div className="data-sources">
      <DataReliability />
      <Space wrap style={{ width: '100%', justifyContent: 'space-between' }}>
        <div>
          <Typography.Title level={3}>数据与连接</Typography.Title>
          <Typography.Paragraph type="secondary">
            查看两条读取路径已经拿到的数据，以及实际记录覆盖到哪一天。
          </Typography.Paragraph>
        </div>
        <Button
          loading={busy}
          onClick={() => {
            void refresh();
            void health();
          }}
        >
          刷新读取情况
        </Button>
      </Space>
      {error && <Alert type="error" showIcon message={error} />}
      <Card
        title="qmt-parser · QMT 离线文件"
        extra={<Tag color="blue">只读解析</Tag>}
        loading={busy && !data}
      >
        <Typography.Paragraph>数据目录：{data?.roots.join('；') ?? '读取中'}</Typography.Paragraph>
        <Alert
          type="info"
          showIcon
          message="日期仅代表已解析样本的最早 / 最晚记录，不代表全市场完整覆盖"
          description={`日线、分钟及财务均检查固定样本：${data?.scope.join('、') ?? '加载中'}。发现文件数包含不同证券类型及目录副本，不等于股票数。展开查看单文件日期。`}
        />
        <Table
          rowKey="type"
          size="middle"
          dataSource={data?.offline ?? []}
          columns={columns}
          pagination={false}
          scroll={{ x: 700 }}
          expandable={{ expandedRowRender: expanded, rowExpandable: (r) => r.details.length > 0 }}
        />
        <Typography.Paragraph type="secondary">
          原始行情保留解析单位；未替换回测数据。财务日期为报告期，不能据此认定公告时点完整。复权、历史
          ST / 停牌及历史成分尚未验证。
        </Typography.Paragraph>
        {!!data?.errors.length && (
          <Alert
            type="warning"
            message={`${data.errors.length} 个样本文件读取失败`}
            description={data.errors.map((e) => `${e.file}: ${e.error}`).join('；')}
          />
        )}
      </Card>
      <Card
        style={{ marginTop: 20 }}
        title="BulletTrade · 原生大 QMT 连接路径"
        extra={
          <Tag color={connection === '日线行情正常' ? 'green' : 'orange'}>{connection}</Tag>
        }
      >
        <Typography.Paragraph type="secondary">
          实测最近已收盘交易日的 510300 在线日线。{quote} {connectedAt && `检查时间：${connectedAt}`}
        </Typography.Paragraph>
        <Alert
          type="info"
          showIcon
          message="以下为最近成功实验已保存的接口读取结果，不是全量数据目录"
          description={`获取时间：${data?.acquired_at ?? '暂无'}。实验：${data?.archive_run ?? '暂无'}。`}
        />
        <Table
          rowKey="type"
          dataSource={data?.native ?? []}
          columns={columns}
          pagination={false}
          scroll={{ x: 700 }}
          expandable={{ expandedRowRender: expanded, rowExpandable: (r) => r.details.length > 0 }}
        />
        <Typography.Paragraph type="secondary">
          分钟、Tick、财务和历史成分如未出现在本次附件中，表示暂无本次已读取证据，不代表接口不支持。证券信息日期是查询日期；事件日期是实际已有事件日期。
        </Typography.Paragraph>
      </Card>
      <Typography.Paragraph type="secondary" style={{ marginTop: 16 }}>
        概览检查时间：{data?.checked_at ?? '读取中'}；日期区间不证明中间交易日无缺口。
      </Typography.Paragraph>
    </div>
  );
}
