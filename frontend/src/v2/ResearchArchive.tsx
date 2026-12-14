import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Row,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
  message,
} from 'antd';
import './researchArchive.css';

type SourceInfo = {
  label: string;
  available: boolean;
  sha: string | null;
  file_sha256: string | null;
  entries: number;
  warning: string | null;
};
type Item = {
  id: string;
  title: string;
  topic?: string;
  medium?: string;
  status?: string;
  paper?: string;
  result?: string;
  limit?: string;
  data?: string;
  link?: string;
  video?: string;
  pair?: string;
  source?: string;
  line?: number;
  note: string;
  stage: string;
  source_sha: string;
  source_label: string;
  imported_at: string;
  updated_at: string;
};
type Archive = {
  source: SourceInfo;
  items: Item[];
  total: number;
  stages: string[];
  stage_notice: string;
  last_import: Record<string, unknown> | null;
};
type Filters = { q: string; stage: string; topic: string; medium: string };
type Draft = { note: string; stage: string };

const EMPTY_FILTERS: Filters = { q: '', stage: '', topic: '', medium: '' };

async function requestJson(path: string, init?: RequestInit): Promise<unknown> {
  const response = await fetch('/api/v2/decision/archive' + path, init);
  if (!response.ok) {
    let detail = `请求失败（HTTP ${response.status}）`;
    try {
      const body = await response.json();
      if (body && typeof body.detail === 'string') detail = body.detail;
    } catch {
      /* 非 JSON 错误体，保留默认提示 */
    }
    throw new Error(detail);
  }
  return response.json();
}

