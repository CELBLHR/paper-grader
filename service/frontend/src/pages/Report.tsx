import { useMemo } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Skeleton, Tooltip } from 'antd';
import {
  DownloadOutlined,
  EditOutlined,
  ExportOutlined,
  FileExcelOutlined,
  FileTextOutlined,
  UndoOutlined,
} from '@ant-design/icons';
import type { Team } from '../types';
import { api, ApiError, fileUrl, getSource } from '../api';
import { extractToc, fmtScore, fmtSecs, fmtTime } from '../lib/format';
import { fontMeta, hasScore, teamStatusMeta, verifyMeta } from '../lib/status';
import { PageHeader } from '../components/PageHeader';
import { Pill } from '../components/Pill';
import { EmptyState } from '../components/EmptyState';
import { MarkdownDoc } from '../components/MarkdownDoc';

function openPdf(bid: string, code: string, dl: boolean, notify: (m: string) => void) {
  if (getSource() === 'mock') {
    notify('演示模式：正式环境会返回这篇报告的 PDF');
    return;
  }
  const a = document.createElement('a');
  a.href = fileUrl(`/teams/${bid}/${code}/report.pdf${dl ? '?dl=1' : ''}`);
  if (!dl) {
    a.target = '_blank';
    a.rel = 'noreferrer';
  }
  a.click();
}

function MetaStrip({ team }: { team: Team }) {
  const verify = verifyMeta(team.verify);
  const font = fontMeta(team.font_status);
  return (
    <div className="meta-strip">
      <div className="meta-cell primary">
        <div className="meta-k">总分</div>
        <div className="meta-v huge">
          {hasScore(team) ? (
            fmtScore(team.total)
          ) : (
            <span style={{ fontSize: 20, color: '#98a0aa', fontWeight: 500 }}>无分</span>
          )}
          {hasScore(team) && (
            <span style={{ fontSize: 12, color: '#98a0aa', fontWeight: 500 }}>/ 100</span>
          )}
        </div>
      </div>
      <div className="meta-cell">
        <div className="meta-k">自动核对</div>
        <div className="meta-v">
          {team.verify ? (
            <Pill tone={verify.tone} dot={false}>
              {verify.label}
            </Pill>
          ) : (
            <span className="faint">—</span>
          )}
        </div>
      </div>
      <div className="meta-cell">
        <div className="meta-k">字体字号</div>
        <div className="meta-v">
          {team.font_status ? (
            <Tooltip
              title={
                team.font_status === 'unknown'
                  ? '扫描件没有可读取的文字，无法核对字体；不会因此扣分'
                  : undefined
              }
            >
              <span>
                <Pill tone={font.tone} dot={false}>
                  {font.label}
                </Pill>
              </span>
            </Tooltip>
          ) : (
            <span className="faint">—</span>
          )}
        </div>
      </div>
      <div className="meta-cell">
        <div className="meta-k">耗时</div>
        <div className="meta-v">{fmtSecs(team.secs)}</div>
      </div>
    </div>
  );
}

