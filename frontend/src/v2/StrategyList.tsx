import { useState } from 'react';
import { Button, Empty, Input, Modal, Space, Table, Tag } from 'antd';
import { FileTextOutlined, PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
export type ListedStrategy = {
  id: string;
  name: string;
  revision: number;
  updated_at?: string;
  run_count?: number;
};
export default function StrategyList({
  strategies,
  busy,
  onCreate,
  onOpen,
  onHistory,
  onCopy,
  onArchive,
  onArchived,
}: {
  strategies: ListedStrategy[];
  busy: boolean;
  onCreate: (name: string) => Promise<boolean>;
  onOpen: (id: string) => void;
  onHistory: (id: string) => void;
  onCopy: (id: string) => void;
  onArchive: (id: string) => void;
  onArchived: () => void;
}) {
  const [query, setQuery] = useState(''),
    [creating, setCreating] = useState(false),
    [name, setName] = useState('新策略');
  return (
    <div className="strategy-list">
      <div className="strategy-list-title">
        <h2>策略列表</h2>
        <Input.Search
          aria-label="搜索策略"
          placeholder="策略名称"
          allowClear
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ width: 260 }}
        />
      </div>
      <div className="strategy-list-actions">
        <Button
          type="primary"
          icon={<PlusOutlined />}
          onClick={() => {
            setName('新策略');
            setCreating(true);
          }}
        >
          新建空白策略
        </Button>
        <Button onClick={onArchived}>已归档策略</Button>
      </div>
      <p className="strategy-list-count">全部策略 · {strategies.length} 个</p>
      <Table
        rowKey="id"
        dataSource={strategies.filter((s) =>
          s.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
        )}
        locale={{
          emptyText: (
            <Empty description={query ? '未找到匹配策略' : '还没有策略，点击“新建空白策略”开始'} />
          ),
        }}
        pagination={{ pageSize: 10, showSizeChanger: true }}
        scroll={{ x: 800 }}
        columns={[
          {
            title: '名称',
            render: (_, s) => (
              <Button type="link" icon={<FileTextOutlined />} onClick={() => onOpen(s.id)}>
                {s.name}
              </Button>
            ),
          },
          { title: '分类', render: () => <Tag color="blue">Code</Tag> },
          {
            title: '最后修改时间',
            dataIndex: 'updated_at',
            render: (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm:ss') : '—'),
          },
          { title: '修订', dataIndex: 'revision', render: (v) => `r${v}` },
          {
            title: '历史回测',
            render: (_, s) => (
              <Button type="link" onClick={() => onHistory(s.id)}>
                {s.run_count ?? 0}
              </Button>
            ),
          },
          {
            title: '操作',
            render: (_, s) => (
              <Space>
                <Button size="small" disabled={busy} onClick={() => onCopy(s.id)}>
                  复制
                </Button>
                <Button
                  size="small"
                  disabled={busy}
                  onClick={() =>
                    Modal.confirm({
                      title: `归档“${s.name}”？`,
                      content: '保留策略修订和回测记录，可从已归档策略恢复。',
                      onOk: () => onArchive(s.id),
                    })
                  }
                >
                  归档
                </Button>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        title="新建空白策略"
        open={creating}
        confirmLoading={busy}
        okText="创建并编辑"
        cancelText="取消"
        onCancel={() => setCreating(false)}
        onOk={async () => {
          if (!name.trim()) return;
          if (await onCreate(name.trim())) setCreating(false);
        }}
      >
        <p>创建后直接进入编辑器，代码为空白。</p>
        <Input
          aria-label="新策略名称"
          autoFocus
          maxLength={200}
          value={name}
          onChange={(e) => setName(e.target.value)}
          status={!name.trim() ? 'error' : undefined}
        />
      </Modal>
    </div>
  );
}
