import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Input, Select } from 'antd';
import {
  CloudUploadOutlined,
  FileExcelOutlined,
  FileZipOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { api, ApiError } from '../api';
import { PageHeader } from '../components/PageHeader';
import { FileDrop } from '../components/FileDrop';

export function NewBatchPage() {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const requestedRubric = searchParams.get('rubric') || '';
  const rubricsQ = useQuery({
    queryKey: ['rubrics', 'active'],
    queryFn: () => api.listRubrics('active'),
  });
  const settingsQ = useQuery({ queryKey: ['settings'], queryFn: () => api.getSettings() });
  const maxUploadGb = settingsQ.data?.max_upload_gb;
  const maxUploadText = maxUploadGb === undefined ? '…' : String(maxUploadGb);
  const activeRubrics = rubricsQ.data ?? [];
  const [rubricId, setRubricId] = useState('');
  const [zip, setZip] = useState<File | null>(null);
  const [roster, setRoster] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [event, setEvent] = useState('逆向工程与创新设计');
  const [track, setTrack] = useState('国际赛道');
  const [submitting, setSubmitting] = useState(false);
  const [pct, setPct] = useState(0);
  const [phase, setPhase] = useState<'upload' | 'identify' | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (activeRubrics.length === 0) return;
    const ids = activeRubrics.map((r) => r.id);
    if (rubricId && ids.includes(rubricId)) return;
    const prefer =
      requestedRubric && ids.includes(requestedRubric)
        ? requestedRubric
        : ids.includes('intl-2026-r1')
          ? 'intl-2026-r1'
          : activeRubrics[0].id;
    setRubricId(prefer);
  }, [activeRubrics, requestedRubric, rubricId]);

  const selectedRubric = activeRubrics.find((r) => r.id === rubricId);

  // 选中细则变化时，把赛事 / 赛道带出来（之后仍可手动改）
  useEffect(() => {
    if (!selectedRubric) return;
    if (selectedRubric.event) setEvent(selectedRubric.event);
    if (selectedRubric.track) setTrack(selectedRubric.track);
  }, [selectedRubric?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const pickZip = (f: File | null) => {
    if (f && !/\.zip$/i.test(f.name)) {
      message.error('安装包需要是 .zip 文件');
      return;
    }
    setZip(f);
    if (f && !name) setName(f.name.replace(/\.zip$/i, ''));
  };

  const pickRoster = (f: File | null) => {
    if (f && !/\.(csv|xlsx)$/i.test(f.name)) {
      message.error('队号名单需要是 .csv 或 .xlsx');
      return;
    }
    setRoster(f);
  };

  const submit = async () => {
    if (submitting) return;
    if (!zip) {
      message.error('请选择安装包');
      return;
    }
    if (!roster) {
      message.error('请提供队号名单，否则无法发现漏队');
      return;
    }
    if (!rubricId) {
      message.error('请选择评分细则');
      return;
    }
    setSubmitting(true);
    setError('');
    setPct(0);
    setPhase('upload');
    try {
      const res = await api.createBatch(
        {
          zip,
          roster,
          name: name.trim(),
          event: event.trim(),
          track: track.trim(),
          rubricId,
        },
        (p) => {
          setPct(p);
          if (p >= 100) setPhase('identify');
        },
      );
      message.success(`识别完成：${res.identify?.teams?.length ?? 0} 队，请人工核对`);
      navigate(`/batches/${res.batch_id}/identify`, { replace: true });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '上传失败，请检查文件后重试');
      setPhase(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        breadcrumb={[
          { label: '批次', to: '/' },
          { label: '新建批次' },
        ]}
        title="上传与识别"
        sub="先选安装包与队号名单。识别阶段只查看压缩包里的文件清单，不会解压整包，也不产生批改费用；确认前可以随时退出。"
      />

      <div className="new-grid">
        <div className="card card-pad">
          <div className="field">
            <div className="form-label">
              <span>
                评分细则 <span className="req">*</span>
              </span>
              <Link to="/rubrics" className="small faint">
                管理细则
              </Link>
            </div>
            <Select
              value={rubricId || undefined}
              onChange={setRubricId}
              loading={rubricsQ.isLoading}
              placeholder={rubricsQ.isError ? '评分细则加载失败' : '选择已启用的评分细则'}
              options={activeRubrics.map((r) => ({
                value: r.id,
                label: `${r.name}${r.source === 'builtin' ? '（内置）' : ''}`,
              }))}
              style={{ width: '100%' }}
              disabled={submitting}
              showSearch
              optionFilterProp="label"
              notFoundContent={
                rubricsQ.isLoading ? '加载中…' : '没有已启用的评分细则，请先上传并启用一份'
              }
            />
            {rubricsQ.isError && (
              <Alert
                type="error"
                showIcon
                style={{ marginTop: 10 }}
                message="读取评分细则失败"
                description={(rubricsQ.error as Error)?.message}
                action={
                  <Button size="small" onClick={() => rubricsQ.refetch()}>
                    重试
                  </Button>
                }
              />
            )}
            {selectedRubric ? (
              <div className="form-hint">
                <span className="mono">{selectedRubric.id}</span> · 总分 {selectedRubric.total}
                {' · '}
                {selectedRubric.checks_summary.length > 0
                  ? `自动核对项：${selectedRubric.checks_summary.join('、')}`
                  : '未设置自动核对项'}
                {' · '}
                {selectedRubric.used_batches > 0
                  ? `已有 ${selectedRubric.used_batches} 个批次使用`
                  : '尚未用于批次'}
              </div>
            ) : (
              <div className="form-hint">
                只显示已启用的评分细则；待确认的评分细则需要先启用。
              </div>
            )}
          </div>

          <div className="field">
            <div className="form-label">
              <span>
                安装包 <span className="req">*</span>
              </span>
              <span className="faint small">.zip · 最大 {maxUploadText} GB</span>
            </div>
            <FileDrop
              accept=".zip"
              file={zip}
              onPick={pickZip}
              icon={<FileZipOutlined />}
              title={
                <span>
                  拖入安装包，或 <span>点击选择</span>
                </span>
              }
              hint={`最大 ${maxUploadText} GB，只查看文件清单，不会整包解压`}
            />
          </div>

          <div className="field">
            <div className="form-label">
              <span>
                队号名单 <span className="req">*</span>
              </span>
              <span className="faint small">.csv / .xlsx</span>
            </div>
            <FileDrop
              accept=".csv,.xlsx"
              file={roster}
              onPick={pickRoster}
              icon={<FileExcelOutlined />}
              title={
                <span>
                  拖入名单，或 <span>点击选择</span>
                </span>
              }
              hint="名单是发现漏队与多余队的唯一依据，不建议跳过"
            />
          </div>

          <div className="field">
            <div className="form-label">批次名</div>
            <Input
              placeholder="默认取安装包文件名"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={60}
            />
          </div>

          <div className="form-grid-2">
            <div className="field" style={{ marginBottom: 0 }}>
              <div className="form-label">赛事</div>
              <Input value={event} onChange={(e) => setEvent(e.target.value)} />
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <div className="form-label">赛道</div>
              <Input value={track} onChange={(e) => setTrack(e.target.value)} />
            </div>
          </div>

          {error && (
            <Alert
              type="error"
              showIcon
              message="没有成功"
              description={error}
              style={{ marginTop: 18, borderRadius: 10 }}
            />
          )}

          {phase && (
            <div className="upload-state">
              <div className="phase">
                <span>
                  {phase === 'upload' ? '正在上传安装包' : '正在识别主报告（只查看文件清单）'}
                </span>
                <span className="num mono" style={{ color: '#5b6472' }}>
                  {pct}%
                </span>
              </div>
              <div className="upload-bar">
                <i
                  style={{
                    width: `${phase === 'identify' ? 100 : pct}%`,
                    background:
                      phase === 'identify'
                        ? 'linear-gradient(90deg,#0e7b55,#28a874)'
                        : undefined,
                  }}
                />
              </div>
              <div className="form-hint">
                {phase === 'identify'
                  ? '正在按规则自动挑选每队的主报告，并与队号名单逐个核对。'
                  : '上传期间请不要关闭页面；上传完成后识别通常只要几秒。'}
              </div>
            </div>
          )}

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 14,
              marginTop: 24,
              paddingTop: 18,
              borderTop: '1px solid #eef0f3',
            }}
          >
            <Button
              type="primary"
              size="large"
              icon={<CloudUploadOutlined />}
              loading={submitting}
              disabled={!zip || !roster || !rubricId}
              onClick={submit}
            >
              {submitting ? '处理中…' : '上传并识别'}
            </Button>
            <span className="small faint">
              识别完成后会停在确认页，你核对过才真正抽取文件、开始批改。
            </span>
          </div>
        </div>

        <div>
          <div className="card side-note">
            <h3>识别阶段会发生什么</h3>
            <ul className="note-list">
              <li>
                <span className="n">1</span>
                <span>
                  只查看压缩包里有哪些文件，<b>不用先整包解压</b>，通常几秒就能完成。
                </span>
              </li>
              <li>
                <span className="n">2</span>
                <span>
                  按规则自动挑选主报告（技术报告 &gt; 说明书 &gt; 其他），并自动排除仿真报告、软著、PPT。
                </span>
              </li>
              <li>
                <span className="n">3</span>
                <span>
                  与队号名单逐个核对，列出<b>名单有、包里没有</b>和<b>包里有、名单没有</b>的队。
                </span>
              </li>
              <li>
                <span className="n">4</span>
                <span>
                  停在确认页等您核对。<b>这一步不会正式建档、不占用磁盘空间，也不产生 AI 批改费用。</b>
                </span>
              </li>
            </ul>
          </div>

          <div className="card side-note" style={{ marginTop: 14 }}>
            <h3>
              <SafetyCertificateOutlined style={{ color: '#2b54d9', marginRight: 7 }} />
              发给主办方的上传约定
            </h3>
            <div className="quote-box">
              每队一个文件夹，文件夹名以<b>队号 + 学校</b>开头；技术报告放在文件夹内任意层级，
              文件名尽量包含“技术报告”。附件、软著、仿真报告可以一并放，系统会过滤。
              整包请控制在 {maxUploadText} GB 以内。
            </div>
            <div className="form-hint" style={{ marginTop: 10 }}>
              <Link to="/">先去看看已有批次</Link>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
