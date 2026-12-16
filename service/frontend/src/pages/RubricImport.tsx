import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Input } from 'antd';
import {
  CloudUploadOutlined,
  FilePdfOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { api, ApiError } from '../api';
import { PageHeader } from '../components/PageHeader';
import { FileDrop } from '../components/FileDrop';

export function RubricImportPage() {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const settingsQ = useQuery({ queryKey: ['settings'], queryFn: () => api.getSettings() });
  const maxPdfMb = settingsQ.data?.max_rubric_pdf_mb;
  const maxPdfPages = settingsQ.data?.max_rubric_pdf_pages;
  const maxPdfMbText = maxPdfMb === undefined ? '…' : String(maxPdfMb);
  const maxPdfPagesText = maxPdfPages === undefined ? '…' : String(maxPdfPages);
  const [pdf, setPdf] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [event, setEvent] = useState('');
  const [track, setTrack] = useState('');
  const [edition, setEdition] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [pct, setPct] = useState(0);
  const [phase, setPhase] = useState<'upload' | 'parse' | null>(null);
  const [error, setError] = useState('');

  const pickPdf = (f: File | null) => {
    if (f && !/\.pdf$/i.test(f.name)) {
      message.error('评分细则需要是 .pdf 文件');
      return;
    }
    if (f && maxPdfMb !== undefined && f.size > maxPdfMb * 1024 * 1024) {
      message.error(`PDF 不能超过 ${maxPdfMb} MB，请压缩后再上传`);
      return;
    }
    setPdf(f);
  };

  const submit = async () => {
    if (submitting) return;
    if (!pdf) {
      message.error('请选择评分细则 PDF');
      return;
    }
    setSubmitting(true);
    setError('');
    setPct(0);
    setPhase('upload');
    try {
      const res = await api.importRubric(
        pdf,
        {
          name: name.trim(),
          event: event.trim(),
          track: track.trim(),
          edition: edition.trim(),
        },
        (p) => {
          setPct(p);
          if (p >= 100) setPhase('parse');
        },
      );
      message.success('已整理完成，请核对后启用');
      navigate(`/rubrics/${res.meta.id}`, { replace: true });
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.detail ? `${e.message}：${e.detail}` : e.message);
      } else {
        setError('上传失败，请稍后重试');
      }
      setPhase(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        breadcrumb={[
          { label: '评分细则', to: '/rubrics' },
          { label: '上传评分细则 PDF' },
        ]}
        title="上传评分细则 PDF"
        sub="上传赛区的技术报告评分细则。识别整理通常需要 10–30 秒（扫描件可能更久）；完成后停在确认页，核对无误后才能启用。"
      />

      <div className="new-grid">
        <div className="card card-pad">
          <div className="field">
            <div className="form-label">
              <span>
                评分细则 PDF <span className="req">*</span>
              </span>
              <span className="faint small">
                .pdf · ≤ {maxPdfMbText} MB · ≤ {maxPdfPagesText} 页
              </span>
            </div>
            <FileDrop
              accept=".pdf"
              file={pdf}
              onPick={pickPdf}
              icon={<FilePdfOutlined />}
              title={
                <span>
                  拖入评分细则 PDF，或 <span>点击选择</span>
                </span>
              }
              hint="一个文件只放一套技术报告评分细则；最好上传可以直接复制文字的 PDF，扫描件也能识别"
            />
          </div>

          <div className="field">
            <div className="form-label">
              <span>细则名称</span>
              <span className="faint small">选填 · 不填则由系统生成</span>
            </div>
            <Input
              placeholder="如：福建赛区 · 2026 技术报告"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={80}
              disabled={submitting}
            />
          </div>

          <div className="field">
            <div className="form-label">
              <span>赛事</span>
              <span className="faint small">选填</span>
            </div>
            <Input
              placeholder="如：逆向工程与创新设计竞赛"
              value={event}
              onChange={(e) => setEvent(e.target.value)}
              maxLength={80}
              disabled={submitting}
            />
          </div>

          <div className="form-grid-2">
            <div className="field" style={{ marginBottom: 0 }}>
              <div className="form-label">
                <span>赛道 / 赛区</span>
                <span className="faint small">选填</span>
              </div>
              <Input
                placeholder="如：福建赛区"
                value={track}
                onChange={(e) => setTrack(e.target.value)}
                maxLength={60}
                disabled={submitting}
              />
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <div className="form-label">
                <span>届次</span>
                <span className="faint small">选填</span>
              </div>
              <Input
                placeholder="如：2026"
                value={edition}
                onChange={(e) => setEdition(e.target.value)}
                maxLength={20}
                disabled={submitting}
              />
            </div>
          </div>

          {error && (
            <Alert
              type="error"
              showIcon
              message="上传没有成功"
              description={error}
              style={{ marginTop: 18, borderRadius: 10 }}
            />
          )}

          {phase && (
            <div className="upload-state">
              <div className="phase">
                <span>
                  {phase === 'upload'
                    ? '正在上传评分细则 PDF'
                    : '正在识别评分细则（约 10–30 秒，扫描件可能略长）'}
                </span>
                <span className="num mono" style={{ color: '#5b6472' }}>
                  {phase === 'parse' ? '正在识别…' : `${pct}%`}
                </span>
              </div>
              <div className="upload-bar">
                <i
                  style={{
                    width: `${phase === 'parse' ? 100 : pct}%`,
                    background:
                      phase === 'parse'
                        ? 'linear-gradient(90deg,#0e7b55,#28a874)'
                        : undefined,
                  }}
                />
              </div>
              <div className="form-hint">
                {phase === 'parse'
                  ? '正在识别指标、分值和可自动核对的项目，并检查分值合计、总分和各档分数范围。请稍候，不要重复提交。'
                  : '上传完成后会自动识别；请保持页面打开，完成后会跳到确认页。'}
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
              disabled={!pdf}
              onClick={() => void submit()}
            >
              {submitting ? '正在识别…' : '上传并识别'}
            </Button>
            <span className="small faint">
              识别后只会生成一份待确认的评分细则；不会立即启用，也不会被批次选用。
            </span>
          </div>
        </div>

        <div>
          <div className="card side-note">
            <h3>上传后会发生什么</h3>
            <ul className="note-list">
              <li>
                <span className="n">1</span>
                <span>读取 PDF 里的文字和表格；扫描件没有文字层时，会自动按图片识别。</span>
              </li>
              <li>
                <span className="n">2</span>
                <span>
                  只挑出系统能自动核对的要求（目前支持：正文字数、正文字体字号）。
                </span>
              </li>
              <li>
                <span className="n">3</span>
                <span>
                  自动检查：各分项合计是否等于一级指标满分、总分是否一致、各档分数范围是否连续覆盖
                  0 到满分。
                </span>
              </li>
              <li>
                <span className="n">4</span>
                <span>
                  停在确认页供您核对、修改；
                  <b>确认启用后才能用于新建批次</b>。
                </span>
              </li>
            </ul>
            <div className="quote-box">
              系统暂时不能自动核对的要求，不会强行当成自动核对项，而是保留在评分标准里，
              并在确认页单独列出。
            </div>
          </div>

          <div className="card side-note" style={{ marginTop: 14 }}>
            <h3>
              <SafetyCertificateOutlined style={{ color: '#2b54d9', marginRight: 7 }} />
              给赛区的 PDF 模板约定
            </h3>
            <div className="quote-box">
              <div>· 两级指标：一级指标下含若干二级指标，组数/项数不限</div>
              <div>· 统一档位：同一份细则共用一套档位名（如 优/良/中/差）</div>
              <div>· 各档分数范围连续完整，合起来正好覆盖 0 到满分</div>
              <div>· 分数为整数；各分项合计等于一级指标满分；各一级指标合计等于总分</div>
              <div>
                · 一个文件只放一套评分细则，不超过 {maxPdfPagesText} 页、{maxPdfMbText} MB
              </div>
              <div>· 最好上传可直接复制文字的 PDF（如从 Word / WPS 直接导出）</div>
            </div>
            <div className="form-hint" style={{ marginTop: 10 }}>
              <Link to="/rubrics">先去看看已有评分细则</Link>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
