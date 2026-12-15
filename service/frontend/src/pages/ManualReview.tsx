import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { App as AntApp } from 'antd';
import type {
  BandRange,
  TeamReport,
  TeamReportRubric,
  TeamReportUpdate,
} from '../types';
import { ApiError, api } from '../api';

const SECTION_KEYS = ['3', '4', '5', '6', '7'] as const;
type SectionKey = (typeof SECTION_KEYS)[number];
const SECTION_NUM: Record<SectionKey, string> = {
  '3': '三',
  '4': '四',
  '5': '五',
  '6': '六',
  '7': '七',
};
const SECTION_TITLES: Record<SectionKey, string> = {
  '3': '主要优点（≤5 条）',
  '4': '关键扣分点（≤5 条）',
  '5': '改进建议（≤5 条）',
  '6': '总体评价（简洁）',
  '7': '最终结论（含总分）',
};
const TOC_ITEMS = [
  { id: 'mr-detail', label: '一、指标明细' },
  { id: 'mr-summary', label: '二、分数汇总' },
  { id: 'mr-sections', label: '三～七、报告文字' },
  { id: 'mr-review-info', label: '复核信息' },
] as const;

interface FormItem {
  code: string;
  name: string;
  full: number;
  bands: Record<string, BandRange>;
  score: string;
  band: string;
  evidence: string;
  deduction: string;
  advice: string;
}

interface ReviewForm {
  items: FormItem[];
  sections: Record<SectionKey, string>;
  reviewer: string;
  note: string;
}

interface GroupView {
  key: string;
  code: string;
  name: string;
  full: number;
  items: FormItem[];
}

function charLen(s: string): number {
  return [...s].length;
}

function errorDetail(e: unknown): string {
  if (e instanceof ApiError) {
    const d = e.detail;
    if (typeof d === 'string' && d.trim()) return d;
    return e.message || '保存失败，请稍后重试';
  }
  if (e instanceof Error) return e.message;
  return '保存失败，请稍后重试';
}

function buildForm(data: TeamReport): ReviewForm {
  const report = data.report!;
  const items: FormItem[] = report.items.map((it) => ({
    code: it.code,
    name: it.name,
    full: it.full,
    bands: it.bands ?? {},
    score: String(it.score),
    band: it.band,
    evidence: it.evidence ?? '',
    deduction: it.deduction ?? '',
    advice: it.advice ?? '',
  }));
  const sections = Object.fromEntries(
    SECTION_KEYS.map((k) => [k, report.sections?.[k]?.text ?? '']),
  ) as Record<SectionKey, string>;
  return {
    items,
    sections,
    reviewer: data.manual?.reviewer ?? '',
    note: data.manual?.note ?? '',
  };
}

function buildGroups(rubric: TeamReportRubric, items: FormItem[]): GroupView[] {
  const byCode = new Map(items.map((it) => [it.code, it]));
  const seen = new Set<string>();
  const groups: GroupView[] = rubric.groups.map((g) => {
    const list = g.members
      .map((code) => byCode.get(code))
      .filter((it): it is FormItem => Boolean(it));
    list.forEach((it) => seen.add(it.code));
    return { key: g.code, code: g.code, name: g.name, full: g.full, items: list };
  });
  const rest = items.filter((it) => !seen.has(it.code));
  if (rest.length) {
    groups.push({
      key: '__other',
      code: '',
      name: '其他指标',
      full: rest.reduce((s, it) => s + it.full, 0),
      items: rest,
    });
  }
  return groups;
}

function changedCount(base: ReviewForm, current: ReviewForm): number {
  let n = 0;
  for (const it of current.items) {
    const b = base.items.find((x) => x.code === it.code);
    if (!b) continue;
    if (
      it.score !== b.score ||
      it.band !== b.band ||
      it.evidence !== b.evidence ||
      it.deduction !== b.deduction ||
      it.advice !== b.advice
    ) {
      n += 1;
    }
  }
  for (const k of SECTION_KEYS) {
    if (current.sections[k] !== base.sections[k]) n += 1;
  }
  if (current.reviewer !== base.reviewer) n += 1;
  if (current.note !== base.note) n += 1;
  return n;
}

