import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App as AntApp,
  Button,
  Input,
  InputNumber,
  Select,
  Switch,
  Table,
  Tooltip,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  DownloadOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  FileSearchOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  ThunderboltFilled,
} from '@ant-design/icons';
import type { Team, TeamStatus } from '../types';
import { api, ApiError, fileUrl, getSource } from '../api';
import {
  fmtClock,
  fmtTime,
  pct,
} from '../lib/format';
import {
  ABNORMAL_STATUS,
  batchStatusMeta,
  fontMeta,
  hasScore,
  teamStatusMeta,
  verifyMeta,
} from '../lib/status';
import { PageHeader } from '../components/PageHeader';
import { StatTile } from '../components/StatTile';
import { Pill } from '../components/Pill';
import { ScoreCell } from '../components/ScoreCell';
import { EmptyState } from '../components/EmptyState';

type SortKey = 'code' | 'score_desc' | 'score_asc' | 'status';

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

export function BoardPage() {
  const { bid = '' } = useParams();
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();

  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState<string>('');
  const [sort, setSort] = useState<SortKey>('code');
  const [onlyAbnormal, setOnlyAbnormal] = useState(false);
  const [reviewFilter, setReviewFilter] = useState<'all' | 'reviewed' | 'unreviewed'>('all');
  const [concurrency, setConcurrency] = useState(10);

  const batchQ = useQuery({ queryKey: ['batch', bid], queryFn: () => api.getBatch(bid) });
  const teamsQ = useQuery({ queryKey: ['teams', bid], queryFn: () => api.listTeams(bid) });
  const progressQ = useQuery({
    queryKey: ['progress', bid],
    queryFn: () => api.getProgress(bid),
    refetchInterval: (query) => (query.state.data?.running ? 3000 : false),
  });
  const rubricsQ = useQuery({ queryKey: ['rubrics'], queryFn: () => api.listRubrics('all') });

  const batch = batchQ.data;
  const rubricName = batch
    ? rubricsQ.data?.find((r) => r.id === batch.rubric_id)?.name
    : undefined;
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

  const statusOptions = useMemo(() => {
    // 界面把中间状态合并显示（如 gated / converted 都叫「待批改」），筛选也按显示标签合并
    const counts = new Map<string, number>();
    for (const t of teams) {
      const label = teamStatusMeta(t.status).label;
      counts.set(label, (counts.get(label) ?? 0) + 1);
    }
    return Array.from(counts.entries()).map(([label, n]) => ({
      value: label,
      label: `${label} ${n}`,
    }));
  }, [teams]);

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    let list = teams;
    if (kw) {
      list = list.filter(
        (t) => t.code.toLowerCase().includes(kw) || (t.school ?? '').toLowerCase().includes(kw),
      );
    }
    if (status) list = list.filter((t) => teamStatusMeta(t.status).label === status);
    if (onlyAbnormal) list = list.filter((t) => ABNORMAL_STATUS.has(t.status));
    if (reviewFilter === 'reviewed') list = list.filter((t) => t.reviewed);
    else if (reviewFilter === 'unreviewed') list = list.filter((t) => !t.reviewed);
    const arr = list.slice();
    if (sort === 'score_desc') {
      arr.sort((a, b) => Number(hasScore(b) ? b.total : -1) - Number(hasScore(a) ? a.total : -1));
    } else if (sort === 'score_asc') {
      arr.sort((a, b) => Number(hasScore(a) ? a.total : 999) - Number(hasScore(b) ? b.total : 999));
    } else if (sort === 'status') {
      arr.sort(
        (a, b) =>
          teamStatusMeta(a.status).label.localeCompare(teamStatusMeta(b.status).label, 'zh-CN') ||
          a.code.localeCompare(b.code),
      );
    } else {
      arr.sort((a, b) => a.code.localeCompare(b.code));
    }
    return arr;
  }, [teams, keyword, status, onlyAbnormal, reviewFilter, sort]);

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
        ['队号', '学校', '状态', '总分', '核对', '字体字号', '报告'],
        teams.map((t) => [
          t.code,
          t.school,
          teamStatusMeta(t.status).label,
          hasScore(t) ? (t.total ?? '') : '无分',
          t.verify ? verifyMeta(t.verify).label : '',
          t.font_status ? fontMeta(t.font_status).label : '',
          hasScore(t) ? '有' : '无',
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

  const openPdf = (code: string, dl = false) => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会返回 PDF 文件');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/teams/${bid}/${code}/report.pdf${dl ? '?dl=1' : ''}`);
    if (!dl) a.target = '_blank';
    a.click();
  };

  const columns: ColumnsType<Team> = [
    {
      title: '队号',
      dataIndex: 'code',
      width: 92,
      fixed: 'left',
      render: (code: string) => (
        <Link to={`/batches/${bid}/teams/${code}`} className="code-link">
          {code}
        </Link>
      ),
    },
    {
      title: '学校',
      dataIndex: 'school',
      width: 170,
      render: (school: string) => <span style={{ fontSize: 13 }}>{school || '—'}</span>,
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 104,
      render: (s: string) => {
        const m = teamStatusMeta(s);
        return <Pill tone={m.tone}>{m.label}</Pill>;
      },
    },
    {
      title: '总分',
      dataIndex: 'total',
      width: 80,
      align: 'left',
      render: (_, t) => <ScoreCell team={t} />,
    },
    {
      title: '核对',
      dataIndex: 'verify',
      width: 78,
      render: (v: Team['verify']) => {
        const m = verifyMeta(v);
        return v ? <Pill tone={m.tone} dot={false}>{m.label}</Pill> : <span className="faint">—</span>;
      },
    },
    {
      title: '字体字号',
      dataIndex: 'font_status',
      width: 96,
      render: (v: Team['font_status']) => {
        const m = fontMeta(v);
        if (!v) return <span className="faint">—</span>;
        return (
          <Tooltip
            title={
              v === 'unknown'
                ? '扫描件没有可读取的文字，无法核对字体；不会因此扣分'
                : undefined
            }
          >
            <span>
              <Pill tone={m.tone} dot={false}>
                {m.label}
              </Pill>
            </span>
          </Tooltip>
        );
      },
    },
    {
      title: '复核',
      key: 'reviewed',
      width: 92,
      render: (_, t) =>
        t.reviewed ? (
          <Tooltip
            title={`已人工复核${t.manual_by ? ` · ${t.manual_by}` : ''}${
              t.manual_at ? ` · ${fmtTime(t.manual_at)}` : ''
            }`}
          >
            <span>
              <Pill tone="ok" dot={false}>
                已复核
              </Pill>
            </span>
          </Tooltip>
        ) : (
          <span className="faint small">—</span>
        ),
    },
    {
      title: '报告',
      key: 'report',
      width: 104,
      render: (_, t) =>
        hasScore(t) ? (
          <span style={{ display: 'inline-flex', gap: 10 }}>
            <Link to={`/batches/${bid}/teams/${t.code}`} className="small">
              在线
            </Link>
            {t.has_pdf === false ? (
              // 后端明确告知 PDF 缺失（例如文件被清理）：不给死链，避免点了才 404
              <Tooltip title="报告 PDF 不存在，可重新导出">
                <span className="faint small">无 PDF</span>
              </Tooltip>
            ) : (
              <button
                type="button"
                onClick={() => openPdf(t.code, true)}
                className="linklike small"
                style={{
                  background: 'none',
                  border: 0,
                  padding: 0,
                  cursor: 'pointer',
                  color: '#2b54d9',
                  font: 'inherit',
                  fontSize: 12,
                }}
              >
                PDF
              </button>
            )}
          </span>
        ) : (
          <span className="faint small">—</span>
        ),
    },
    {
      title: '说明',
      dataIndex: 'error',
      width: 180,
      render: (err: string | null) =>
        err ? (
          <Tooltip title={err}>
            <span className="small cell-ellipsis" style={{ color: '#8a1c13' }}>
              {err}
            </span>
          </Tooltip>
        ) : (
          <span className="faint small">—</span>
        ),
    },
  ];

  const total = teams.length;
  const shown = rows.length;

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
  const p = stats ? pct(stats.done, stats.total) : 0;
  const needsHuman = stats?.needs_human ?? 0;
  const gradable = Math.max(1, (stats?.total ?? total) - needsHuman);
  const needConfirmFirst =
    ['identified', 'uploaded', 'created'].includes(batch.status) && teams.length === 0;

  return (
    <>
      <PageHeader
        back={{ to: '/', label: '返回批次列表' }}
        eyebrow={
          <>
            队列看板 <span className="sep">/</span> <span className="mono">{bid}</span>
          </>
        }
        title={batch.name}
        sub={
          <>
            <Pill tone={meta.tone}>{meta.label}</Pill>
            <span>评分标准：{rubricName ?? '—'}</span>
            <span className="sep" style={{ color: '#d3d7dd' }}>
              ·
            </span>
            <span>{total} 队</span>
          </>
        }
        actions={
          <>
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
            <Button icon={<DownloadOutlined />} onClick={exportZip}>
              打包下载
            </Button>
          </>
        }
      />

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
              {needsHuman > 0 && <span>另有 {needsHuman} 队需人工</span>}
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

      <div className="stat-grid">
        <StatTile label="队伍" value={stats?.total ?? total} hint="本批队伍总数" />
        <StatTile
          label="已完成"
          value={stats?.done ?? 0}
          tone={(stats?.done ?? 0) > 0 ? 'accent' : undefined}
          hint={`${p}% 已出分`}
        />
        <StatTile label="待处理" value={stats?.pending ?? 0} hint="等待批改 / 批改中 / 待核对" />
        <StatTile
          label="需人工"
          value={stats?.needs_human ?? 0}
          unit="队"
          tone={(stats?.needs_human ?? 0) > 0 ? 'warn' : undefined}
          hint="失败 / 无效 / 缺报告"
        />
      </div>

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
          <div className="actions-card">
            {(stats?.pending ?? 0) > 0 && !running ? (
              <>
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
                <span className="small faint">一般保持默认即可；同时批改的篇数越多，占用的资源越多。</span>
              </>
            ) : running ? (
              <span className="small" style={{ color: '#1d4ed8' }}>
                <ThunderboltFilled style={{ marginRight: 6 }} />
                正在批改，进度会自动更新；可以关闭本页，稍后回来查看。
              </span>
            ) : (
              <span className="small muted">
                队列已处理完。可导出汇总表或打包下载全部报告。
              </span>
            )}
            <div className="spacer" style={{ marginLeft: 'auto' }} />
            <Button type="text" icon={<FileExcelOutlined />} onClick={exportXlsx}>
              汇总表
            </Button>
            <Button type="text" icon={<DownloadOutlined />} onClick={exportZip}>
              全部报告
            </Button>
          </div>

          {progress?.error && (
            <Alert
              type="error"
              showIcon
              style={{ marginBottom: 14, borderRadius: 10 }}
              message="上次批改中途停止了"
              description={progress.error}
            />
          )}

          <div className="card table-card">
            <div className="card-head" style={{ flexWrap: 'wrap', rowGap: 10 }}>
              <div className="toolbar">
                <Input.Search
                  allowClear
                  placeholder="搜队号或学校"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  style={{ width: 220 }}
                />
                <Select
                  allowClear
                  placeholder="全部状态"
                  value={status || undefined}
                  onChange={(v) => setStatus(v ?? '')}
                  options={statusOptions}
                  style={{ width: 150 }}
                />
                <Select<'all' | 'reviewed' | 'unreviewed'>
                  value={reviewFilter}
                  onChange={setReviewFilter}
                  style={{ width: 132 }}
                  options={[
                    { value: 'all', label: '全部复核状态' },
                    { value: 'reviewed', label: '已复核' },
                    { value: 'unreviewed', label: '未复核' },
                  ]}
                />
                <Select<SortKey>
                  value={sort}
                  onChange={setSort}
                  style={{ width: 156 }}
                  options={[
                    { value: 'code', label: '按队号' },
                    { value: 'score_desc', label: '分数从高到低' },
                    { value: 'score_asc', label: '分数从低到高' },
                    { value: 'status', label: '按状态' },
                  ]}
                />
                <span className="small muted" style={{ display: 'inline-flex', gap: 8 }}>
                  <Switch size="small" checked={onlyAbnormal} onChange={setOnlyAbnormal} />
                  只看需人工
                </span>
              </div>
              <div className="count-hint">
                共 {total} 队
                {shown !== total ? `，当前显示 ${shown} 队` : ''}
              </div>
            </div>

            <Table<Team>
              rowKey="code"
              columns={columns}
              dataSource={rows}
              scroll={{ x: 1012 }}
              rowClassName={(t) => (ABNORMAL_STATUS.has(t.status) ? 'row-abnormal' : '')}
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
                    title={total === 0 ? '还没有队伍' : '没有匹配的队伍'}
                    desc={
                      total === 0
                        ? '确认识别结果后，队伍会出现在这里。'
                        : '换个关键词或状态再试一次。'
                    }
                    action={
                      total > 0 ? (
                        <Button
                          size="small"
                          onClick={() => {
                            setKeyword('');
                            setStatus('');
                            setOnlyAbnormal(false);
                            setReviewFilter('all');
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

      {teams.some((t) => t.status === 'failed') && (
        <div className="notice bad" style={{ marginTop: 14 }}>
          <span>
            有 {teams.filter((t) => t.status === 'failed').length} 队批改失败，分数列显示为「无分」。
            失败原因见「说明」列；这批队伍不会用 0 分或估算分代替。
          </span>
        </div>
      )}
    </>
  );
}
