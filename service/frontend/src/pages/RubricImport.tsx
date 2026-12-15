import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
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
    if (f && f.size > 20 * 1024 * 1024) {
      message.error('PDF 不能超过 20 MB，请压缩后再上传');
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
      message.success('已生成待确认草案，请核对后确认入库');
      navigate(`/rubrics/${res.meta.id}`, { replace: true });
    } catch (e) {
      if (e instanceof ApiError) {
        setError(e.detail ? `${e.message}：${e.detail}` : e.message);
      } else {
        setError('导入失败，请稍后重试');
      }
      setPhase(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <>
      <PageHeader
        back={{ to: '/rubrics', label: '返回评分细则' }}
        eyebrow="评分细则"
        title="导入评分细则 PDF"
        sub="上传赛区的技术报告评分细则。解析通常 10–30 秒（扫描件可能更久）；完成后停在待确认页，核对通过才入库。"
      />

      <div className="new-grid">
        <div className="card card-pad">
          <div className="field">
            <div className="form-label">
              <span>
                评分细则 PDF <span className="req">*</span>
              </span>
              <span className="faint small">.pdf · ≤ 20 MB · ≤ 20 页</span>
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
              hint="单文件只放一套技术报告评分细则；优先文字层 PDF，扫描件会自动走视觉通道"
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
              message="导入没有成功"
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
                    : '正在解析细则 PDF（约 10–30 秒，扫描件可能略长）'}
                </span>
                <span className="num mono" style={{ color: '#5b6472' }}>
                  {phase === 'parse' ? '解析中…' : `${pct}%`}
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
                  ? '正在调用模型抽取结构与检查项，并跑满分加和 / 档位区间 / 白名单硬校验。请不要重复提交。'
                  : '上传完成后进入解析；解析期间请保持页面打开，完成后会自动跳到确认页。'}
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
              {submitting ? '解析中…' : '上传并解析'}
            </Button>
            <span className="small faint">
              解析只生成待确认草案；不入库、不锁定，也不会被批次选用。
            </span>
          </div>
        </div>

        <div>
          <div className="card side-note">
            <h3>导入后会发生什么</h3>
            <ul className="note-list">
              <li>
                <span className="n">1</span>
                <span>提取文字与表格；没有文字层的扫描件自动切页面视觉兜底。</span>
              </li>
              <li>
                <span className="n">2</span>
                <span>
                  注入<b>已实现的硬校验白名单</b>，只抽取能程序核验的条款（正文
                  字数、正文字体字号）。
                </span>
              </li>
              <li>
                <span className="n">3</span>
                <span>
                  运行硬校验：一级满分 = 下级加和、总分一致、档位区间连续覆盖
                  [0, 满分]。
                </span>
              </li>
              <li>
                <span className="n">4</span>
                <span>
                  停在待确认页由老师核对、轻纠偏后确认入库；
                  <b>入库前不会被任何批次选用</b>。
                </span>
              </li>
            </ul>
            <div className="quote-box">
              未命中的客观条款不会被编造成检查项，而是原样写进判据，并在确认页的
              <b>「未覆盖条款」</b>中如实向老师披露。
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
              <div>· 闭区间连续：各档完整覆盖 [0, 满分]，无空洞、无重叠</div>
              <div>· 整数分；一级满分 = 下级加和；总分 = 一级合计</div>
              <div>· 单文件单细则，≤ 20 页、≤ 20 MB</div>
              <div>· 优先文字层 PDF（Word / WPS 直接导出）</div>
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
