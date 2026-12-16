import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Segmented, Table } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  DownloadOutlined,
  FileExcelOutlined,
  InboxOutlined,
  PlusOutlined,
  ReloadOutlined,
  RightOutlined,
} from '@ant-design/icons';
import type { Batch } from '../types';
import { api, fileUrl, getSource } from '../api';
import { fmtRelative, fmtTime, pct } from '../lib/format';
import { batchStatusMeta } from '../lib/status';
import { PageHeader } from '../components/PageHeader';
import { StatTile } from '../components/StatTile';
import { Pill } from '../components/Pill';
import { EmptyState } from '../components/EmptyState';

type Filter = 'all' | 'todo' | 'running' | 'finished';

function matches(batch: Batch, filter: Filter): boolean {
  if (filter === 'all') return true;
  if (filter === 'todo') return ['identified', 'uploaded', 'created'].includes(batch.status);
  if (filter === 'running') return batch.status === 'running';
  return batch.status === 'finished';
}

function needsIdentify(batch: Batch): boolean {
  return ['identified', 'uploaded', 'created'].includes(batch.status);
}

export function BatchListPage() {
  const navigate = useNavigate();
  const { message } = AntApp.useApp();
  const [filter, setFilter] = useState<Filter>('all');
  // 有批次在批改时 3 秒刷一次；没有就 30 秒兜一次（后台可能被别人启动）。
  // 另外显式打开「切回窗口就刷」——全局是关掉的，列表页正好最需要它。
  const q = useQuery({
    queryKey: ['batches'],
    queryFn: api.listBatches,
    refetchInterval: (query) =>
      query.state.data?.some((b) => b.status === 'running') ? 3_000 : 30_000,
    refetchOnWindowFocus: true,
  });

  const batches = q.data ?? [];
  const counts = useMemo(
    () => ({
      all: batches.length,
      todo: batches.filter((b) => matches(b, 'todo')).length,
      running: batches.filter((b) => matches(b, 'running')).length,
      finished: batches.filter((b) => matches(b, 'finished')).length,
      needsHuman: batches.reduce((s, b) => s + b.stats.needs_human, 0),
    }),
    [batches],
  );

  const rows = batches.filter((b) => matches(b, filter));

  const openBatch = (b: Batch) => {
    navigate(needsIdentify(b) ? `/batches/${b.id}/identify` : `/batches/${b.id}`);
  };

  const exportBatchXlsx = (b: Batch) => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会导出本批汇总表');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/batches/${b.id}/export.xlsx`);
    a.click();
  };

  const exportBatchZip = (b: Batch) => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会把本批全部 PDF 打包');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/batches/${b.id}/export.zip`);
    a.click();
  };

  const columns: ColumnsType<Batch> = [
    {
      title: '批次',
      dataIndex: 'name',
      width: 300,
      render: (_, b) => (
        <div>
          <div className="row-main-title">{b.name}</div>
          <div className="cell-sub">
            <span className="mono">{b.id}</span>
            {b.track ? ` · ${b.track}` : ''}
            {b.event ? ` · ${b.event}` : ''}
          </div>
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 108,
      render: (status: string) => {
        const meta = batchStatusMeta(status);
        return <Pill tone={meta.tone}>{meta.label}</Pill>;
      },
    },
    {
      title: '进度',
      width: 210,
      render: (_, b) => {
        const { done, total } = b.stats;
        const p = pct(done, total);
        return (
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <div className={`mini-bar ${p === 100 ? 'ok' : ''}`}>
                <i style={{ width: `${p}%` }} />
              </div>
              <span className="small num" style={{ color: '#5b6472' }}>
                <b style={{ color: '#14171c' }}>{done}</b> / {total}
              </span>
            </div>
            <div className="cell-sub">{total ? `${p}% 已出分` : '尚未确认队伍'}</div>
          </div>
        );
      },
    },
    {
      title: '需人工',
      dataIndex: ['stats', 'needs_human'],
      width: 92,
      align: 'left',
      render: (n: number) =>
        n > 0 ? (
          <Pill tone="bad">{n} 队</Pill>
        ) : (
          <span className="faint">—</span>
        ),
    },
    {
      title: '更新时间',
      // 原来绑的是 created_at，状态变了这一列也不动，看着像"没刷新"。
      dataIndex: 'updated_at',
      width: 120,
      render: (iso: string | null | undefined, b: Batch) => {
        const t = iso || b.created_at;
        return (
          <span className="small muted" title={fmtTime(t)}>
            {fmtRelative(t)}
          </span>
        );
      },
    },
    {
      title: '',
      key: 'action',
      width: 210,
      align: 'right',
      render: (_, b) => {
        const confirm = needsIdentify(b);
        const finished = b.status === 'finished';
        return (
          <div className="row-end-cell">
            {finished && (
              <div className="row-hover-actions">
                <button
                  type="button"
                  className="row-quick-btn"
                  title="直接导出汇总表"
                  onClick={(e) => {
                    e.stopPropagation();
                    exportBatchXlsx(b);
                  }}
                >
                  <FileExcelOutlined />
                  汇总表
                </button>
                <button
                  type="button"
                  className="row-quick-btn"
                  title="直接打包下载全部报告"
                  onClick={(e) => {
                    e.stopPropagation();
                    exportBatchZip(b);
                  }}
                >
                  <DownloadOutlined />
                  PDF包
                </button>
              </div>
            )}
            {confirm ? (
              <span className="row-action-cta">
                去核对 <RightOutlined style={{ fontSize: 10 }} />
              </span>
            ) : (
              <span className="row-chevron">
                <RightOutlined />
              </span>
            )}
          </div>
        );
      },
    },
  ];

  return (
    <>
      <PageHeader
        breadcrumb={[{ label: '工作台' }]}
        title="批次"
        sub="每一批材料从上传、确认到出分，都在这张表里。"
        actions={
          <>
            <Button
              icon={<ReloadOutlined />}
              onClick={() => q.refetch()}
              loading={q.isFetching && !q.isLoading}
            >
              刷新
            </Button>
            <Link to="/batches/new">
              <Button type="primary" icon={<PlusOutlined />}>
                新建批次
              </Button>
            </Link>
          </>
        }
      />

      <div className="stat-grid">
        <StatTile label="批次总数" value={counts.all} hint="含试改与正式批次" />
        <StatTile
          label="批改中"
          value={counts.running}
          tone={counts.running ? 'accent' : undefined}
          hint={counts.running ? '后台正在跑，可离开页面' : '当前没有运行中的批次'}
        />
        <StatTile
          label="待确认"
          value={counts.todo}
          tone={counts.todo ? 'accent' : undefined}
          hint="识别完成、等人核对"
        />
        <StatTile
          label="需人工处理"
          value={counts.needsHuman}
          unit="队"
          tone={counts.needsHuman ? 'warn' : undefined}
          hint="失败 / 无效 / 缺报告"
        />
      </div>

      {q.isError && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 14, borderRadius: 10 }}
          message="批次列表加载失败"
          description={(q.error as Error)?.message}
          action={
            <Button size="small" onClick={() => q.refetch()}>
              重试
            </Button>
          }
        />
      )}

      <div className="card table-card">
        <div className="card-head">
          <div className="card-title">
            全部批次 <span className="count">{rows.length}</span>
          </div>
          <Segmented<Filter>
            value={filter}
            onChange={(v) => setFilter(v)}
            options={[
              { label: `全部 ${counts.all}`, value: 'all' },
              { label: `待确认 ${counts.todo}`, value: 'todo' },
              { label: `批改中 ${counts.running}`, value: 'running' },
              { label: `已完成 ${counts.finished}`, value: 'finished' },
            ]}
          />
        </div>

        <Table<Batch>
          rowKey="id"
          columns={columns}
          dataSource={rows}
          loading={q.isLoading}
          pagination={false}
          scroll={{ x: 1060 }}
          onRow={(b) => ({
            tabIndex: 0,
            className: 'clickable-row',
            onClick: () => openBatch(b),
            onKeyDown: (e) => {
              if (e.target !== e.currentTarget) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                openBatch(b);
              }
            },
          })}
          locale={{
            emptyText: q.isLoading ? (
              <div style={{ padding: 40 }} />
            ) : batches.length === 0 ? (
              <EmptyState
                icon={<InboxOutlined />}
                title="还没有批次"
                desc="先把安装包和队号名单传上来，识别完成后会停在这里等你确认。"
                action={
                  <Link to="/batches/new">
                    <Button type="primary" icon={<PlusOutlined />}>
                      上传第一批
                    </Button>
                  </Link>
                }
              />
            ) : (
              <EmptyState
                icon={<InboxOutlined />}
                title="没有符合条件的批次"
                desc="换个筛选条件看看。"
                action={
                  <Button onClick={() => setFilter('all')} size="small">
                    清除筛选
                  </Button>
                }
              />
            ),
          }}
        />
      </div>
    </>
  );
}
