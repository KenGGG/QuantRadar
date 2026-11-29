import { useEffect, useMemo, useRef, useState, ReactNode } from 'react';
import { Button, Checkbox, Modal, Space, Alert } from 'antd';
import Editor, { loader } from '@monaco-editor/react';
import * as monaco from 'monaco-editor/editor/editor.api';
import 'monaco-editor/languages/definitions/python/register.js';
import EditorWorker from 'monaco-editor/editor/editor.worker.js?worker';
self.MonacoEnvironment = { getWorker: () => new EditorWorker() };
loader.config({ monaco });
import { parseCSV, Row, number } from './reportData';
import { observations, statistics } from './analytics';
import { Curve } from './BacktestDetail';

export default function Workbench({
  source,
  onSource,
  busy,
  onSave,
  onRun,
  controls,
  settings,
  dates,
  logs,
  runId,
  artifacts,
  onDetail,
  runName,
  dirty,
  initialCash,
  executionModel,
  submissionError,
  runStatus,
  runError,
}: {
  source: string;
  onSource: (s: string) => void;
  busy: boolean;
  onSave: () => void;
  onRun: () => void;
  controls: ReactNode;
  settings: ReactNode;
  dates: ReactNode;
  logs: string;
  runId?: string;
  artifacts: { name: string; bytes: number }[];
  onDetail: () => void;
  runName?: string;
  dirty: boolean;
  initialCash: number;
  executionModel?: string;
  submissionError?: string | null;
  runStatus?: string;
  runError?: string;
}) {
  const [settingsOpen, setSettingsOpen] = useState(false),
    [errorLogs, setErrorLogs] = useState(false),
    [collapse, setCollapse] = useState(false),
    [wrap, setWrap] = useState(false),
    [rows, setRows] = useState<Row[]>([]),
    [error, setError] = useState('');
  const editor = useRef<monaco.editor.IStandaloneCodeEditor | null>(null),
    runAction = useRef(onRun);
  runAction.current = onRun;
  const signature = artifacts
    .filter((a) => a.name === 'daily_records.csv')
    .map((a) => a.bytes)
    .join();
  useEffect(() => {
    const abort = new AbortController();
    setRows([]);
    setError('');
    if (runId && signature)
      fetch(`/api/v2/runs/${runId}/artifacts/daily_records.csv`, { signal: abort.signal })
        .then((r) => {
          if (!r.ok) throw Error('无法读取收益记录');
          return r.text();
        })
        .then((t) => setRows(parseCSV(t)))
        .catch((e) => {
          if (!abort.signal.aborted) setError(e.message);
        });
    return () => abort.abort();
  }, [runId, signature]);
  const chartRows = useMemo(
    () =>
      rows.map((r, i) => ({
        ...r,
        excess_returns_pct:
          number(r.benchmark_returns_pct) !== null
            ? String(
                ((1 + Number(r.returns_pct) / 100) / (1 + Number(r.benchmark_returns_pct) / 100) -
                  1) *
                  100,
              )
            : '',
        daily_pnl: String(
          Number(r.total_value) - Number(i ? rows[i - 1].total_value : initialCash),
        ),
      })),
    [rows, initialCash],
  );
  const metrics = useMemo(() => statistics(observations(rows)), [rows]);
  return (
    <>
      <Modal
        title="策略与回测设置"
        open={settingsOpen}
        onCancel={() => setSettingsOpen(false)}
        footer={<Button onClick={() => setSettingsOpen(false)}>完成</Button>}
        width={760}
      >
        <div className="editor-settings">
          {controls}
          {settings}
          <Checkbox checked={wrap} onChange={(e) => setWrap(e.target.checked)}>
            代码自动换行
          </Checkbox>
        </div>
      </Modal>
      <div className="strategy-workbench jq-workbench">
        <section className="editor-pane">
          <div className="jq-editor-toolbar">
            <Space>
              <Button loading={busy} onClick={onSave}>
                {dirty ? '保存' : '已保存'}
              </Button>
              <Button loading={busy} onClick={onRun} title="按当前参数运行并显示摘要（Ctrl+Alt+B）">
                编译运行
              </Button>
            </Space>
            <Space>
              <Button
                onClick={() => editor.current?.getAction('actions.find')?.run()}
                title="查找代码"
              >
                ⌕
              </Button>
              <Button onClick={() => setSettingsOpen(true)}>⚙ 设置</Button>
            </Space>
          </div>
          <div className="code-editor">
            <Editor
              height="100%"
              theme="vs-dark"
              language="python"
              value={source}
              onChange={(v) => onSource(v ?? '')}
              onMount={(e) => {
                editor.current = e;
                e.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyMod.Alt | monaco.KeyCode.KeyB, () =>
                  runAction.current(),
                );
              }}
              options={{
                minimap: { enabled: false },
                fontSize: 14,
                automaticLayout: true,
                editContext: false,
                readOnly: busy,
                wordWrap: wrap ? 'on' : 'off',
                scrollBeyondLastLine: false,
              }}
            />
          </div>
          <footer className="editor-footer">
            <span>Python · UTF-8</span>
            <span>{dirty ? '未保存修改' : '代码已保存'}</span>
          </footer>
        </section>
        <section className="preview-pane">
          <div className="jq-run-toolbar">
            {dates}
            <Button type="primary" loading={busy} onClick={onRun}>
              运行回测
            </Button>
          </div>
          <div className="jq-preview-metrics">
            {['策略收益', '基准收益', '阿尔法', '贝塔', '夏普比率', '最大回撤'].map((key) => (
              <div key={key}>
                <label>{key}</label>
                <strong>
                  {metrics[key] === null || metrics[key] === undefined
                    ? '—'
                    : `${Number(metrics[key]).toFixed(3)}${['策略收益', '基准收益', '最大回撤'].includes(key) ? '%' : ''}`}
                </strong>
              </div>
            ))}
          </div>
          {error && <Alert type="error" message={error} />}
          <div aria-live="polite">
            {submissionError ? (
              <Alert type="error" showIcon message={submissionError} />
            ) : busy ? (
              <Alert type="info" showIcon message="正在提交回测，请稍候…" />
            ) : runId ? (
              <Alert
                type={
                  runStatus === 'FAILED' || runStatus === 'INTERRUPTED'
                    ? 'error'
                    : runStatus === 'SUCCEEDED'
                      ? 'success'
                      : 'info'
                }
                showIcon
                message={`回测 ${runId.slice(0, 8)} · ${{ QUEUED: '排队中', RUNNING: '数据准备 / 回测运行中', SUCCEEDED: '已完成', FAILED: '失败', INTERRUPTED: '中断', CANCELLED: '已取消' }[runStatus ?? ''] ?? runStatus}`}
                description={runError}
                action={
                  <Button size="small" onClick={onDetail}>
                    查看详情
                  </Button>
                }
              />
            ) : null}
          </div>
          {executionModel === 'daily_open_approximation' && (
            <Alert
              type="warning"
              showIcon
              message="日线近似回测"
              description="盘中交易按当日开盘价模拟，并非真实9:35成交。"
            />
          )}
          <div className="jq-preview-result">
            {rows.length ? (
              <>
                <div className="jq-preview-caption">
                  {runName} · {runId?.slice(0, 8)}{' '}
                  <Button size="small" onClick={onDetail}>
                    回测详情
                  </Button>
                </div>
                <Curve rows={chartRows} />
              </>
            ) : (
              <div className="jq-preview-empty">
                {runId && ['QUEUED', 'RUNNING'].includes(runStatus ?? '')
                  ? '数据准备或回测正在进行，完成后将显示收益曲线；可在下方查看日志。'
                  : runStatus === 'FAILED'
                    ? '回测失败，请查看上方错误或回测详情。'
                    : '点击“编译运行”进行回测预览（Ctrl+Alt+B），或点击“运行回测”查看详细结果'}
              </div>
            )}
          </div>
          <div className="jq-editor-log-tabs">
            <button className={!errorLogs ? 'selected' : ''} onClick={() => setErrorLogs(false)}>
              日志
            </button>
            <button className={errorLogs ? 'selected' : ''} onClick={() => setErrorLogs(true)}>
              错误
            </button>
            <button className="log-collapse" onClick={() => setCollapse(!collapse)}>
              {collapse ? '展开' : '收起'}
            </button>
          </div>
          {!collapse && (
            <pre className="jq-editor-console">
              {(errorLogs
                ? logs
                    .split('\n')
                    .filter((l) => /ERROR|WARNING|Traceback|Exception/i.test(l))
                    .join('\n')
                : logs) || '暂无日志'}
            </pre>
          )}
        </section>
      </div>
    </>
  );
}
