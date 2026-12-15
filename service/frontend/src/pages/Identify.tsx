import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  App as AntApp,
  Button,
  Checkbox,
  Modal,
  Radio,
  Skeleton,
  Table,
  Tooltip,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  CheckCircleFilled,
  FilePdfOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  FileUnknownOutlined,
  InfoCircleOutlined,
  WarningFilled,
} from '@ant-design/icons';
import type { IdentifyTeam } from '../types';
import { api, ApiError } from '../api';
import { fmtBytes, fmtMB, fmtTime, truncate } from '../lib/format';
import { CONFIDENCE_LABEL } from '../lib/status';
import { PageHeader } from '../components/PageHeader';
import { Pill } from '../components/Pill';

function sizeText(n?: number | null) {
  return n ? fmtBytes(n) : '';
}

function ExtIcon({ ext }: { ext?: string | null }) {
  if (ext === '.pdf') return <FilePdfOutlined style={{ color: '#c0392b' }} />;
  if (ext === '.docx' || ext === '.doc')
    return <FileTextOutlined style={{ color: '#2b54d9' }} />;
  return <FileUnknownOutlined style={{ color: '#8a919c' }} />;
}

export function IdentifyPage() {
  const { bid = '' } = useParams();
  const navigate = useNavigate();
  const { message } = AntApp.useApp();

  const batchQ = useQuery({ queryKey: ['batch', bid], queryFn: () => api.getBatch(bid) });
  const identifyQ = useQuery({
    queryKey: ['identify', bid],
    queryFn: () => api.getIdentify(bid),
    enabled: Boolean(bid),
  });
  const rubricsQ = useQuery({ queryKey: ['rubrics'], queryFn: () => api.listRubrics('all') });

  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [expanded, setExpanded] = useState<string[]>([]);
  const [onlyCheck, setOnlyCheck] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [riskOpen, setRiskOpen] = useState(false);
  const [riskChecked, setRiskChecked] = useState(false);

  const data = identifyQ.data;
  const batch = batchQ.data;
  const rubricName = batch
    ? rubricsQ.data?.find((r) => r.id === batch.rubric_id)?.name
    : undefined;
  const payload = data?.identify;
  const teams = payload?.teams ?? [];
  const rec = payload?.reconcile;
  const already = batch ? ['confirmed', 'running', 'finished'].includes(batch.status) : false;

  const selectedOf = (t: IdentifyTeam) => overrides[t.code] ?? t.chosen ?? '';

  const rows = useMemo(() => {
    if (!onlyCheck) return teams;
    return teams.filter((t) => t.confidence !== 'high' || overrides[t.code]);
  }, [teams, onlyCheck, overrides]);

  const chosenTeams = teams.filter((t) => selectedOf(t));
  const totalBytes = chosenTeams.reduce((s, t) => s + (t.size ?? 0), 0);
  const overrideCount = Object.keys(overrides).length;

  const doConfirm = async () => {
    setConfirming(true);
    try {
      const r = await api.confirmBatch(bid, overrides);
      message.success(
        `已确认 ${r.gated} 队进入待批改${r.missing?.length ? `；${r.missing.length} 队缺报告` : ''}`,
      );
      navigate(`/batches/${bid}`);
    } catch (e) {
      message.error(e instanceof ApiError ? e.message : '确认失败，请稍后重试');
    } finally {
      setConfirming(false);
      setRiskOpen(false);
    }
  };

  const handleConfirm = () => {
    if (rec && (!rec.ok || !rec.provided)) {
      setRiskOpen(true);
      return;
    }
    void doConfirm();
  };

  const toggleRow = (code: string) => {
    setExpanded((keys) => (keys.includes(code) ? keys.filter((k) => k !== code) : [...keys, code]));
  };

  const columns: ColumnsType<IdentifyTeam> = [
    {
      title: '队号',
      dataIndex: 'code',
      width: 92,
      render: (code: string) => (
        <div>
          <span className="code-link">{code}</span>
          {rec?.extra.includes(code) && (
            <div className="cell-sub" style={{ color: '#a65a06', fontWeight: 500 }}>
              名单外
            </div>
          )}
        </div>
      ),
    },
    {
      title: '队伍目录',
      dataIndex: 'dir',
      width: 170,
      render: (dir: string) => (
        <Tooltip title={dir}>
          <div className="small muted" style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {dir}
          </div>
        </Tooltip>
      ),
    },
    {
      title: '选定报告',
      width: 300,
      render: (_, t) => {
        const path = selectedOf(t);
        const cand = t.candidates.find((c) => c.path === path);
        const changed = overrides[t.code] && overrides[t.code] !== t.chosen;
        if (!path) {
          return (
            <span className="pill warn" style={{ display: 'inline-flex' }}>
              <i className="dot" />
              未找到报告
            </span>
          );
        }
        return (
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
              <ExtIcon ext={cand?.name.slice(cand.name.lastIndexOf('.')) ?? t.ext} />
              <span
                style={{
                  fontSize: 12.5,
                  fontWeight: 500,
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
                title={path}
              >
                {cand?.name ?? t.chosen_name ?? path.split('/').pop()}
              </span>
              {changed && <Pill tone="ok">已改选</Pill>}
            </div>
            <div className="cell-sub">
              {sizeText(t.size)}
              {t.ext === '.docx' ? ' · 需转成 PDF' : ''}
            </div>
          </div>
        );
      },
    },
    {
      title: '识别把握',
      dataIndex: 'confidence',
      width: 104,
      render: (c: IdentifyTeam['confidence']) => (
        <Pill tone={c === 'high' ? 'ok' : c === 'medium' ? 'wait' : 'bad'}>
          {CONFIDENCE_LABEL[c]}
        </Pill>
      ),
    },
    {
      title: '备选报告',
      dataIndex: 'n_candidates',
      width: 86,
      render: (n: number) => <span className="num small">{n || '—'}</span>,
    },
    {
      title: '判断依据',
      dataIndex: 'reason',
      render: (reason: string) => (
        <Tooltip title={reason}>
          <span className="small muted">{truncate(reason, 44)}</span>
        </Tooltip>
      ),
    },
    {
      title: '',
      key: 'op',
      width: 96,
      align: 'right',
      render: (_, t) =>
        t.candidates.length > 1 ? (
          <Button type="link" size="small" onClick={() => toggleRow(t.code)}>
            {expanded.includes(t.code) ? '收起' : '改选'}
          </Button>
        ) : (
          <span className="faint small nowrap">仅一份</span>
        ),
    },
  ];

  if (identifyQ.isLoading || batchQ.isLoading) {
    return (
      <>
        <PageHeader eyebrow="识别确认" title={<Skeleton.Input active style={{ width: 280 }} />} />
        <div className="card card-pad">
          <Skeleton active paragraph={{ rows: 2 }} />
        </div>
        <div className="card card-pad" style={{ marginTop: 14 }}>
          <Skeleton active paragraph={{ rows: 8 }} />
        </div>
      </>
    );
  }

  if (identifyQ.isError) {
    return (
      <>
        <PageHeader
          back={{ to: '/', label: '返回批次列表' }}
          eyebrow="识别确认"
          title={batch?.name ?? '识别结果'}
        />
        <Alert
          type="error"
          showIcon
          message="读取识别结果失败"
          description={(identifyQ.error as Error)?.message}
        />
      </>
    );
  }

  if (!data || !payload) return null;

  return (
    <>
      <PageHeader
        back={{ to: '/', label: '返回批次列表' }}
        eyebrow={
          <>
            识别确认 <span className="sep">/</span> <span className="mono">{bid}</span>
          </>
        }
        title={batch?.name ?? '识别结果'}
        sub={
          <>
            <span>创建于 {fmtTime(batch?.created_at)}</span>
            <span className="sep" style={{ color: '#d3d7dd' }}>
              ·
            </span>
            <span>评分标准：{rubricName ?? '—'}</span>
            <span className="sep" style={{ color: '#d3d7dd' }}>
              ·
            </span>
            <span>确认后才会保存选中的报告</span>
          </>
        }
        actions={
          <Link to={`/batches/${bid}`}>
            <Button>先看队列</Button>
          </Link>
        }
      />

      <div className="card triage-card">
        <div className="triage-icon">
          <FileSearchOutlined />
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="triage-label">材料检查</div>
          <div className="triage-text">{data.triage}</div>
        </div>
        <div className="triage-meta">
          <div className="item">
            <div className="k">可批改报告</div>
            <div className="v">{payload.stats.teams_identified} 份</div>
          </div>
          <div className="item">
            <div className="k">需转成 PDF</div>
            <div className="v">{payload.stats.need_convert} 份</div>
          </div>
          <div className="item">
            <div className="k">压缩包</div>
            <div className="v">{fmtMB(data.scan.size_mb)}</div>
          </div>
        </div>
      </div>

      {rec && !rec.ok && (
        <div className={`reconcile ${rec.provided ? 'warn' : 'bad'}`}>
          <WarningFilled className="ri" />
          <div style={{ flex: 1 }}>
            <b>
              {rec.provided
                ? `名单核对发现 ${rec.missing.length + rec.extra.length} 处不一致，确认前请先检查`
                : '未提供队号名单，无法发现漏队与多余队'}
            </b>
            <ul>
              {rec.missing.length > 0 && (
                <li>
                  名单内有、包里没找到：{' '}
                  <span className="chip-list" style={{ display: 'inline-flex' }}>
                    {rec.missing.map((c) => (
                      <span className="code-chip" key={c}>
                        {c}
                      </span>
                    ))}
                  </span>{' '}
                  —— 这些队确认后会被标记为「缺报告」，进入人工队列。
                </li>
              )}
              {rec.extra.length > 0 && (
                <li>
                  包里有、名单内没有：{' '}
                  <span className="chip-list" style={{ display: 'inline-flex' }}>
                    {rec.extra.map((c) => (
                      <span className="code-chip" key={c}>
                        {c}
                      </span>
                    ))}
                  </span>{' '}
                  —— 请确认是否误收；确认后仍会按识别结果批改。
                </li>
              )}
            </ul>
          </div>
        </div>
      )}

      {rec && rec.ok && rec.provided && (
        <div className="reconcile ok">
          <CheckCircleFilled className="ri" />
          <div>
            <b>名单核对通过：{rec.identified_count} 队全部对上</b>
            <div style={{ fontSize: 12, marginTop: 2, opacity: 0.85 }}>
              名单 {rec.roster_count} 人，识别 {rec.identified_count} 队，无缺失、无多余。
            </div>
          </div>
        </div>
      )}

      <div className="metric-row">
        <div className="metric-inline">
          <div className="k">识别队伍</div>
          <div className="v">{payload.stats.teams_identified}</div>
        </div>
        <div className="metric-inline">
          <div className="k">有把握</div>
          <div className="v" style={{ color: '#0b6b4a' }}>
            {payload.stats.high}
          </div>
        </div>
        <div className="metric-inline">
          <div className="k">需留意 / 请核对</div>
          <div className="v" style={{ color: payload.stats.low ? '#b42318' : '#14171c' }}>
            {payload.stats.medium} / {payload.stats.low}
          </div>
        </div>
        <div className="metric-inline">
          <div className="k">未找到报告</div>
          <div className="v">{payload.no_candidate.length}</div>
        </div>
        <div className="metric-inline">
          <div className="k">名单人数</div>
          <div className="v">{rec?.roster_count ?? '—'}</div>
        </div>
        <div className="metric-inline" style={{ marginLeft: 'auto' }}>
          <div className="k">抽取文件大小</div>
          <div className="v">{fmtMB(totalBytes / 1024 / 1024)}</div>
        </div>
      </div>

      <div className="card table-card" style={{ marginTop: 18 }}>
        <div className="card-head">
          <div className="card-title">
            识别结果 <span className="count">{rows.length}</span>
            <span className="card-hint" style={{ marginLeft: 8 }}>
              有多份备选报告的队可以展开改选
            </span>
          </div>
          <div className="toolbar">
            <Checkbox checked={onlyCheck} onChange={(e) => setOnlyCheck(e.target.checked)}>
              <span className="small">只看需核对</span>
            </Checkbox>
            {overrideCount > 0 && (
              <Button size="small" type="link" onClick={() => setOverrides({})}>
                重置 {overrideCount} 处改选
              </Button>
            )}
          </div>
        </div>

        <Table<IdentifyTeam>
          className="identify-table"
          rowKey="code"
          columns={columns}
          dataSource={rows}
          pagination={false}
          scroll={{ x: 1000 }}
          rowClassName={(t) =>
            t.confidence === 'low' || overrides[t.code] ? 'row-low' : ''
          }
          expandable={{
            expandedRowKeys: expanded,
            onExpandedRowsChange: (keys) => setExpanded(keys as string[]),
            expandIcon: () => null,
            expandedRowRender: (t) => {
              const selected = selectedOf(t);
              return (
                <div className="cand-panel">
                  <div className="cand-title">
                    选择这一队的主报告（共 {t.candidates.length} 份备选，按推荐程度排序）
                  </div>
                  <Radio.Group
                    value={selected}
                    onChange={(e) => setOverrides((o) => ({ ...o, [t.code]: e.target.value }))}
                    style={{ width: '100%' }}
                  >
                    {t.candidates.map((c) => (
                      <label
                        key={c.path}
                        className={`cand-item ${selected === c.path ? 'selected' : ''}`}
                        style={{ cursor: 'pointer' }}
                      >
                        <Radio value={c.path} />
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div className="cand-path">{c.path}</div>
                          <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
                            {c.path === t.chosen && <Pill tone="neutral">系统原选</Pill>}
                            {overrides[t.code] === c.path && <Pill tone="ok">当前选择</Pill>}
                          </div>
                        </div>
                        <span className="cand-score">推荐度 {c.score}</span>
                      </label>
                    ))}
                  </Radio.Group>
                  <div className="form-hint">
                    改选只会更换批改所用的报告，不会改变评分标准；确认后不能再次修改。
                  </div>
                </div>
              );
            },
          }}
        />
      </div>

      {payload.no_candidate.length > 0 && (
        <div className="no-cand">
          <InfoCircleOutlined style={{ marginTop: 2 }} />
          <div>
            <b>{payload.no_candidate.length} 队没有找到可批改的报告</b>
            <div className="chip-list">
              {payload.no_candidate.map((c) => (
                <span className="code-chip" key={c}>
                  {c}
                </span>
              ))}
            </div>
            <div style={{ marginTop: 4 }}>
              确认后会被标记为「缺报告」，进入人工队列，由参赛队补交材料。
            </div>
          </div>
        </div>
      )}

      {already ? (
        <div className="confirm-bar">
          <div className="summary">
            <b>该批次已确认</b>
            <div className="faint small">识别结果不能再修改，队伍已进入批改队列。</div>
          </div>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: 10 }}>
            <Link to={`/batches/${bid}`}>
              <Button type="primary" size="large">
                去看板
              </Button>
            </Link>
          </div>
        </div>
      ) : (
        <div className="confirm-bar">
          <div className="summary">
            将确认 <b>{chosenTeams.length}</b> 队 · 保存 <b>{chosenTeams.length}</b> 份报告 · 约{' '}
            <b>{fmtMB(totalBytes / 1024 / 1024)}</b>
            {overrideCount > 0 && (
              <span style={{ color: '#0b6b4a' }}> · 已改选 {overrideCount} 队</span>
            )}
            <div className="faint small">
              确认后只会保存选中的报告，不会把整包解压；名单里缺失的队伍会被标记为缺报告。
            </div>
          </div>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: 10 }}>
            <Button size="large" onClick={() => navigate('/')}>
              稍后再说
            </Button>
            <Button
              type="primary"
              size="large"
              loading={confirming}
              disabled={chosenTeams.length === 0}
              onClick={handleConfirm}
            >
              确认按此批改
            </Button>
          </div>
        </div>
      )}

      <Modal
        open={riskOpen}
        onCancel={() => setRiskOpen(false)}
        title="名单核对不一致，确认前请检查"
        okText="仍要确认"
        cancelText="返回核对"
        okButtonProps={{ danger: true, disabled: !riskChecked, loading: confirming }}
        onOk={() => void doConfirm()}
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 14 }}
          message="识别结果与名单存在差异"
          description={
            <div style={{ fontSize: 12.5 }}>
              {rec?.missing?.length ? (
                <div>缺报告：{rec.missing.join('、')}（确认后进入人工队列）</div>
              ) : null}
              {rec?.extra?.length ? <div>名单外：{rec.extra.join('、')}（将照常批改）</div> : null}
            </div>
          }
        />
        <div className="small muted" style={{ marginBottom: 12 }}>
          确认后只会保存当前选中的 {chosenTeams.length} 份报告，并立即进入待批改。
        </div>
        <Checkbox checked={riskChecked} onChange={(e) => setRiskChecked(e.target.checked)}>
          我已人工核对名单差异，仍按当前识别结果确认
        </Checkbox>
      </Modal>
    </>
  );
}