export default function ResearchArchive() {
  const [data, setData] = useState<Archive | null>(null);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [applied, setApplied] = useState<Filters>(EMPTY_FILTERS);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (current: Filters) => {
    const params = new URLSearchParams();
    if (current.q) params.set('q', current.q);
    if (current.stage) params.set('stage', current.stage);
    if (current.topic) params.set('topic', current.topic);
    if (current.medium) params.set('medium', current.medium);
    params.set('limit', '100');
    return (await requestJson('?' + params.toString())) as Archive;
  }, []);

  useEffect(() => {
    let active = true;
    setLoading(true);
    load(applied)
      .then((result) => {
        if (active) {
          setData(result);
          setError('');
        }
      })
      .catch((e: Error) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [applied, load]);

  async function runImport() {
    setImporting(true);
    setError('');
    try {
      const result = (await requestJson('/import', { method: 'POST' })) as Record<string, unknown>;
      message.success(
        `导入完成：新增 ${result.inserted ?? 0} 条，更新 ${result.updated ?? 0} 条，未变 ${result.unchanged ?? 0} 条`,
      );
      setData(await load(applied));
      setDrafts({});
    } catch (e) {
      const text = (e as Error).message;
      setError(text);
      message.error(text);
    } finally {
      setImporting(false);
    }
  }

  async function saveAnnotation(id: string) {
    const draft = drafts[id];
    if (!draft) return;
    setError('');
    try {
      await requestJson('/' + encodeURIComponent(id), {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note: draft.note, stage: draft.stage }),
      });
      message.success('已保存本地标注');
      setData(await load(applied));
      setDrafts((old) => {
        const next = { ...old };
        delete next[id];
        return next;
      });
    } catch (e) {
      const text = (e as Error).message;
      setError(text);
      message.error(text);
    }
  }

  const source = data?.source;
  const items = data?.items ?? [];
  const stages = data?.stages ?? [];
  const editing = Object.keys(drafts).length > 0;

  return (
    <div className="research-archive">
      <div className="ra-heading">
        <div>
          <Typography.Title level={3} style={{ marginBottom: 4 }}>
            量化研究院 · 研究档案
          </Typography.Title>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
            只读固定研究清单的来源与原始描述；笔记和阶段保存在本地，与来源分开。
          </Typography.Paragraph>
        </div>
        <Space wrap>
          <Button onClick={() => setApplied({ ...applied })} loading={loading}>
            刷新
          </Button>
          <Button type="primary" loading={importing} onClick={() => void runImport()}>
            幂等导入清单
          </Button>
        </Space>
      </div>

      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}

      <Card size="small" className="ra-source" title="研究来源">
        {source ? (
          <Row gutter={[12, 8]} align="middle">
            <Col xs={24} sm={12} md={8}>
              <b>清单：</b>
              <Typography.Text code>{source.label}</Typography.Text>
            </Col>
            <Col xs={24} sm={12} md={8}>
              <b>状态：</b>
              {source.available ? <Tag color="green">已找到</Tag> : <Tag color="orange">缺资料</Tag>}
              <span className="ra-muted">条目 {source.entries}</span>
            </Col>
            <Col xs={24} sm={12} md={8}>
              <b>工作簿指纹 SHA：</b>
              <Typography.Text code ellipsis={{ tooltip: source.sha ?? '' }}>
                {source.sha ?? '无'}
              </Typography.Text>
            </Col>
            {source.file_sha256 && (
              <Col xs={24}>
                <span className="ra-muted">清单文件 SHA256：</span>
                <Typography.Text code ellipsis={{ tooltip: source.file_sha256 }}>
                  {source.file_sha256}
                </Typography.Text>
              </Col>
            )}
            {source.warning && (
              <Col xs={24}>
                <Alert type="warning" showIcon message={source.warning} />
              </Col>
            )}
          </Row>
        ) : (
          <Spin />
        )}
      </Card>

      {data && (
        <Alert
          type="info"
          showIcon
          message={data.stage_notice}
          description="研究来源为只读原文；阶段仅供研究流程使用，不产生实盘资格。"
          style={{ margin: '12px 0' }}
        />
      )}

      <Card size="small" className="ra-filters" title="检索与筛选">
        <Row gutter={[12, 8]} align="middle">
          <Col xs={24} sm={12} md={8}>
            <Input.Search
              allowClear
              placeholder="搜索标题 / 描述 / 证据限制 / 笔记"
              value={filters.q}
              onChange={(e) => setFilters({ ...filters, q: e.target.value })}
              onSearch={(value) => setApplied({ ...filters, q: value })}
              enterButton="搜索"
            />
          </Col>
          <Col xs={24} sm={12} md={5}>
            <Select
              allowClear
              style={{ width: '100%' }}
              placeholder="阶段"
              value={filters.stage || undefined}
              onChange={(value) => setApplied({ ...filters, stage: value ?? '' })}
              options={stages.map((stage) => ({ label: stage, value: stage }))}
            />
          </Col>
          <Col xs={24} sm={12} md={5}>
            <Input
              allowClear
              placeholder="主题 topic"
              value={filters.topic}
              onChange={(e) => setFilters({ ...filters, topic: e.target.value })}
              onPressEnter={() => setApplied({ ...filters })}
            />
          </Col>
          <Col xs={24} sm={12} md={4}>
            <Input
              allowClear
              placeholder="载体 medium"
              value={filters.medium}
              onChange={(e) => setFilters({ ...filters, medium: e.target.value })}
              onPressEnter={() => setApplied({ ...filters })}
            />
          </Col>
          <Col xs={24} sm={12} md={2}>
            <Space wrap>
              <Button onClick={() => setApplied({ ...filters })}>查询</Button>
              <Button
                onClick={() => {
                  setFilters(EMPTY_FILTERS);
                  setApplied(EMPTY_FILTERS);
                }}
              >
                重置
              </Button>
            </Space>
          </Col>
        </Row>
        {data && (
          <div className="ra-muted ra-count">
            共 {data.total} 条记录，当前显示 {items.length} 条
            {editing && ' · 有未保存的标注'}
          </div>
        )}
      </Card>

      <div className="ra-grid">
        {items.map((item) => {
          const draft = drafts[item.id];
          const links = [item.link, item.video, item.pair].filter(
            (value): value is string => typeof value === 'string' && /^https?:\/\//.test(value.trim()),
          );
          return (
            <Card key={item.id} size="small" className="ra-card" title={`${item.id} · ${item.title}`}>
              <div className="ra-tags">
                <Tag>{item.topic || '未分类主题'}</Tag>
                <Tag>{item.medium || '未注明载体'}</Tag>
                <Tag color="blue">{item.stage}</Tag>
                <span className="ra-muted">来源行 {item.line ?? '—'}</span>
              </div>
              <p className="ra-field">
                <b>原始题名：</b>
                {item.paper || '未确认'}
              </p>
              <p className="ra-field">
                <b>原始描述：</b>
                {item.result || '无'}
              </p>
              <p className="ra-field">
                <b>数据需求：</b>
                {item.data || '无'}
              </p>
              {item.limit && <Alert type="warning" showIcon message="证据限制" description={item.limit} />}
              {links.length > 0 && (
                <div className="ra-field ra-links">
                  <b>证据链接：</b>
                  {links.map((link, index) => (
                    <a key={index} href={link} target="_blank" rel="noreferrer">
                      链接 {index + 1}
                    </a>
                  ))}
                </div>
              )}
              <div className="ra-field ra-muted">
                <b>来源：</b>
                {item.source || item.source_label || '—'} · 指纹 {item.source_sha || '—'}
              </div>

              <div className="ra-annotation">
                {draft ? (
                  <>
                    <Input.TextArea
                      rows={2}
                      maxLength={20000}
                      placeholder="本地笔记（仅保存在此工作树）"
                      value={draft.note}
                      onChange={(e) => setDrafts({ ...drafts, [item.id]: { ...draft, note: e.target.value } })}
                    />
                    <Select
                      style={{ width: '100%' }}
                      value={draft.stage}
                      onChange={(value) => setDrafts({ ...drafts, [item.id]: { ...draft, stage: value } })}
                      options={stages.map((stage) => ({ label: stage, value: stage }))}
                    />
                    <Space wrap>
                      <Button type="primary" size="small" onClick={() => void saveAnnotation(item.id)}>
                        保存标注
                      </Button>
                      <Button
                        size="small"
                        onClick={() =>
                          setDrafts((old) => {
                            const next = { ...old };
                            delete next[item.id];
                            return next;
                          })
                        }
                      >
                        取消
                      </Button>
                    </Space>
                  </>
                ) : (
                  <>
                    <p className="ra-field">
                      <b>我的笔记：</b>
                      {item.note || '（空）'}
                    </p>
                    <Button
                      size="small"
                      onClick={() => setDrafts({ [item.id]: { note: item.note, stage: item.stage } })}
                    >
                      编辑标注
                    </Button>
                  </>
                )}
              </div>
            </Card>
          );
        })}
      </div>

      {data && items.length === 0 && !loading && (
        <Card className="ra-empty">
          <Empty description={data.source.available ? '没有符合条件的记录，可先幂等导入清单' : '缺少研究清单，暂无可展示资料'} />
        </Card>
      )}
    </div>
  );
}