export function ReportPage() {
  const { bid = '', code = '' } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const reportQ = useQuery({
    queryKey: ['report', bid, code],
    queryFn: () => api.getTeamReport(bid, code),
  });

  const data = reportQ.data;
  const team = data?.team;
  const markdown = data?.report_markdown ?? '';
  const toc = useMemo(() => extractToc(markdown).filter((i) => i.level === 2), [markdown]);
  const meta = team ? teamStatusMeta(team.status) : null;
  const manual = data?.manual ?? null;
  const canReview = Boolean(data?.report && data?.rubric && team && hasScore(team));

  const resetReview = () => {
    modal.confirm({
      title: '恢复 AI 原判',
      content: '将丢弃人工复核的分数与文字，恢复为 AI 原判并重新生成 PDF。此操作不能撤销。',
      okText: '恢复 AI 原判',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const res = await api.resetTeamReport(bid, code);
          qc.setQueryData(['report', bid, code], res);
          void qc.invalidateQueries({ queryKey: ['teams', bid] });
          void qc.invalidateQueries({ queryKey: ['batch', bid] });
          message.success('已恢复 AI 原判');
        } catch (e) {
          message.error(
            e instanceof ApiError ? e.detail || e.message : '恢复失败，请稍后重试',
          );
        }
      },
    });
  };

  if (reportQ.isLoading) {
    return (
      <>
        <PageHeader eyebrow="报告" title={<Skeleton.Input active style={{ width: 260 }} />} />
        <div className="card card-pad">
          <Skeleton active paragraph={{ rows: 12 }} />
        </div>
      </>
    );
  }

  if (reportQ.isError || !team) {
    return (
      <>
        <PageHeader back={{ to: `/batches/${bid}`, label: '返回看板' }} eyebrow="报告" title="队伍不存在" />
        <Alert
          type="error"
          showIcon
          message="读取报告失败"
          description={(reportQ.error as Error)?.message}
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        back={{ to: `/batches/${bid}`, label: '返回看板' }}
        eyebrow={
          <>
            报告 <span className="sep">/</span> <span className="mono">{bid}</span>{' '}
            <span className="sep">/</span> <span className="mono">{code}</span>
          </>
        }
        title={
          <>
            <span className="mono" style={{ fontSize: 22, letterSpacing: '-0.01em' }}>
              {team.code}
            </span>
            <span style={{ fontWeight: 500, color: '#3a414c' }}>{team.school}</span>
            {meta && <Pill tone={meta.tone}>{meta.label}</Pill>}
          </>
        }
        sub={
          <span>
            评分报告在线预览
            {manual && (
              <>
                <span className="sep">·</span>
                <Tooltip title={manual.note ? `复核说明：${manual.note}` : undefined}>
                  <span style={{ color: '#3a414c' }}>
                    已人工复核
                    {manual.reviewer ? ` · ${manual.reviewer}` : ''} · {fmtTime(manual.at)}
                  </span>
                </Tooltip>
              </>
            )}
          </span>
        }
        actions={
          <>
            {canReview && (
              <Button
                type="primary"
                icon={<EditOutlined />}
                onClick={() => navigate(`/batches/${bid}/teams/${code}/review`)}
              >
                人工复核
              </Button>
            )}
            {manual && (
              <Button icon={<UndoOutlined />} onClick={resetReview}>
                恢复 AI 原判
              </Button>
            )}
            {data?.has_pdf && (
              <Button
                icon={<DownloadOutlined />}
                onClick={() => openPdf(bid, code, true, (m) => message.info(m))}
              >
                下载 PDF
              </Button>
            )}
            {data?.has_pdf && (
              <Button
                icon={<ExportOutlined />}
                onClick={() => openPdf(bid, code, false, (m) => message.info(m))}
              >
                新窗口打开
              </Button>
            )}
            <Button
              icon={<FileExcelOutlined />}
              onClick={() => {
                if (getSource() === 'mock') {
                  message.info('演示模式：正式环境会导出本批汇总表');
                  return;
                }
                const a = document.createElement('a');
                a.href = fileUrl(`/batches/${bid}/export.xlsx`);
                a.click();
              }}
            >
              汇总表
            </Button>
          </>
        }
      />

      {team.error && (
        <div className="notice bad">
          <span>
            <b>没有出分：</b>
            {team.error}
          </span>
        </div>
      )}

      <MetaStrip team={team} />

      {markdown ? (
        <div className="report-layout">
          <div className="card doc-card">
            <MarkdownDoc markdown={markdown} />
          </div>

          {toc.length > 0 && (
            <div className="report-toc card">
              <div className="toc-title">本页目录</div>
              {toc.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`toc-item ${item.level === 3 ? 'lv3' : ''}`}
                  onClick={() => {
                    document
                      .getElementById(item.id)
                      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                  }}
                >
                  {item.text}
                </button>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="card">
          <div className="report-missing">
            <EmptyState
              icon={<FileTextOutlined />}
              title="暂无报告"
              desc={
                team.error ??
                (hasScore(team)
                  ? '报告文件未找到（可能还没生成或已被清理）。'
                  : '该队还没有批改结果，出分后会显示评分报告。')
              }
              action={
                <span style={{ display: 'inline-flex', gap: 10 }}>
                  <Link to={`/batches/${bid}`}>
                    <Button>返回看板</Button>
                  </Link>
                  <Link to="/">
                    <Button type="primary" ghost>
                      返回批次列表
                    </Button>
                  </Link>
                </span>
              }
            />
          </div>
        </div>
      )}
    </>
  );
}
