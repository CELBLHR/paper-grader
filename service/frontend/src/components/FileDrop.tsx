import { useRef, useState } from 'react';
import type { ChangeEvent, DragEvent, ReactNode } from 'react';
import { Button } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import { fmtMB } from '../lib/format';

/** 通用文件拖放区：新建批次与导入评分细则共用 */
export function FileDrop({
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