function scrollToId(id: string): void {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function scoreValue(value: string): number {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

export function ManualReviewPage() {
  const { bid = '', code = '' } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();

  const reportQ = useQuery({
    queryKey: ['report', bid, code],
    queryFn: () => api.getTeamReport(bid, code),
  });
  const data = reportQ.data;

  const [form, setForm] = useState<ReviewForm | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const initialJsonRef = useRef('');
  const initKeyRef = useRef('');
  const alertRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!data?.report || !data?.rubric) return;
    const key = `${bid}/${code}/${data.manual?.at ?? 'ai'}/${data.report.total}`;
    if (initKeyRef.current === key && form) return;
    const next = buildForm(data);
    initKeyRef.current = key;
    initialJsonRef.current = JSON.stringify(next);
    setForm(next);
  }, [bid, code, data, form]);

  useEffect(() => {
    if (error) alertRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [error]);

  if (reportQ.isLoading || (Boolean(data?.report && data?.rubric) && !form)) {
    return (
      <div className="mr-page">
        <div className="mr-state">
          <Link className="mr-back" to={`/batches/${bid}/teams/${code}`}>
            ← 返回报告
          </Link>
          <div className="mr-state-text">正在读取评分报告…</div>
        </div>
      </div>
    );
  }

  if (reportQ.isError || !data || !data.report || !data.rubric || !form) {
    const why = reportQ.isError
      ? errorDetail(reportQ.error)
      : '该队还没有可复核的评分报告。';
    return (
      <div className="mr-page">
        <div className="mr-state">
          <Link className="mr-back" to={`/batches/${bid}/teams/${code}`}>
            ← 返回报告
          </Link>
          <h1 className="mr-state-title">暂时无法人工复核</h1>
          <p className="mr-state-text">{why}</p>
          <Link className="mr-btn" to={`/batches/${bid}/teams/${code}`}>
            返回报告
          </Link>
        </div>
      </div>
    );
  }

  const report = data.report;
  const rubric = data.rubric;
  const ai = data.ai;
  const manual = data.manual;
  const groups = buildGroups(rubric, form.items);
  const aiItems = ai?.items ?? {};
  const aiTotal = ai?.total ?? null;
  const currentTotal = form.items.reduce((s, it) => s + scoreValue(it.score), 0);
  const totalMax = rubric.total;
  const delta = aiTotal === null ? 0 : currentTotal - aiTotal;
  const initial = initialJsonRef.current
    ? (JSON.parse(initialJsonRef.current) as ReviewForm)
    : form;
  const changes = changedCount(initial, form);
  const reviewerLen = charLen(form.reviewer);
  const noteLen = charLen(form.note);
  const stampWho = form.reviewer.trim();
  const stampText = stampWho
    ? `人工复核：${stampWho} · 保存日期`
    : '人工复核：保存日期';

  const goBack = () => {
    navigate(`/batches/${bid}/teams/${code}`);
  };

  const updateItem = (itemCode: string, patch: Partial<FormItem>) => {
    setForm((f) =>
      f
        ? { ...f, items: f.items.map((it) => (it.code === itemCode ? { ...it, ...patch } : it)) }
        : f,
    );
  };

  const updateText = (
    itemCode: string,
    field: 'evidence' | 'deduction' | 'advice',
    value: string,
  ) => {
    updateItem(itemCode, { [field]: value } as Partial<FormItem>);
  };

  const updateSection = (key: SectionKey, text: string) => {
    setForm((f) => (f ? { ...f, sections: { ...f.sections, [key]: text } } : f));
  };

  const handleSave = async () => {
    if (saving) return;
    const missing = form.items.filter(
      (it) => it.score.trim() === '' || !Number.isFinite(Number(it.score)),
    );
    if (missing.length) {
      setError(`请先填写完整的分数：${missing.map((it) => it.code).join('、')}`);
      return;
    }
    setSaving(true);
    setError('');
    try {
      const payload: TeamReportUpdate = {
        reviewer: form.reviewer,
        note: form.note,
        items: form.items.map((it) => ({
          code: it.code,
          score: Number(it.score),
          band: it.band,
          evidence: it.evidence,
          deduction: it.deduction,
          advice: it.advice,
        })),
        sections: Object.fromEntries(SECTION_KEYS.map((k) => [k, form.sections[k]])),
      };
      const res = await api.updateTeamReport(bid, code, payload);
      qc.setQueryData(['report', bid, code], res);
      void qc.invalidateQueries({ queryKey: ['teams', bid] });
      void qc.invalidateQueries({ queryKey: ['batch', bid] });
      message.success('已保存人工复核');
      navigate(`/batches/${bid}/teams/${code}`, { replace: true });
    } catch (e) {
      setError(errorDetail(e));
    } finally {
      setSaving(false);
    }
  };

  const handleCancel = () => {
    if (changes === 0) {
      goBack();
      return;
    }
    modal.confirm({
      title: '放弃未保存的修改？',
      content: '离开后，刚才的改动不会保留。',
      okText: '放弃修改',
      cancelText: '继续编辑',
      onOk: goBack,
    });
  };

  const renderItem = (item: FormItem) => {
    const aiItem = aiItems[item.code];
    const range = item.bands?.[item.band];
    const num = Number(item.score);
    const rangeOk =
      item.score.trim() !== '' &&
      Number.isFinite(num) &&
      range !== undefined &&
      num >= range[0] &&
      num <= range[1];
    const rangeText = range
      ? `${item.band}：${range[0] === range[1] ? range[0] : `${range[0]}–${range[1]}`} 分`
      : '';
    const changed =
      Boolean(aiItem) &&
      (Number(item.score) !== aiItem.score || item.band !== aiItem.band);
    const bandOptions = rubric.bands.length > 0 ? rubric.bands : Object.keys(item.bands ?? {});
    const textFields: Array<['evidence' | 'deduction' | 'advice', string]> = [
      ['evidence', '核心依据'],
      ['deduction', '主要扣分点'],
      ['advice', '改进建议'],
    ];

    return (
      <div className="mr-ind" key={item.code}>
        <div className="mr-ind-meta">
          <div className="mr-ind-name">
            <span className="mr-code">{item.code}</span>
            {item.name}
          </div>
          <div className="mr-ind-sub">满分 {item.full}</div>
          {aiItem && (
            <div className="mr-ind-sub">
              <span className={`mr-ai-orig${changed ? ' changed' : ''}`}>
                AI 原分 {aiItem.score}（{aiItem.band}）
              </span>
              {changed && <span className="mr-ai-changed">已改</span>}
            </div>
          )}
        </div>
        <div className="mr-ind-edit">
          <div className="mr-controls">
            <label className="mr-ctl">
              得分
              <input
                className="mr-score-input"
                type="number"
                min={0}
                max={item.full}
                step={1}
                aria-label={`${item.code} 得分`}
                value={item.score}
                onChange={(e) => updateItem(item.code, { score: e.target.value })}
              />
            </label>
            <label className="mr-ctl">
              档位
              <select
                className="mr-band-select"
                aria-label={`${item.code} 档位`}
                value={item.band}
                onChange={(e) => updateItem(item.code, { band: e.target.value })}
              >
                {bandOptions.map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </select>
            </label>
            {rangeText && <span className={`mr-range${rangeOk ? '' : ' bad'}`}>{rangeText}</span>}
          </div>
          <div className="mr-fields">
            {textFields.map(([field, label]) => {
              const value = item[field];
              const len = charLen(value);
              return (
                <label className="mr-field" key={field}>
                  <span className="mr-field-head">
                    <span>{label}</span>
                    <span className={`mr-counter${len > 150 ? ' over' : ''}`}>{len}/150</span>
                  </span>
                  <textarea
                    className="mr-textarea"
                    rows={3}
                    aria-label={`${item.code} ${label}`}
                    value={value}
                    onChange={(e) => updateText(item.code, field, e.target.value)}
                  />
                </label>
              );
            })}
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="mr-page">
      <header className="mr-head">
        <Link className="mr-back" to={`/batches/${bid}/teams/${code}`}>
          ← 返回报告
        </Link>
        <div className="mr-eyebrow">人工复核</div>
        <div className="mr-title-row">
          <h1 className="mr-title">
            <span className="mr-mono">{data.team.code}</span> {data.team.school}
          </h1>
          <span className="mr-status">
            <i />
            {manual ? '已人工复核' : '已出分'}
          </span>
        </div>
        <p className="mr-note">
          逐项修改分数、档位和文字；保存后系统自动重算汇总、核对分数并更新报告与 PDF。AI 原判始终保留，随时可以恢复。
        </p>
      </header>

      {error && (
        <div className="mr-alert" role="alert" ref={alertRef}>
          <div className="mr-alert-title">没有保存成功</div>
          <div className="mr-alert-detail">{error}</div>
        </div>
      )}

      <div className="mr-summary">
        <div className="mr-sum-total">
          当前总分 <b>{currentTotal}</b>
          <span className="mr-of">/ {totalMax}</span>
          {aiTotal !== null && (
            <>
              <span
                className={`mr-delta${delta > 0 ? ' up' : delta < 0 ? ' down' : ''}`}
              >
                {delta === 0 ? '未修改' : `较 AI 原判 ${delta > 0 ? '+' : ''}${delta}`}
              </span>
              <span className="mr-sum-ai">
                AI 原判 <b>{aiTotal}</b>
              </span>
            </>
          )}
        </div>
        <div className="mr-sum-groups">
          {groups.map((g) => {
            const cur = g.items.reduce((s, it) => s + scoreValue(it.score), 0);
            const aiSum = ai
              ? g.items.reduce((s, it) => s + (aiItems[it.code]?.score ?? 0), 0)
              : null;
            const d = aiSum === null ? 0 : cur - aiSum;
            return (
              <span className="mr-gsum" key={g.key}>
                {g.code ? `${g.code} ` : ''}
                {g.name}{' '}
                {aiSum !== null && d !== 0 ? (
                  <>
                    <span className="mr-old">{aiSum}</span>
                    <span className="mr-arr">→</span>
                    <b>{cur}</b>
                  </>
                ) : (
                  <b>{cur}</b>
                )}
                <span className="mr-of"> / {g.full}</span>
                {aiSum !== null && d !== 0 && (
                  <span className={`mr-diff${d < 0 ? ' down' : ''}`}>
                    {d > 0 ? '+' : ''}
                    {d}
                  </span>
                )}
              </span>
            );
          })}
        </div>
      </div>

      <div className="mr-body">
        <nav className="mr-toc" aria-label="本页内容">
          <div className="mr-toc-title">本页内容</div>
          {TOC_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className="mr-toc-link"
              onClick={() => scrollToId(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <main className="mr-main">
          <section className="mr-section" id="mr-detail">
            <div className="mr-sec-head">
              <h2>一、指标明细</h2>
              <span className="mr-sec-hint">
                每项可改 得分 / 档位 / 核心依据 / 主要扣分点 / 改进建议；编号、名称、满分固定
              </span>
            </div>
            {groups.map((g) => {
              const cur = g.items.reduce((s, it) => s + scoreValue(it.score), 0);
              const aiSum = ai
                ? g.items.reduce((s, it) => s + (aiItems[it.code]?.score ?? 0), 0)
                : null;
              return (
                <section className="mr-group" key={g.key} id={`mr-group-${g.code || 'other'}`}>
                  <div className="mr-group-head">
                    <div className="mr-group-title">
                      {g.code && <span className="mr-code">{g.code}</span>}
                      {g.name}
                      <span className="mr-group-full">满分 {g.full}</span>
                    </div>
                    <span className="mr-group-sum">
                      {aiSum !== null ? `AI 原判 ${aiSum} · ` : ''}
                      当前 <b>{cur}</b> / {g.full}
                    </span>
                  </div>
                  {g.items.map(renderItem)}
                </section>
              );
            })}
          </section>

          <section className="mr-section mr-auto-summary" id="mr-summary">
            <div className="mr-sec-head">
              <h2>二、分数汇总</h2>
              <span className="mr-sec-hint">系统自动计算，不可手填</span>
            </div>
            <p>保存时由系统按指标明细重算一级小计与总分，并整表重写。当前数值见页面顶部。</p>
          </section>

          <section className="mr-section" id="mr-sections">
            <div className="mr-sec-head">
              <h2>三～七、报告文字</h2>
              <span className="mr-sec-hint">直接在原文上修改；每节最多 1500 字</span>
            </div>
            {SECTION_KEYS.map((key) => {
              const text = form.sections[key];
              const len = charLen(text);
              const title = report.sections?.[key]?.title || SECTION_TITLES[key];
              return (
                <div className="mr-text-section" key={key} id={`mr-sec-${key}`}>
                  <div className="mr-text-head">
                    <h2>
                      <span className="mr-sec-no">{SECTION_NUM[key]}、</span>
                      {title}
                    </h2>
                    <span className={`mr-counter${len > 1500 ? ' over' : ''}`}>
                      {len}/1500
                    </span>
                  </div>
                  <textarea
                    className="mr-textarea mr-section-text"
                    rows={4}
                    aria-label={`第 ${key} 节 ${title}`}
                    value={text}
                    onChange={(e) => updateSection(key, e.target.value)}
                  />
                  {key === '7' && (
                    <div className="mr-hint">
                      保存时若本节未被手工改写，其中的“最终得分”会自动更新为新总分{' '}
                      <b>
                        {currentTotal}/{totalMax}
                      </b>
                      ；已经改写的保持原样。
                    </div>
                  )}
                </div>
              );
            })}
          </section>

          <section className="mr-section mr-review-info" id="mr-review-info">
            <div className="mr-sec-head">
              <h2>复核信息</h2>
              <span className="mr-sec-hint">选填；复核人写入报告表头，复核说明仅留档</span>
            </div>
            <div className="mr-info-grid">
              <label>
                <span className="mr-info-label">
                  <span>
                    复核人
                    <span className="mr-info-opt">选填 · ≤ 50 字</span>
                  </span>
                  <span className={`mr-counter${reviewerLen > 50 ? ' over' : ''}`}>
                    {reviewerLen}/50
                  </span>
                </span>
                <input
                  className="mr-input"
                  aria-label="复核人"
                  placeholder="如：张老师"
                  autoComplete="off"
                  value={form.reviewer}
                  onChange={(e) =>
                    setForm((f) => (f ? { ...f, reviewer: e.target.value } : f))
                  }
                />
              </label>
              <label>
                <span className="mr-info-label">
                  <span>
                    复核说明
                    <span className="mr-info-opt">选填 · ≤ 200 字</span>
                  </span>
                  <span className={`mr-counter${noteLen > 200 ? ' over' : ''}`}>
                    {noteLen}/200
                  </span>
                </span>
                <input
                  className="mr-input"
                  aria-label="复核说明"
                  placeholder="如：已复核 A1 依据，其余维持原判"
                  autoComplete="off"
                  value={form.note}
                  onChange={(e) => setForm((f) => (f ? { ...f, note: e.target.value } : f))}
                />
              </label>
            </div>
            <div className="mr-stamp">
              报告表头将显示：<b>{stampText}</b>
            </div>
            <div className="mr-hint">复核人不填也能保存；留空时报告表头只记录复核日期。</div>
          </section>
        </main>
      </div>

      <div className="mr-savebar">
        <div className="mr-save-state">
          <b>{changes === 0 ? '尚未修改' : `已修改 ${changes} 处`}</b>
          <span>
            {' '}
            · 当前总分 {currentTotal}
            {aiTotal !== null ? `（AI 原判 ${aiTotal}）` : ''}
          </span>
          <div className="mr-hint">
            保存后更新报告与 PDF；校验不通过时不会改动已保存的报告。
          </div>
        </div>
        <div className="mr-save-actions">
          <button
            type="button"
            className="mr-btn mr-btn-ghost"
            onClick={handleCancel}
            disabled={saving}
          >
            取消
          </button>
          <button
            type="button"
            className="mr-btn mr-btn-primary"
            onClick={() => void handleSave()}
            disabled={saving}
          >
            {saving ? '保存中…' : '保存复核'}
          </button>
        </div>
      </div>
    </div>
  );
}
