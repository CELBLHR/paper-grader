import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Segmented, Table, Tooltip } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  BookOutlined,
  DeleteOutlined,
  ImportOutlined,
  ReloadOutlined,
  RightOutlined,
  StopOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import type { RubricSummary } from '../types';
import { api, ApiError } from '../api';
import { fmtRelative, fmtTime, truncate } from '../lib/format';
import { RUBRIC_SOURCE, rubricStatusMeta } from '../lib/status';
import { PageHeader } from '../components/PageHeader';
import { StatTile } from '../components/StatTile';
import { Pill } from '../components/Pill';
import { EmptyState } from '../components/EmptyState';

type Filter = 'all' | 'active' | 'draft' | 'archived';

function matches(r: RubricSummary, filter: Filter): boolean {
  return filter === 'all' ? true : r.status === filter;
}

/** 删除限制：系统自带的不可删；已被批次使用的不可删（只能停用） */
function deleteBlockReason(r: RubricSummary): string {
  if (r.source === 'builtin') return '系统自带的评分细则不能删除';
  if (r.used_batches > 0) return `已有 ${r.used_batches} 个批次在使用，不能删除；可以停用`;
  return '';
}

export function RubricListPage() {
  const navigate = useNavigate();
  const { message, modal } = AntApp.useApp();
  const qc = useQueryClient();
  const [filter, setFilter] = useState<Filter>('all');
  const q = useQuery({ queryKey: ['rubrics'], queryFn: () => api.listRubrics('all') });
  const all = q.data ?? [];

  const counts = useMemo(
    () => ({
      all: all.length,
      active: all.filter((r) => r.status === 'active').length,
      draft: all.filter((r) => r.status === 'draft').length,
      archived: all.filter((r) => r.status === 'archived').length,
    }),
    [all],
  );
  const rows = all.filter((r) => matches(r, filter));

  const invalidateLists = () => {
    void qc.invalidateQueries({ queryKey: ['rubrics'] });
  };

  const setArchived = (r: RubricSummary, archived: boolean) => {
    modal.confirm({
      title: archived ? `停用「${r.name}」？` : `恢复启用「${r.name}」？`,
      content: archived
        ? '停用后新建批次不能再选它；历史批次仍可正常查看和使用，随时可以恢复启用。'
        : '恢复后它会重新出现在新建批次的评分细则下拉框中。',
      okText: archived ? '停用' : '恢复启用',
      cancelText: '取消',
      onOk: async () => {
        try {
          await api.archiveRubric(r.id, archived);
          message.success(archived ? '已停用' : '已恢复启用');
          invalidateLists();
          void qc.invalidateQueries({ queryKey: ['rubric', r.id] });
        } catch (e) {
          message.error(e instanceof ApiError ? e.message : archived ? '停用失败' : '恢复失败');
        }
      },
    });
  };

  const remove = (r: RubricSummary) => {
    modal.confirm({
      title: `删除评分细则「${r.name}」？`,
      content: '删除后无法恢复，这份评分细则和上传的 PDF 会一并删除。',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await api.deleteRubric(r.id);
          message.success('已删除');
          invalidateLists();
        } catch (e) {
          message.error(e instanceof ApiError ? e.message : '删除失败');
        }
      },
    });
  };

  const columns: ColumnsType<RubricSummary> = [
    {
      title: '细则',
      dataIndex: 'name',
      width: 260,
      render: (_, r) => (
        <div style={{ minWidth: 0 }}>
          <div className="row-main-title" title={r.name}>
            {r.name}
          </div>
          <div className="cell-sub">
            {RUBRIC_SOURCE[r.source]}
            {r.source === 'imported' && r.source_file ? ` · ${truncate(r.source_file, 24)}` : ''}
          </div>
        </div>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 96,
      render: (status: string) => {
        const meta = rubricStatusMeta(status);
        return <Pill tone={meta.tone}>{meta.label}</Pill>;
      },
    },
    {
      title: '总分',
      dataIndex: 'total',
      width: 72,
      align: 'left',
      render: (n: number) => <span className="score-value">{n}</span>,
    },
    {
      title: '核对',
      dataIndex: 'valid',
      width: 88,
      render: (valid: boolean) =>
        valid ? <Pill tone="ok">无误</Pill> : <Pill tone="bad">需修改</Pill>,
    },
    {
      title: '已开启的自动核对',
      dataIndex: 'checks_summary',
      width: 210,
      render: (list: string[]) => {
        if (!list?.length) return <span className="faint small">无</span>;
        return (
          <Tooltip
            title={
              <div style={{ fontSize: 12, lineHeight: 1.7 }}>
                {list.map((s) => (
                  <div key={s}>· {s}</div>
                ))}
              </div>
            }
          >
            <div>
              {list.slice(0, 2).map((s) => (
                <div key={s} className="small muted cell-ellipsis" style={{ maxWidth: 190 }}>
                  {s}
                </div>
              ))}
              {list.length > 2 && <div className="cell-sub">还有 {list.length - 2} 项</div>}
            </div>
          </Tooltip>
        );
      },
    },
    {
      title: '用于批次',
      dataIndex: 'used_batches',
      width: 84,
      render: (n: number) =>
        n > 0 ? (
          <Tooltip title={`已有 ${n} 个批次在使用`}>
            <span className="num">{n}</span>
          </Tooltip>
        ) : (
          <span className="faint">0</span>
        ),
    },
    {
      title: '更新时间',
      dataIndex: 'updated_at',
      width: 100,
      render: (iso: string) => (
        <span className="small muted" title={fmtTime(iso)}>
          {fmtRelative(iso)}
        </span>
      ),
    },
    {
      title: '',
      key: 'action',
      width: 190,
      align: 'right',
      render: (_, r) => {
        const canDelete = !deleteBlockReason(r);
        const isDraft = r.status === 'draft';
        return (
          <div className="row-end-cell">
            <div className="row-hover-actions">
              {r.status === 'active' && (
                <button
                  type="button"
                  className="row-quick-btn"
                  title="停用该评分细则"
                  onClick={(e) => {
                    e.stopPropagation();
                    setArchived(r, true);
                  }}
                >
                  <StopOutlined />
                  停用
                </button>
              )}
              {r.status === 'archived' && (
                <button
                  type="button"
                  className="row-quick-btn"
                  title="恢复启用该评分细则"
                  onClick={(e) => {
                    e.stopPropagation();
                    setArchived(r, false);
                  }}
                >
                  <UndoOutlined />
                  恢复
                </button>
              )}
              {canDelete && (
                <button
                  type="button"
                  className="row-quick-btn row-quick-btn-danger"
                  title="删除评分细则"
                  onClick={(e) => {
                    e.stopPropagation();
                    remove(r);
                  }}
                >
                  <DeleteOutlined />
                  删除
                </button>
              )}
            </div>
            {isDraft ? (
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
        breadcrumb={[{ label: '评分标准' }]}
        title="评分细则"
        sub="上传评分细则 PDF，核对后即可启用；只有已启用的评分细则才能在新批次中选用。"
        actions={
          <>
            <Button
              icon={<ReloadOutlined />}
              onClick={() => void q.refetch()}
              loading={q.isFetching && !q.isLoading}
            >
              刷新
            </Button>
            <Link to="/rubrics/import">
              <Button type="primary" icon={<ImportOutlined />}>
                上传细则 PDF
              </Button>
            </Link>
          </>
        }
      />

      <div className="stat-grid">
        <StatTile label="细则总数" value={counts.all} hint="系统自带 + 上传" />
        <StatTile
          label="已启用"
          value={counts.active}
          tone={counts.active ? 'accent' : undefined}
          hint="可被新建批次选用"
        />
        <StatTile
          label="待确认"
          value={counts.draft}
          tone={counts.draft ? 'accent' : undefined}
          hint="待确认，暂不能用于新建批次"
        />
        <StatTile label="已停用" value={counts.archived} hint="历史批次仍可查看和使用" />
      </div>

      {q.isError && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 14, borderRadius: 10 }}
          message="评分细则列表加载失败"
          description={(q.error as Error)?.message}
          action={
            <Button size="small" onClick={() => void q.refetch()}>
              重试
            </Button>
          }
        />
      )}

      <div className="card table-card">
        <div className="card-head">
          <div className="card-title">
            全部评分细则 <span className="count">{rows.length}</span>
          </div>
          <Segmented<Filter>
            value={filter}
            onChange={(v) => setFilter(v)}
            options={[
              { label: `全部 ${counts.all}`, value: 'all' },
              { label: `已启用 ${counts.active}`, value: 'active' },
              { label: `待确认 ${counts.draft}`, value: 'draft' },
              { label: `已停用 ${counts.archived}`, value: 'archived' },
            ]}
          />
        </div>

        <Table<RubricSummary>
          rowKey="id"
          columns={columns}
          dataSource={rows}
          loading={q.isLoading}
          pagination={false}
          scroll={{ x: 1090 }}
          onRow={(r) => ({
            tabIndex: 0,
            className: 'clickable-row',
            onClick: () => navigate(`/rubrics/${r.id}`),
            onKeyDown: (e) => {
              if (e.target !== e.currentTarget) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                navigate(`/rubrics/${r.id}`);
              }
            },
          })}
          locale={{
            emptyText: q.isLoading ? (
              <div style={{ padding: 40 }} />
            ) : all.length === 0 ? (
              <EmptyState
                icon={<BookOutlined />}
                title="还没有评分细则"
                desc="上传一份评分细则 PDF，系统会识别指标、分值和可自动核对的项目，生成一份待确认的评分细则。"
                action={
                  <Link to="/rubrics/import">
                    <Button type="primary" icon={<ImportOutlined />}>
                      上传第一份评分细则
                    </Button>
                  </Link>
                }
              />
            ) : (
              <EmptyState
                icon={<BookOutlined />}
                title="没有符合条件的评分细则"
                desc="换个筛选条件看看。"
                action={
                  <Button size="small" onClick={() => setFilter('all')}>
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
