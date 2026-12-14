import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  Modal,
  Pagination,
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
  index_notice: string;
  last_import: Record<string, unknown> | null;
};
type Filters = { q: string; stage: string; topic: string; medium: string };
type Draft = { note: string; stage: string };

const EMPTY_FILTERS: Filters = { q: '', stage: '', topic: '', medium: '' };
const DEFAULT_PAGE_SIZE = 12;
const VALID_ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/;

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
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState('');

  const editing = Object.keys(drafts).length > 0;
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / pageSize));

  // 草稿按 ID 增量更新：编辑第二篇不会覆盖第一篇，翻页/筛选/导入也不清空。
  function updateDraft(id: string, patch: Partial<Draft>) {
    setDrafts((old) => ({
      ...old,
      [id]: { ...(old[id] ?? { note: '', stage: '' }), ...patch },
    }));
  }

  function startDraft(item: Item) {
    setDrafts((old) => ({
      ...old,
      [item.id]: old[item.id] ?? { note: item.note, stage: item.stage },
    }));
  }

  const load = useCallback(async (current: Filters, currentPage: number, size: number) => {
    const params = new URLSearchParams();
    if (current.q) params.set('q', current.q);
    if (current.stage) params.set('stage', current.stage);
    if (current.topic) params.set('topic', current.topic);
    if (current.medium) params.set('medium', current.medium);
    params.set('limit', String(size));
    params.set('offset', String((currentPage - 1) * size));
    return (await requestJson('?' + params.toString())) as Archive;
  }, []);

  // 任何查询条件变化都同步 filters 与 applied，并回到第一页。
  function apply(next: Filters) {
    setFilters(next);
    setApplied(next);
    setPage(1);
  }

  useEffect(() => {
    let active = true;
    setLoading(true);
    load(applied, page, pageSize)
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
  }, [applied, page, pageSize, load]);

  // 导入或筛选后结果变少时，把越界的页码收回有效范围。
  useEffect(() => {
    if (data && page > Math.max(1, Math.ceil(data.total / pageSize))) {
      setPage(Math.max(1, Math.ceil(data.total / pageSize)));
    }
  }, [data, page, pageSize]);

  async function sendImport() {
    setImporting(true);
    setError('');
    try {
      const result = (await requestJson('/import', { method: 'POST' })) as Record<string, unknown>;
      message.success(
        `已导入研究清单：新增 ${result.inserted ?? 0} 条，更新 ${result.updated ?? 0} 条，未变 ${result.unchanged ?? 0} 条。可重复导入，笔记不会被覆盖。`,
      );
      setData(await load(applied, page, pageSize));
    } catch (e) {
      const text = (e as Error).message;
      setError(text);
      message.error(text);
    } finally {
      setImporting(false);
    }
  }

  function runImport() {
    if (editing) {
      Modal.confirm({
        title: '有未保存的笔记草稿',
        content: '导入只更新研究来源，不会覆盖草稿，也不会把草稿写入档案。草稿会继续保留在页面上，确认导入吗？',
        okText: '继续导入',
        cancelText: '稍后再说',
        onOk: () => sendImport(),
      });
      return;
    }
    void sendImport();
  }

  async function saveAnnotation(id: string) {
    const draft = drafts[id];
    if (!draft) return;
    if (!VALID_ID.test(id)) {
      message.error('记录 ID 不合法，无法保存');
      return;
    }
    setError('');
    try {
      await requestJson('/' + encodeURIComponent(id), {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note: draft.note, stage: draft.stage }),
      });
      message.success('已保存本地标注');
      setData(await load(applied, page, pageSize));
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

  return (
    <div className="research-archive">
      <div className="ra-heading">
        <div>
          <Typography.Title level={3} style={{ marginBottom: 4 }}>
            量化研究院 · 研究档案
          </Typography.Title>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
            整理过的研究索引，非论文原文。来源只读；笔记和阶段保存在本地，与来源分开。
          </Typography.Paragraph>
        </div>
        <Space wrap>
          <Button onClick={() => setApplied({ ...applied })} loading={loading}>
            刷新
          </Button>
          <Button type="primary" loading={importing} onClick={runImport}>
            导入研究清单
          </Button>
          <span className="ra-muted">可重复导入，保留笔记</span>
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
        <>
          <Alert
            type="info"
            showIcon
            message={data.index_notice}
            description="清单可重复导入，已有笔记和阶段不会被覆盖。"
            style={{ margin: '12px 0' }}
          />
          <Alert
            type="warning"
            showIcon
            message={data.stage_notice}
            description="研究来源为只读原文，阶段仅供研究流程使用，不产生实盘资格。"
            style={{ marginBottom: 12 }}
          />
        </>
      )}

      <Card size="small" className="ra-filters" title="检索与筛选">
        <Row gutter={[12, 8]} align="middle">
          <Col xs={24} sm={12} md={8}>
            <Input.Search
              allowClear
              placeholder="搜索标题 / 描述 / 证据限制 / 笔记"
              value={filters.q}
              onChange={(e) => {
                const next = { ...filters, q: e.target.value };
                setFilters(next);
                if (!e.target.value && filters.q) apply(next);
              }}
              onSearch={(value) => apply({ ...filters, q: value })}
              enterButton="搜索"
            />
          </Col>
          <Col xs={24} sm={12} md={5}>
            <Select
              allowClear
              style={{ width: '100%' }}
              placeholder="阶段"
              value={filters.stage || undefined}
              onChange={(value) => apply({ ...filters, stage: value ?? '' })}
              options={stages.map((stage) => ({ label: stage, value: stage }))}
            />
          </Col>
          <Col xs={24} sm={12} md={5}>
            <Input
              allowClear
              placeholder="主题 topic"
              value={filters.topic}
              onChange={(e) => setFilters({ ...filters, topic: e.target.value })}
              onPressEnter={() => apply({ ...filters })}
            />
          </Col>
          <Col xs={24} sm={12} md={4}>
            <Input
              allowClear
              placeholder="载体 medium"
              value={filters.medium}
              onChange={(e) => setFilters({ ...filters, medium: e.target.value })}
              onPressEnter={() => apply({ ...filters })}
            />
          </Col>
          <Col xs={24} sm={12} md={2}>
            <Space wrap>
              <Button onClick={() => apply({ ...filters })}>查询</Button>
              <Button onClick={() => apply(EMPTY_FILTERS)}>重置</Button>
            </Space>
          </Col>
        </Row>
        {data && (
          <div className="ra-muted ra-count">
            共 {data.total} 条记录 · 第 {page} / {totalPages} 页 · 本页 {items.length} 条
            {editing && ' · 有未保存的草稿（导入或翻页都不会丢失）'}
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
                      placeholder="我的笔记（保存在本地）"
                      value={draft.note}
                      onChange={(e) => updateDraft(item.id, { note: e.target.value })}
                    />
                    <Select
                      style={{ width: '100%' }}
                      value={draft.stage}
                      onChange={(value) => updateDraft(item.id, { stage: value })}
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
                      onClick={() => startDraft(item)}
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

      {data && data.total > 0 && (
        <div className="ra-pagination">
          <span className="ra-muted">
            共 {data.total} 条 · 第 {page} / {totalPages} 页 · 每页 {pageSize} 条
          </span>
          <Pagination
            current={page}
            pageSize={pageSize}
            total={data.total}
            pageSizeOptions={[10, 12, 20]}
            showSizeChanger
            showQuickJumper
            size="small"
            onChange={(next) => setPage(next)}
            onShowSizeChange={(_, size) => {
              setPageSize(size);
              setPage(1);
            }}
          />
        </div>
      )}

      {data && items.length === 0 && !loading && (
        <Card className="ra-empty">
          <Empty
            description={data.source.available ? '没有符合条件的记录，可先导入研究清单' : '缺少研究清单，暂无可展示资料'}
          />
        </Card>
      )}
    </div>
  );
}
