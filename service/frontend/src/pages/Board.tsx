import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, InputNumber, Table, Tooltip } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  DownloadOutlined,
  FileExcelOutlined,
  FileSearchOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  RightOutlined,
  ThunderboltFilled,
} from '@ant-design/icons';
import type { Team } from '../types';
import {
  ABNORMAL_STATUS,
  batchStatusMeta,
  hasScore,
  teamStatusMeta,
  type Tone,
} from '../lib/status';
import { api, ApiError, fileUrl, getSource } from '../api';
import { fmtClock, fmtScore, fmtTime, pct } from '../lib/format';
import { PageHeader } from '../components/PageHeader';
import { Pill } from '../components/Pill';
import { EmptyState } from '../components/EmptyState';

type QueueTab = 'all' | 'warn' | 'reviewed';

function downloadCsv(filename: string, header: string[], rows: (string | number)[][]) {
  const esc = (v: string | number) => {
    const s = String(v ?? '');
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const text = `\ufeff${[header, ...rows].map((r) => r.map(esc).join(',')).join('\n')}`;
  const blob = new Blob([text], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function boardStatus(t: Team): { label: string; tone: Tone } {
  if (t.reviewed) return { label: '已人工复核', tone: 'run' };
  if (ABNORMAL_STATUS.has(t.status)) return { label: '需人工核对', tone: 'warn' };
  return teamStatusMeta(t.status);
}

export function BoardPage() {
  const { bid = '' } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();

  const [keyword, setKeyword] = useState('');
  const [tab, setTab] = useState<QueueTab>('all');
  const [concurrency, setConcurrency] = useState(10);

  const batchQ = useQuery({ queryKey: ['batch', bid], queryFn: () => api.getBatch(bid) });
  const teamsQ = useQuery({ queryKey: ['teams', bid], queryFn: () => api.listTeams(bid) });
  const progressQ = useQuery({
    queryKey: ['progress', bid],
    queryFn: () => api.getProgress(bid),
    refetchInterval: (query) => (query.state.data?.running ? 3000 : false),
  });

  const batch = batchQ.data;
  const teams = teamsQ.data ?? [];
  const progress = progressQ.data;
  const running = progress?.running ?? batch?.status === 'running';
  const stats = progress?.stats ?? batch?.stats;

  // 从“运行中”落到“已结束”时刷新一次队伍与批次，避免停在旧数据
  const wasRunning = useRef(false);
  useEffect(() => {
    if (running) {
      wasRunning.current = true;
      return;
    }
    if (wasRunning.current) {
      wasRunning.current = false;
      void qc.invalidateQueries({ queryKey: ['teams', bid] });
      void qc.invalidateQueries({ queryKey: ['batch', bid] });
      void qc.invalidateQueries({ queryKey: ['batches'] });
    }
  }, [running, bid, qc]);

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      void qc.invalidateQueries({ queryKey: ['teams', bid] });
    }, 5000);
    return () => clearInterval(timer);
  }, [running, bid, qc]);

  const counts = useMemo(
    () => ({
      all: teams.length,
      warn: teams.filter((t) => ABNORMAL_STATUS.has(t.status)).length,
      reviewed: teams.filter((t) => t.reviewed).length,
    }),
    [teams],
  );

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    let list = teams;
    if (kw) {
      list = list.filter(
        (t) =>
          t.code.toLowerCase().includes(kw) ||
          (t.school ?? '').toLowerCase().includes(kw) ||
          (t.title ?? '').toLowerCase().includes(kw),
      );
    }
    if (tab === 'warn') list = list.filter((t) => ABNORMAL_STATUS.has(t.status));
    else if (tab === 'reviewed') list = list.filter((t) => t.reviewed);
    return list.slice().sort((a, b) => a.code.localeCompare(b.code));
  }, [teams, keyword, tab]);

  const startRun = () => {
    modal.confirm({
      title: '开始批改',
      icon: <ThunderboltFilled style={{ color: '#2b54d9' }} />,
      content: (
        <div style={{ fontSize: 13 }}>
          <div>
            还有 {stats?.pending ?? 0} 队待批改，将同时批改 {concurrency} 篇，每篇约 2–4 分钟。
          </div>
          <div style={{ color: '#667080', marginTop: 6 }}>
            开始后可以关闭本页，稍后回来查看进度。
          </div>
        </div>
      ),
      okText: '开始批改',
      cancelText: '取消',
      onOk: async () => {
        try {
          const r = await api.startRun(bid, concurrency);
          if (r.started) {
            message.success('已开始批改');
            void qc.invalidateQueries({ queryKey: ['progress', bid] });
            void qc.invalidateQueries({ queryKey: ['batch', bid] });
          } else {
            message.warning(r.reason || '没有启动');
          }
        } catch (e) {
          message.error(e instanceof ApiError ? e.message : '启动失败');
        }
      },
    });
  };

  const exportXlsx = () => {
    if (getSource() === 'mock') {
      downloadCsv(
        `${bid}_汇总.csv`,
        ['队号', '学校', '作品名称', '状态', '总分', 'AI 原判总分'],
        teams.map((t) => [
          t.code,
          t.school,
          t.title ?? '',
          boardStatus(t).label,
          hasScore(t) ? (t.total ?? '') : '无分',
          t.ai_total ?? '',
        ]),
      );
      message.info('演示模式：已按汇总表列结构导出 CSV；正式环境导出 xlsx');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/batches/${bid}/export.xlsx`);
    a.click();
  };

  const exportZip = () => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会把本批全部 PDF 打包为 zip');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/batches/${bid}/export.zip`);
    a.click();
  };

  const openPdf = (code: string) => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会返回 PDF 文件');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/teams/${bid}/${code}/report.pdf?dl=1`);
    a.click();
  };

  const columns: ColumnsType<Team> = [
    {
      title: '队号',
      dataIndex: 'code',
      width: 92,
      render: (code: string) => (
        <span className="mono row-main-title">{code}</span>
      ),
    },
    {
      title: '参赛单位',
      dataIndex: 'school',
      width: 176,
      render: (school: string) => (
        <span style={{ fontSize: 13 }}>{school || '—'}</span>
      ),
    },
    {
      title: '作品名称',
      dataIndex: 'title',
      ellipsis: true,
      render: (title: string | null) => (
        <span className="queue-work-title" title={title ?? undefined}>
          {title || '—'}
        </span>
      ),
    },
    {
      title: '状态',
      key: 'status',
      width: 132,
      render: (_, t) => {
        const m = boardStatus(t);
        const tip = t.reviewed
          ? `已人工复核${t.manual_by ? ` · ${t.manual_by}` : ''}${
              t.manual_at ? ` · ${fmtTime(t.manual_at)}` : ''
            }`
          : ABNORMAL_STATUS.has(t.status)
            ? t.error || teamStatusMeta(t.status).label
            : undefined;
        return (
          <Tooltip title={tip}>
            <span>
              <Pill tone={m.tone}>{m.label}</Pill>
            </span>
          </Tooltip>
        );
      },
    },
    {
      title: '总分',
      dataIndex: 'total',
      width: 126,
      render: (_, t) => {
        if (!hasScore(t)) return <span className="faint">无分</span>;
        const diff = t.ai_total !== null && t.ai_total !== undefined && t.ai_total !== t.total;
        return (
          <span className="queue-score">
            <span
              className="mono"
              style={{
                fontWeight: 700,
                color: diff ? 'var(--primary-2)' : undefined,
              }}
            >
              {fmtScore(t.total)}
            </span>
            {diff && (
              <span
                className="queue-ai-origin mono"
                title={`AI 原判总分 ${fmtScore(t.ai_total)}`}
                style={{ textDecoration: 'line-through' }}
              >
                {fmtScore(t.ai_total)}
              </span>
            )}
          </span>
        );
      },
    },
    {
      title: '',
      key: 'action',
      width: 116,
      align: 'right',
      render: (_, t) => (
        <div className="row-end-cell">
          {hasScore(t) && t.has_pdf !== false && (
            <button
              type="button"
              className="row-quick-btn queue-pdf-btn"
              title="下载评分报告 PDF"
              onClick={(e) => {
                e.stopPropagation();
                openPdf(t.code);
              }}
            >
              <DownloadOutlined />
              PDF
            </button>
          )}
          <span className="row-chevron">
            <RightOutlined />
          </span>
        </div>
      ),
    },
  ];

  if (batchQ.isLoading || teamsQ.isLoading) {
    return (
      <PageHeader eyebrow="队列看板" title="加载中…" sub="正在读取批次与队伍" />
    );
  }

  if (batchQ.isError || !batch) {
    return (
      <>
        <PageHeader back={{ to: '/', label: '返回批次列表' }} eyebrow="队列看板" title="批次不存在" />
        <Alert
          type="error"
          showIcon
          message="读取批次失败"
          description={(batchQ.error as Error)?.message ?? '该批次可能已被删除'}
        />
      </>
    );
  }

  const meta = batchStatusMeta(batch.status);
  const gradable = Math.max(1, (stats?.total ?? teams.length) - (stats?.needs_human ?? 0));
  const needConfirmFirst =
    ['identified', 'uploaded', 'created'].includes(batch.status) && teams.length === 0;

  const hasPending = !running && (stats?.pending ?? 0) > 0;

  return (
    <>
      <div className="breadcrumb">
        <Link to="/">批次</Link>
        <span className="sep">/</span>
        <span className="curr">
          {batch.name} · {batch.id}
        </span>
      </div>
      <div className="page-head">
        <div>
          <div className="page-title-row">
            <h1 className="page-title">队列看板</h1>
            <Pill tone={meta.tone}>{meta.label}</Pill>
          </div>
          <p className="page-sub">
            点击任意队伍进入报告页，可在报告页左侧直接连续切换本批次全部队伍。
          </p>
        </div>
        <div className="head-actions">
          <Tooltip title="重新读取">
            <Button
              icon={<ReloadOutlined />}
              onClick={() => {
                void batchQ.refetch();
                void teamsQ.refetch();
                void progressQ.refetch();
              }}
            />
          </Tooltip>
          <Button icon={<FileExcelOutlined />} onClick={exportXlsx}>
            导出汇总表
          </Button>
          <Button
            type={hasPending || needConfirmFirst ? 'default' : 'primary'}
            icon={<DownloadOutlined />}
            onClick={exportZip}
          >
            打包下载
          </Button>
        </div>
      </div>

      {running && (
        <div className="run-panel">
          <div className="run-icon">
            <ThunderboltFilled />
          </div>
          <div className="run-main">
            <div className="run-title">批改进行中</div>
            <div className="run-sub">
              <span>
                已运行 <b>{fmtClock(progress?.elapsed_s ?? 0)}</b>
              </span>
              <span>
                已出分 <b>{progress?.scored ?? stats?.done ?? 0}</b> / {gradable}
              </span>
              {(stats?.needs_human ?? 0) > 0 && (
                <span>另有 {stats?.needs_human ?? 0} 队需人工</span>
              )}
              <span>进度会自动更新</span>
              <span style={{ color: '#9fb6ff' }}>可以关闭本页，稍后回来查看</span>
            </div>
            <div className="run-progress">
              <i style={{ width: `${pct(progress?.scored ?? 0, gradable)}%` }} />
            </div>
          </div>
          <div className="run-nums">
            <div className="big">
              {progress?.scored ?? stats?.done ?? 0}
              <span> / {gradable}</span>
            </div>
            <div className="cap">已出分 / 可批改</div>
          </div>
        </div>
      )}

      {!running && (stats?.pending ?? 0) > 0 && (
        <div className="actions-card">
          <Button type="primary" icon={<PlayCircleOutlined />} onClick={startRun}>
            开始批改
          </Button>
          <div className="conc-field">
            同时批改篇数
            <InputNumber
              min={1}
              max={30}
              value={concurrency}
              onChange={(v) => setConcurrency(Number(v) || 10)}
              style={{ width: 70 }}
              size="small"
            />
          </div>
          <span className="small faint">
            一般保持默认即可；同时批改的篇数越多，占用的资源越多。
          </span>
        </div>
      )}

      {needConfirmFirst ? (
        <div className="card">
          <EmptyState
            icon={<FileSearchOutlined />}
            title="这个批次还没有确认识别结果"
            desc="先在识别确认页核对每队的主报告与名单差异，确认后队伍才会进入队列。"
            action={
              <Link to={`/batches/${bid}/identify`}>
                <Button type="primary">去识别确认</Button>
              </Link>
            }
          />
        </div>
      ) : (
        <>
          {progress?.error && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 14, borderRadius: 10 }}
              message="上次批改中途停止了"
              description={progress.error}
            />
          )}

          <div className="card table-card queue-card">
            <div className="queue-toolbar">
              <div className="seg-tabs" role="tablist" aria-label="队伍筛选">
                <button
                  type="button"
                  className={`seg-tab${tab === 'all' ? ' active' : ''}`}
                  onClick={() => setTab('all')}
                >
                  全部 {counts.all}
                </button>
                <button
                  type="button"
                  className={`seg-tab${tab === 'warn' ? ' active' : ''}`}
                  onClick={() => setTab('warn')}
                >
                  需人工 {counts.warn}
                </button>
                <button
                  type="button"
                  className={`seg-tab${tab === 'reviewed' ? ' active' : ''}`}
                  onClick={() => setTab('reviewed')}
                >
                  已人工复核 {counts.reviewed}
                </button>
              </div>
              <div className="queue-toolbar-right">
                <span className="queue-tip">点击整行查看 / 复核报告</span>
                <input
                  className="toolbar-search"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="搜队号、学校或作品名…"
                  aria-label="搜索队伍"
                />
              </div>
            </div>

            <Table<Team>
              rowKey="code"
              columns={columns}
              dataSource={rows}
              scroll={{ x: 960 }}
              onRow={(t) => ({
                tabIndex: 0,
                className: `clickable-row${
                  ABNORMAL_STATUS.has(t.status) && !t.reviewed ? ' queue-row-warn' : ''
                }`,
                onClick: () => navigate(`/batches/${bid}/teams/${t.code}`),
                onKeyDown: (e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    navigate(`/batches/${bid}/teams/${t.code}`);
                  }
                },
              })}
              pagination={{
                pageSize: 20,
                showSizeChanger: true,
                pageSizeOptions: [20, 50, 100],
                showTotal: (n) => `共 ${n} 队`,
                size: 'small',
              }}
              locale={{
                emptyText: (
                  <EmptyState
                    icon={<FileSearchOutlined />}
                    title={teams.length === 0 ? '还没有队伍' : '没有匹配的队伍'}
                    desc={
                      teams.length === 0
                        ? '确认识别结果后，队伍会出现在这里。'
                        : '换个关键词或筛选条件再试一次。'
                    }
                    action={
                      teams.length > 0 ? (
                        <Button
                          size="small"
                          onClick={() => {
                            setKeyword('');
                            setTab('all');
                          }}
                        >
                          清除筛选
                        </Button>
                      ) : undefined
                    }
                  />
                ),
              }}
            />
          </div>
        </>
      )}
    </>
  );
}
