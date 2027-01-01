import { Component, lazy, Suspense, useEffect, useRef, type ReactNode } from 'react';
import { Alert, Button, Spin } from 'antd';
import {
  DotChartOutlined,
  BarChartOutlined,
  FundProjectionScreenOutlined,
  PartitionOutlined,
  ProfileOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import './validationCenter.css';

const views = [
  {
    id: 'robustness',
    title: '稳健性验证',
    icon: <FundProjectionScreenOutlined />,
    panel: lazy(() => import('./ValidationRobustness')),
  },
  {
    id: 'etf',
    title: '三因子对照',
    icon: <BarChartOutlined />,
    panel: lazy(() => import('./ValidationEtf')),
  },
  {
    id: 'white',
    title: '白马排名',
    icon: <DotChartOutlined />,
    panel: lazy(() => import('./ValidationWhite')),
  },
  {
    id: 'execution',
    title: '成交与容量',
    icon: <SwapOutlined />,
    panel: lazy(() => import('./ValidationExecution')),
  },
  {
    id: 'book',
    title: '组合配置',
    icon: <PartitionOutlined />,
    panel: lazy(() => import('./ValidationBook')),
  },
  {
    id: 'ledger',
    title: '实验登记',
    icon: <ProfileOutlined />,
    panel: lazy(() => import('./ValidationLedger')),
  },
];

class PanelBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <Alert
        showIcon
        type="error"
        message="无法显示这项验证，已保留原始研究记录。"
        action={<Button onClick={() => window.location.reload()}>重新加载</Button>}
      />
    );
  }
}

export default function ValidationCenter({
  view,
  navigate,
}: {
  view: string | null;
  navigate: (key: string) => void;
}) {
  const selected = views.find((item) => view === item.id) ?? views[0];
  const Panel = selected.panel;
  const active = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    const tab = active.current;
    const strip = tab?.parentElement;
    if (!tab || !strip) return;
    const edge = tab.getBoundingClientRect();
    const bounds = strip.getBoundingClientRect();
    if (edge.right > bounds.right) strip.scrollLeft += edge.right - bounds.right + 8;
    else if (edge.left < bounds.left) strip.scrollLeft -= bounds.left - edge.left + 8;
  }, [selected]);
  return (
    <section className="validation-center" aria-label="策略验证">
      <header className="validation-heading">
        <h1>策略验证</h1>
        <span>本地研究 · 历史模拟</span>
      </header>
      <nav className="validation-sections" aria-label="验证项目">
        {views.map((item) => (
          <a
            key={item.id}
            ref={selected === item ? active : undefined}
            href={`?section=validation&view=${item.id}`}
            aria-current={selected === item ? 'page' : undefined}
            onClick={(event) => {
              if (
                event.metaKey ||
                event.ctrlKey ||
                event.altKey ||
                event.shiftKey ||
                event.button !== 0
              )
                return;
              event.preventDefault();
              if (selected !== item) navigate(item.id);
            }}
          >
            {item.icon}
            {item.title}
          </a>
        ))}
      </nav>
      <PanelBoundary key={selected.id}>
        <Suspense fallback={<Spin className="validation-loading" aria-label="载入验证项目" />}>
          <Panel />
        </Suspense>
      </PanelBoundary>
    </section>
  );
}
