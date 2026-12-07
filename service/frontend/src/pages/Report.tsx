import { useMemo } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Skeleton, Tooltip } from 'antd';
import {
  DownloadOutlined,
  ExportOutlined,
  FileExcelOutlined,
  FileTextOutlined,
} from '@ant-design/icons';
import type { Team } from '../types';
import { api, fileUrl, getSource } from '../api';
import { extractToc, fmtScore, fmtSecs, fmtTokens, fmtUSD } from '../lib/format';
import { fontMeta, hasScore, teamStatusMeta, verifyMeta } from '../lib/status';
import { PageHeader } from '../components/PageHeader';
import { Pill } from '../components/Pill';
import { EmptyState } from '../components/EmptyState';
import { MarkdownDoc } from '../components/MarkdownDoc';

function openPdf(bid: string, code: string, dl: boolean, notify: (m: string) => void) {
  if (getSource() === 'mock') {
    notify('演示模式：真实后端会返回该篇的 PDF 流');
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
        <div className="meta-k">硬校验</div>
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
        <div className="meta-k">字体核验</div>
        <div className="meta-v">
          {team.font_status ? (
            <Tooltip
              title={team.font_status === 'unknown' ? 'PDF 无文字层，无法核验；按规则不扣分' : undefined}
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
        <div className="meta-k">步数</div>
        <div className="meta-v">{team.steps ?? '—'}</div>
      </div>
      <div className="meta-cell">
        <div className="meta-k">token</div>
        <div className="meta-v">{fmtTokens(team.tokens)}</div>
      </div>
      <div className="meta-cell">
        <div className="meta-k">费用</div>
        <div className="meta-v">{fmtUSD(team.usd)}</div>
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
  const { message } = AntApp.useApp();
  const reportQ = useQuery({
    queryKey: ['report', bid, code],
    queryFn: () => api.getTeamReport(bid, code),
  });

  const data = reportQ.data;
  const team = data?.team;
  const markdown = data?.report_markdown ?? '';
  const toc = useMemo(() => extractToc(markdown).filter((i) => i.level === 2), [markdown]);
  const meta = team ? teamStatusMeta(team.status) : null;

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
          <>
            <span>报告在线预览</span>
            <span className="sep" style={{ color: '#d3d7dd' }}>
              ·
            </span>
            <span>Markdown 渲染，表格与引页原样保留</span>
          </>
        }
        actions={
          <>
            {data?.has_pdf && (
              <Button
                type="primary"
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
                  message.info('演示模式：真实后端会导出本批汇总表');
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
            {data?.run_dir && (
              <div
                className="mono small faint"
                style={{
                  marginTop: 28,
                  paddingTop: 14,
                  borderTop: '1px solid #eef0f3',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
                title={data.run_dir}
              >
                归档位置：{data.run_dir}
              </div>
            )}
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
                  ? '报告文件未找到（可能尚未归档或已被清理）。'
                  : '该队还没有出分，出分后这里会显示可复核的 Markdown 报告。')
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
