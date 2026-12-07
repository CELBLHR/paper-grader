import { useRef, useState } from 'react';
import type { ChangeEvent, DragEvent, ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Alert, App as AntApp, Button, Input } from 'antd';
import {
  CloudUploadOutlined,
  DeleteOutlined,
  FileExcelOutlined,
  FileZipOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { api, ApiError } from '../api';
import { fmtMB } from '../lib/format';
import { PageHeader } from '../components/PageHeader';

function FileDrop({
  accept,
  file,
  onPick,
  title,
  hint,
  icon,
}: {
  accept: string;
  file: File | null;
  onPick: (f: File | null) => void;
  title: ReactNode;
  hint: string;
  icon: ReactNode;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDrag(false);
    const f = e.dataTransfer.files?.[0];
    if (f) onPick(f);
  };

  const handleChange = (e: ChangeEvent<HTMLInputElement>) => {
    onPick(e.target.files?.[0] ?? null);
    e.target.value = '';
  };

  return (
    <div
      className={`dropzone ${file ? 'has-file' : ''} ${drag ? 'drag' : ''}`}
      onClick={() => !file && ref.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={handleDrop}
    >
      <input
        ref={ref}
        type="file"
        accept={accept}
        style={{ display: 'none' }}
        onChange={handleChange}
      />
      {file ? (
        <div className="file-row">
          <span className="file-ico">{icon}</span>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div className="file-name" title={file.name}>
              {file.name}
            </div>
            <div className="file-meta">
              {fmtMB(file.size / 1024 / 1024)}
              {file.size > 1024 * 1024 * 1024 ? ' · 大文件上传会比较久' : ''}
            </div>
          </div>
          <Button
            size="small"
            type="text"
            onClick={(e) => {
              e.stopPropagation();
              ref.current?.click();
            }}
          >
            重新选择
          </Button>
          <Button
            size="small"
            type="text"
            danger
            icon={<DeleteOutlined />}
            onClick={(e) => {
              e.stopPropagation();
              onPick(null);
            }}
          />
        </div>
      ) : (
        <>
          <div className="dz-icon">{icon}</div>
          <div className="dz-title">{title}</div>
          <div className="dz-desc">{hint}</div>
        </>
      )}
    </div>
  );
}

export function NewBatchPage() {
  const { message } = AntApp.useApp();
  const navigate = useNavigate();
  const [zip, setZip] = useState<File | null>(null);
  const [roster, setRoster] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [event, setEvent] = useState('逆向工程与创新设计');
  const [track, setTrack] = useState('国际赛道');
  const [submitting, setSubmitting] = useState(false);
  const [pct, setPct] = useState(0);
  const [phase, setPhase] = useState<'upload' | 'identify' | null>(null);
  const [error, setError] = useState('');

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
    setSubmitting(true);
    setError('');
    setPct(0);
    setPhase('upload');
    try {
      const res = await api.createBatch(
        { zip, roster, name: name.trim(), event: event.trim(), track: track.trim() },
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
        back={{ to: '/', label: '返回批次列表' }}
        eyebrow="新建批次"
        title="上传与识别"
        sub="先选安装包与队号名单。识别只读压缩包目录，不落盘、不花钱；确认前随时可以退。"
      />

      <div className="new-grid">
        <div className="card card-pad">
          <div className="field">
            <div className="form-label">
              <span>
                安装包 <span className="req">*</span>
              </span>
              <span className="faint small">.zip · 最大 8 GB</span>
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
              hint="6 GB 的整包也可以，只读目录、不会全量解压"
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
                  {phase === 'upload' ? '正在上传安装包' : '正在识别主报告（只读目录，不落盘）'}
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
                  ? '正在按权重表挑选每队主报告，并与名单对账。'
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
              disabled={!zip || !roster}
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
                  只读压缩包的中央目录，秒级拿到全量清单；<b>不解压 6 GB 整包</b>。
                </span>
              </li>
              <li>
                <span className="n">2</span>
                <span>
                  按权重表挑主报告（技术报告 &gt; 说明书 &gt; 其他），并故意排除仿真报告、软著、PPT。
                </span>
              </li>
              <li>
                <span className="n">3</span>
                <span>
                  与队号名单逐行对账，列出<b>名单有、包里没有</b>和<b>包里有、名单没有</b>的队。
                </span>
              </li>
              <li>
                <span className="n">4</span>
                <span>
                  停在确认页等你核对。<b>此时不建队、不占磁盘、不产生模型费用。</b>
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
              整包请控制在 8 GB 以内。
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
