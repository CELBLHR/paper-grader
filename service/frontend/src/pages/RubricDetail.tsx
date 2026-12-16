import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Skeleton } from 'antd';
import type {
  BandRange,
  RubricAvailableCheck,
  RubricCheck,
  RubricCriteria,
  RubricDetail,
  RubricStructure,
  RubricSummary,
  RubricUnmappedRule,
  RubricUpdate,
  RubricValidation,
} from '../types';
import { api, ApiError, fileUrl, getSource } from '../api';
import { fmtTime } from '../lib/format';
import { RUBRIC_SOURCE, rubricStatusMeta } from '../lib/status';
import { availableCheckDesc, availableCheckLabel, checkParamText } from '../lib/teacherCopy';
import { PageHeader } from '../components/PageHeader';
import { MarkdownDoc } from '../components/MarkdownDoc';

interface RubricForm {
  name: string;
  event: string;
  track: string;
  edition: string;
  total: number;
  structure: RubricStructure;
  criteria: RubricCriteria;
  checks: RubricCheck[];
}

function formFromDetail(d: RubricDetail): RubricForm {
  return {
    name: d.meta.name,
    event: d.meta.event,
    track: d.meta.track,
    edition: d.meta.edition,
    total: d.meta.total,
    structure: structuredClone(d.rubric.structure),
    criteria: structuredClone(d.rubric.criteria),
    checks: structuredClone(d.rubric.checks),
  };
}

function numOrZero(v: number | null | undefined): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : 0;
}

function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail ? `${e.message}：${e.detail}` : e.message;
  if (e instanceof Error) return e.message;
  return '操作失败，请稍后重试';
}

function bodyFontExpect(c: RubricCheck) {
  return (c.expect ?? []).find((e) => e.role === 'body');
}

/**
 * 判断两个自动核对项是否语义等价。
 * 服务端模型抽取的 check id 可能带 d1_/d2_ 前缀（如 d1_font_profile），
 * 不能只比较 id 与 available_checks 的模板 id 是否相同。
 */
function sameCheck(a: RubricCheck, b: RubricCheck): boolean {
  if (a.type !== b.type) return false;
  if (a.type === 'text_length') {
    return (
      a.target === b.target && a.op === b.op && Number(a.value) === Number(b.value)
    );
  }
  if (a.type === 'pdf_font_profile') {
    const x = bodyFontExpect(a);
    const y = bodyFontExpect(b);
    return (
      !!x &&
      !!y &&
      x.family === y.family &&
      Number(x.size_pt) === Number(y.size_pt)
    );
  }
  return false;
}

export function RubricDetailPage() {
  const { rid = '' } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();

  const detailQ = useQuery({
    queryKey: ['rubric', rid],
    queryFn: () => api.getRubric(rid),
    enabled: Boolean(rid),
  });

  const [form, setForm] = useState<RubricForm | null>(null);
  const formRef = useRef<RubricForm | null>(null);
  const [validation, setValidation] = useState<RubricValidation | null>(null);
  const [status, setStatus] = useState<'draft' | 'active' | 'archived'>('draft');
  const statusRef = useRef<'draft' | 'active' | 'archived'>('draft');
  const [meta, setMeta] = useState<RubricSummary | null>(null);
  const [humanMd, setHumanMd] = useState('');
  const [unmapped, setUnmapped] = useState<RubricUnmappedRule[]>([]);
  const [availableChecks, setAvailableChecks] = useState<RubricAvailableCheck[]>([]);
  const [hasSourcePdf, setHasSourcePdf] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [openKeys, setOpenKeys] = useState<string[]>([]);
  const [tab, setTab] = useState<'human' | 'pdf'>('human');

  const versionRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const savingRef = useRef(false);
  const initRef = useRef('');
  const saveRef = useRef<() => Promise<RubricDetail | null>>(async () => null);
  const isMock = getSource() === 'mock';

  function clearSaveTimer() {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }

  function scheduleSave() {
    clearSaveTimer();
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      void saveRef.current();
    }, 700);
  }

  function hydrate(d: RubricDetail, resetForm: boolean) {
    setValidation(d.validation);
    setStatus(d.meta.status);
    statusRef.current = d.meta.status;
    setMeta(d.meta);
    setHumanMd(d.human_markdown ?? '');
    setUnmapped(d.unmapped_rules ?? []);
    setAvailableChecks(d.available_checks ?? []);
    setHasSourcePdf(d.has_source_pdf);
    if (resetForm) {
      const next = formFromDetail(d);
      formRef.current = next;
      setForm(next);
      versionRef.current += 1;
      setDirty(false);
      setSaveError('');
      const firstIndicator = d.rubric.structure.indicators[0]?.code;
      setOpenKeys(firstIndicator ? [firstIndicator] : []);
      qc.setQueryData(['rubric', rid], d);
    }
  }

  function acceptSaved(res: RubricDetail) {
    setValidation(res.validation);
    setStatus(res.meta.status);
    statusRef.current = res.meta.status;
    setMeta(res.meta);
    setHumanMd(res.human_markdown);
    qc.setQueryData(['rubric', rid], res);
  }

  async function saveNow(): Promise<RubricDetail | null> {
    const f = formRef.current;
    if (!f || statusRef.current !== 'draft') return null;
    if (savingRef.current) return null;
    clearSaveTimer();
    savingRef.current = true;
    setSaving(true);
    setSaveError('');
    const v = versionRef.current;
    const patch: RubricUpdate = {
      name: f.name,
      event: f.event,
      track: f.track,
      edition: f.edition,
      total: f.total,
      structure: f.structure,
      criteria: f.criteria,
      checks: f.checks,
    };
    try {
      const res = await api.updateRubric(rid, patch);
      acceptSaved(res);
      if (versionRef.current === v) {
        setDirty(false);
      } else {
        // 保存期间又改动过：继续自动保存最新表单
        scheduleSave();
      }
      return res;
    } catch (e) {
      setSaveError(errText(e));
      setDirty(true);
      return null;
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  saveRef.current = saveNow;

  function applyForm(updater: (f: RubricForm) => RubricForm, immediate = false) {
    const cur = formRef.current;
    if (!cur || statusRef.current !== 'draft') return;
    const next = updater(cur);
    formRef.current = next;
    setForm(next);
    versionRef.current += 1;
    setDirty(true);
    setSaveError('');
    if (immediate) {
      clearSaveTimer();
      void saveRef.current();
    } else {
      scheduleSave();
    }
  }

  function updateMetaField(key: 'name' | 'event' | 'track' | 'edition', value: string) {
    applyForm((f) => ({ ...f, [key]: value }) as RubricForm);
  }

  function updateTotal(value: number) {
    applyForm((f) => ({ ...f, total: value }));
  }

  function updateGroupFull(code: string, value: number) {
    applyForm((f) => ({
      ...f,
      structure: {
        ...f.structure,
        groups: f.structure.groups.map((g) => (g.code === code ? { ...g, full: value } : g)),
      },
    }));
  }

  function updateIndicatorFull(code: string, value: number) {
    applyForm((f) => ({
      ...f,
      structure: {
        ...f.structure,
        indicators: f.structure.indicators.map((i) =>
          i.code === code ? { ...i, full: value } : i,
        ),
      },
    }));
  }

  function updateBand(code: string, band: string, side: 0 | 1, value: number) {
    applyForm((f) => ({
      ...f,
      structure: {
        ...f.structure,
        indicators: f.structure.indicators.map((i) => {
          if (i.code !== code) return i;
          const curRange: BandRange = i.bands?.[band] ?? [0, 0];
          const nextRange: BandRange = side === 0 ? [value, curRange[1]] : [curRange[0], value];
          return { ...i, bands: { ...i.bands, [band]: nextRange } };
        }),
      },
    }));
  }

  function updateCriterion(code: string, band: string, value: string) {
    applyForm((f) => ({
      ...f,
      criteria: {
        ...f.criteria,
        [code]: { ...(f.criteria?.[code] ?? {}), [band]: value },
      },
    }));
  }

  function toggleCheck(index: number, value: boolean) {
    applyForm(
      (f) => ({
        ...f,
        checks: f.checks.map((c, i) => (i === index ? { ...c, enabled: value } : c)),
      }),
      true,
    );
  }

  function addCheck(item: RubricAvailableCheck) {
    applyForm(
      (f) => ({
        ...f,
        checks: [...f.checks, { ...structuredClone(item.default_item), enabled: true }],
      }),
      true,
    );
  }

  // 首次拿到详情时初始化表单；之后的缓存刷新（PUT/确认/停用后的重取）不覆盖表单态
  useEffect(() => {
    const d = detailQ.data;
    if (!d) return;
    if (initRef.current === d.meta.id) return;
    initRef.current = d.meta.id;
    hydrate(d, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailQ.data]);

  useEffect(
    () => () => {
      // 离开页面时若还有等待防抖保存的修改：立即发出最后一次 PUT，避免丢改动
      if (timerRef.current) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
        const f = formRef.current;
        if (f && statusRef.current === 'draft') {
          void api
            .updateRubric(rid, {
              name: f.name,
              event: f.event,
              track: f.track,
              edition: f.edition,
              total: f.total,
              structure: f.structure,
              criteria: f.criteria,
              checks: f.checks,
            })
            .catch(() => undefined);
        }
      }
    },
    [rid],
  );

  useEffect(() => {
    if (!dirty) return undefined;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  async function handleConfirm() {
    if (!form || confirming || !validation?.ok || dirty || saving || saveError) return;
    setConfirming(true);
    try {
      const res = await api.confirmRubric(rid);
      hydrate(res, true);
      void qc.invalidateQueries({ queryKey: ['rubrics'] });
      message.success('已启用，内容不可修改');
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (e) {
      if (e instanceof ApiError && e.errors?.length) {
        setValidation({
          ok: false,
          errors: e.errors,
          warnings: validation?.warnings ?? [],
        });
        modal.error({
          title: e.message,
          width: 640,
          content: (
            <div style={{ fontSize: 12.5, lineHeight: 1.8 }}>
              {e.errors.map((x) => (
                <div key={x}>· {x}</div>
              ))}
            </div>
          ),
        });
      } else {
        message.error(errText(e));
      }
    } finally {
      setConfirming(false);
    }
  }

  function setArchived(archived: boolean) {
    if (!meta) return;
    modal.confirm({
      title: archived ? `停用「${meta.name}」？` : `恢复启用「${meta.name}」？`,
      content: archived
        ? '停用后新建批次不能再选它；历史批次仍可正常查看和使用，随时可以恢复启用。'
        : '恢复后它会重新出现在新建批次的评分细则下拉框中。',
      okText: archived ? '停用' : '恢复启用',
      cancelText: '取消',
      onOk: async () => {
        try {
          const summary = await api.archiveRubric(rid, archived);
          setStatus(summary.status);
          statusRef.current = summary.status;
          setMeta((prev) => (prev ? { ...prev, ...summary } : summary));
          void qc.invalidateQueries({ queryKey: ['rubrics'] });
          void qc.invalidateQueries({ queryKey: ['rubric', rid] });
          message.success(archived ? '已停用' : '已恢复启用');
        } catch (e) {
          message.error(errText(e));
        }
      },
    });
  }

  function handleDelete() {
    if (!meta) return;
    modal.confirm({
      title: `删除评分细则「${meta.name}」？`,
      content: '删除后无法恢复，这份评分细则和上传的 PDF 会一并删除。',
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await api.deleteRubric(rid);
          message.success('已删除');
          void qc.invalidateQueries({ queryKey: ['rubrics'] });
          navigate('/rubrics', { replace: true });
        } catch (e) {
          message.error(errText(e));
        }
      },
    });
  }

  if (detailQ.isLoading || (!form && !detailQ.isError)) {
    return (
      <>
        <PageHeader
          back={{ to: '/rubrics', label: '返回评分细则' }}
          eyebrow="评分细则"
          title={<Skeleton.Input active style={{ width: 280 }} />}
        />
        <div className="card card-pad">
          <Skeleton active paragraph={{ rows: 8 }} />
        </div>
      </>
    );
  }

  if (detailQ.isError || !form || !meta) {
    return (
      <>
        <PageHeader back={{ to: '/rubrics', label: '返回评分细则' }} eyebrow="评分细则" title="细则详情" />
        <Alert
          type="error"
          showIcon
          message="读取评分细则失败"
          description={(detailQ.error as Error)?.message ?? '该评分细则可能已被删除'}
          action={
            <Button size="small" onClick={() => navigate('/rubrics')}>
              返回列表
            </Button>
          }
        />
      </>
    );
  }

  const stMeta = rubricStatusMeta(status);
  const deleteReason =
    meta.source === 'builtin'
      ? '系统自带的评分细则不能删除'
      : meta.used_batches > 0
        ? `已有 ${meta.used_batches} 个批次在使用，不能删除；可以停用`
        : '';
  const canConfirm =
    status === 'draft' && Boolean(validation?.ok) && !dirty && !saving && !saveError;

  const isDraft = status === 'draft';
  const allCodes = form.structure.indicators.map((indicator) => indicator.code);
  const allOpen =
    allCodes.length > 0 && allCodes.every((code) => openKeys.includes(code));
  const enabledCount = form.checks.filter((check) => check.enabled !== false).length;
  const indicatorsOfGroup = (groupCode: string) =>
    form.structure.indicators.filter((indicator) => indicator.group === groupCode);
  const groupFullSum = form.structure.groups.reduce(
    (sum, group) => sum + (Number(group.full) || 0),
    0,
  );
  const totalMismatch = groupFullSum !== Number(form.total);
  const validationErrors = validation?.errors ?? [];
  const errorSummary = validationErrors.length
    ? validationErrors.join('；')
    : '还有项目需要修正';
  const quietErrorText = saveError
    ? `保存失败：${saveError}`
    : validation && !validation.ok
      ? `核对未通过：${errorSummary}。修正后即可启用。`
      : '';
  const checkNames = form.checks
    .filter((check) => check.enabled !== false)
    .map((check) => {
      const name = availableCheckLabel(check.type, check.type);
      const feeds = check.feeds?.length ? ` (${check.feeds.join('、')})` : '';
      return `${name}${feeds}`;
    })
    .join(' · ');
  const checking = dirty || saving;
  const statusPillClass =
    status === 'draft'
      ? 'pill pill-warn'
      : status === 'active'
        ? 'pill pill-ok'
        : 'pill pill-neutral';
  const validationPillClass =
    !validation || checking
      ? 'pill pill-neutral'
      : validation.ok
        ? 'pill pill-ok'
        : isDraft
          ? 'pill pill-danger'
          : 'pill pill-warn';
  const validationPillText =
    !validation || checking ? '正在核对' : validation.ok ? '核对无误' : '核对有误';
  const confirmBlockedTitle = saveError
    ? '上次保存失败'
    : !validation?.ok
      ? '还有内容需要修正'
      : dirty || saving
        ? '修改正在保存'
        : '正在核对';
  const sourceLabel =
    meta.source === 'imported' ? '上传 PDF' : RUBRIC_SOURCE[meta.source];
  const sourceTitle = [sourceLabel, meta.source_file].filter(Boolean).join(' · ');
  const tierClass = (index: number) =>
    ['tier-a', 'tier-b', 'tier-c', 'tier-d'][index] ?? '';

  function toggleAllDimensions() {
    setOpenKeys(allOpen ? [] : allCodes);
  }

  function openReferenceFull() {
    if (tab === 'pdf') {
      if (!hasSourcePdf || isMock) {
        message.info('当前没有可打开的原始 PDF');
        return;
      }
      window.open(fileUrl(`/rubrics/${rid}/source.pdf`), '_blank', 'noopener,noreferrer');
      return;
    }
    if (!humanMd) {
      message.info('暂无校对稿');
      return;
    }
    modal.info({
      title: '校对稿',
      width: 880,
      okText: '关闭',
      content: (
        <div style={{ maxHeight: '70vh', overflow: 'auto' }}>
          <MarkdownDoc markdown={humanMd} />
        </div>
      ),
    });
  }

  const deleteButton = (
    <span title={deleteReason || undefined}>
      <button
        type="button"
        className={isDraft ? 'btn btn-danger-ghost' : 'btn btn-danger-outline'}
        disabled={Boolean(deleteReason) || confirming}
        onClick={handleDelete}
      >
        删除
      </button>
    </span>
  );

  return (
    <div className={`rubric-v2 ${isDraft ? 'rv-draft' : 'rv-detail'}`}>
      <div className="page-head">
        <div>
          <div className="crumb">
            <Link to="/rubrics">评分细则</Link>
            <span className="sep">/</span>
            <span className="curr">{form.name || meta.name}</span>
          </div>
          <div className="title-row">
            <h1 className="page-title">{form.name || meta.name}</h1>
            <span className={statusPillClass}>
              <span className="pill-dot" />
              {stMeta.label}
            </span>
            <span className={validationPillClass}>
              <span className="pill-dot" />
              {validationPillText}
            </span>
          </div>
          <div className="page-sub">
            <span title={sourceTitle}>来源：{sourceLabel}</span>
            {isDraft ? (
              <>
                <span className="sub-sep">·</span>
                <span>
                  总分 <span className="mono">{form.total}</span>
                </span>
                <span className="sub-sep">·</span>
                <span>
                  {form.structure.groups.length} 个一级指标 ·{' '}
                  {form.structure.indicators.length} 个二级指标
                </span>
                <span className="sub-sep">·</span>
                <span>核对无误后点击「确认并启用」即可用于新建批次</span>
              </>
            ) : (
              <>
                <span className="sub-sep">·</span>
                <span>
                  {meta.used_batches > 0
                    ? `已有 ${meta.used_batches} 个批次使用`
                    : '尚未用于批次'}
                </span>
                <span className="sub-sep">·</span>
                <span title={fmtTime(meta.updated_at)}>更新于 {fmtTime(meta.updated_at)}</span>
                <span className="sub-sep">·</span>
                <span>
                  {status === 'active'
                    ? '已启用内容锁定，如需调整请上传新版本，历史批阅不受影响'
                    : '已停用内容锁定，恢复启用前不会用于新建批次；历史批阅不受影响'}
                </span>
              </>
            )}
          </div>
        </div>

        <div className="head-actions">
          {isDraft ? (
            <>
              {deleteButton}
              <button
                type="button"
                className="btn"
                disabled={!dirty || saving || confirming}
                title={!dirty ? '当前没有需要保存的修改' : undefined}
                onClick={() => void saveNow()}
              >
                {saving ? '保存中…' : '保存草稿'}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!canConfirm || confirming}
                title={!canConfirm ? confirmBlockedTitle : undefined}
                onClick={() => void handleConfirm()}
              >
                {confirming ? '启用中…' : '确认并启用'}
              </button>
            </>
          ) : status === 'active' ? (
            <>
              {!deleteReason && deleteButton}
              <button type="button" className="btn" onClick={() => setArchived(true)}>
                停用
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() =>
                  navigate(`/batches/new?rubric=${encodeURIComponent(rid)}`)
                }
              >
                → 去新建批次
              </button>
            </>
          ) : (
            <>
              {!deleteReason && deleteButton}
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setArchived(false)}
              >
                恢复启用
              </button>
            </>
          )}
        </div>
      </div>

      {isDraft && quietErrorText && (
        <div className="quiet-error-bar" role="alert">
          <span>{quietErrorText}</span>
        </div>
      )}

      {!isDraft && (
        <section className="meta-strip">
          <div className="meta-cell accent">
            <div className="meta-label">总分与结构</div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
              <span className="meta-big mono">{form.total}</span>
              <span className="meta-sub">
                {form.structure.groups.length} 一级 · {form.structure.indicators.length} 二级
              </span>
            </div>
          </div>
          <div className="meta-cell">
            <div className="meta-label">适用赛事</div>
            <div className="meta-val" title={form.event}>
              {form.event || '—'}
            </div>
            <div className="meta-sub mono">ID: {meta.id}</div>
          </div>
          <div className="meta-cell">
            <div className="meta-label">赛道 / 届次</div>
            <div className="meta-val">
              {[form.track, form.edition].filter(Boolean).join(' · ') || '—'}
            </div>
            <div className="meta-sub">判分框架：{meta.policy_id || '—'}</div>
          </div>
          <div className="meta-cell">
            <div className="meta-label">自动核对</div>
            <div className="meta-val" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ color: 'var(--ok)' }}>已开启 {enabledCount} 项</span>
            </div>
            <div className="meta-sub">{checkNames || '—'}</div>
          </div>
        </section>
      )}

      <div className="workspace-grid">
        <div className="left-stack">
          {isDraft && (
            <section className="card sec-card">
              <div className="sec-head">
                <div className="sec-head-left">
                  <h2 className="sec-title">基本信息</h2>
                  <span className="sec-desc">
                    可修改名称、赛事、赛道、届次和总分；编号与来源由系统自动记录
                  </span>
                </div>
              </div>
              <div className="edit-grid">
                <div className="field">
                  <label htmlFor="rubric-name">细则名称</label>
                  <input
                    id="rubric-name"
                    type="text"
                    value={form.name}
                    maxLength={80}
                    onChange={(event) => updateMetaField('name', event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="rubric-event">赛事</label>
                  <input
                    id="rubric-event"
                    type="text"
                    value={form.event}
                    maxLength={80}
                    onChange={(event) => updateMetaField('event', event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="rubric-track">赛道 / 赛区</label>
                  <input
                    id="rubric-track"
                    type="text"
                    value={form.track}
                    maxLength={60}
                    onChange={(event) => updateMetaField('track', event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="rubric-edition">届次</label>
                  <input
                    id="rubric-edition"
                    type="text"
                    className="mono"
                    value={form.edition}
                    maxLength={20}
                    onChange={(event) => updateMetaField('edition', event.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="rubric-total">总分</label>
                  <input
                    id="rubric-total"
                    type="number"
                    min={1}
                    max={10000}
                    className={`mono${totalMismatch ? ' input-err' : ''}`}
                    value={form.total}
                    onChange={(event) =>
                      updateTotal(numOrZero(Number(event.target.value)))
                    }
                  />
                </div>
                <div className="field">
                  <label>编号与来源</label>
                  <div className="field-static">
                    <span className="mono">{meta.id}</span>
                    <span style={{ color: '#d1d5db' }}>·</span>
                    <span title={meta.source_file || undefined}>{sourceLabel}</span>
                  </div>
                </div>
              </div>
            </section>
          )}

          <section className="card sec-card">
            <div className="sec-head">
              <div className="sec-head-left">
                <h2 className="sec-title">指标与档位</h2>
                <span className="sec-count mono">
                  {form.structure.groups.length} 个一级 /{' '}
                  {form.structure.indicators.length} 个二级
                </span>
                <span className="sec-desc">
                  {isDraft
                    ? '可调整每个指标的分值、各档分数范围和评分标准原文；指标项本身不能增删'
                    : '点击任意指标展开查看各档分值范围与评分标准原文'}
                </span>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                onClick={toggleAllDimensions}
              >
                {allOpen ? '收起全部' : '展开全部'}
              </button>
            </div>

            <div>
              {form.structure.groups.map((group) => {
                const indicators = indicatorsOfGroup(group.code);
                const subSum = indicators.reduce(
                  (sum, indicator) => sum + (Number(indicator.full) || 0),
                  0,
                );
                const mismatch = isDraft && subSum !== Number(group.full);
                return (
                  <div className="dim-group" key={group.code}>
                    <div className="dim-head">
                      <div className="dim-title-wrap">
                        <span
                          className={`code-badge mono${isDraft ? '' : ' dim'}`}
                        >
                          {group.code}
                        </span>
                        <span className="dim-name">{group.name}</span>
                      </div>
                      {isDraft ? (
                        <div className="dim-score-ctrl mono">
                          <span className={mismatch ? 'score-mismatch-text' : ''}>
                            分项合计 {subSum}
                          </span>
                          <span>/ 满分</span>
                          <input
                            className={`num-input mono${mismatch ? ' err' : ''}`}
                            type="number"
                            min={1}
                            value={group.full}
                            aria-label={`${group.code} ${group.name} 满分`}
                            onChange={(event) =>
                              updateGroupFull(
                                group.code,
                                Math.max(1, numOrZero(Number(event.target.value))),
                              )
                            }
                          />
                        </div>
                      ) : (
                        <div className="dim-score">
                          <span>满分</span>
                          <strong>{group.full} 分</strong>
                        </div>
                      )}
                    </div>

                    {indicators.map((indicator) => {
                      const open = openKeys.includes(indicator.code);
                      return (
                        <div
                          className={`ind-item${open ? ' open' : ''}`}
                          key={indicator.code}
                        >
                          <button
                            type="button"
                            className="ind-row"
                            aria-expanded={open}
                            onClick={() =>
                              setOpenKeys((keys) =>
                                keys.includes(indicator.code)
                                  ? keys.filter((key) => key !== indicator.code)
                                  : [...keys, indicator.code],
                              )
                            }
                          >
                            <div className="ind-left">
                              <span className="ind-chevron">
                                <svg
                                  width="14"
                                  height="14"
                                  viewBox="0 0 24 24"
                                  fill="none"
                                  stroke="currentColor"
                                  strokeWidth="2.2"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                  aria-hidden
                                >
                                  <polyline points="9 18 15 12 9 6" />
                                </svg>
                              </span>
                              <span className="code-badge mono">
                                {indicator.code}
                              </span>
                              <span className="ind-name">{indicator.name}</span>
                            </div>
                            <div className="ind-right mono">
                              {isDraft ? (
                                <span>满分 {indicator.full}</span>
                              ) : (
                                <span className="ind-score-chip mono">
                                  满分 {indicator.full}
                                </span>
                              )}
                            </div>
                          </button>

                          {open &&
                            (isDraft ? (
                              <div className="ind-editor">
                                <div className="ind-editor-top">
                                  <div
                                    style={{
                                      display: 'flex',
                                      alignItems: 'center',
                                      gap: 8,
                                    }}
                                  >
                                    <span
                                      style={{
                                        color: 'var(--ink-2)',
                                        fontWeight: 500,
                                      }}
                                    >
                                      本项满分
                                    </span>
                                    <input
                                      className="num-input mono"
                                      type="number"
                                      min={1}
                                      value={indicator.full}
                                      aria-label={`${indicator.code} ${indicator.name} 满分`}
                                      onChange={(event) =>
                                        updateIndicatorFull(
                                          indicator.code,
                                          Math.max(
                                            1,
                                            numOrZero(Number(event.target.value)),
                                          ),
                                        )
                                      }
                                    />
                                    <span>分</span>
                                  </div>
                                  <span>各档分数范围与评分标准原文</span>
                                </div>
                                <div className="tier-edit-grid">
                                  {form.structure.bands.map((band, bandIndex) => {
                                    const range = indicator.bands?.[band] ?? [0, 0];
                                    const desc =
                                      form.criteria?.[indicator.code]?.[band] ?? '';
                                    return (
                                      <div className="tier-card" key={band}>
                                        <div className="tier-card-head">
                                          <span
                                            className={`tier-label ${tierClass(
                                              bandIndex,
                                            )}`}
                                          >
                                            {band}
                                          </span>
                                          <div className="range-inputs mono">
                                            <input
                                              className="num-input num-input-mini mono"
                                              type="number"
                                              min={0}
                                              value={range[0]}
                                              aria-label={`${indicator.code} ${band} 最低分`}
                                              onChange={(event) =>
                                                updateBand(
                                                  indicator.code,
                                                  band,
                                                  0,
                                                  Math.max(
                                                    0,
                                                    numOrZero(
                                                      Number(event.target.value),
                                                    ),
                                                  ),
                                                )
                                              }
                                            />
                                            <span>–</span>
                                            <input
                                              className="num-input num-input-mini mono"
                                              type="number"
                                              min={0}
                                              value={range[1]}
                                              aria-label={`${indicator.code} ${band} 最高分`}
                                              onChange={(event) =>
                                                updateBand(
                                                  indicator.code,
                                                  band,
                                                  1,
                                                  Math.max(
                                                    0,
                                                    numOrZero(
                                                      Number(event.target.value),
                                                    ),
                                                  ),
                                                )
                                              }
                                            />
                                            <span>分</span>
                                          </div>
                                        </div>
                                        <textarea
                                          className="tier-ta"
                                          rows={2}
                                          value={desc}
                                          aria-label={`${indicator.code} ${band} 评分标准原文`}
                                          onChange={(event) =>
                                            updateCriterion(
                                              indicator.code,
                                              band,
                                              event.target.value,
                                            )
                                          }
                                        />
                                      </div>
                                    );
                                  })}
                                </div>
                              </div>
                            ) : (
                              <div className="ind-detail">
                                <div className="tier-grid">
                                  {form.structure.bands.map((band, bandIndex) => {
                                    const range = indicator.bands?.[band] ?? [0, 0];
                                    const desc =
                                      form.criteria?.[indicator.code]?.[band] ?? '';
                                    return (
                                      <div className="tier-box" key={band}>
                                        <div className="tier-head">
                                          <span
                                            className={`tier-tag ${tierClass(
                                              bandIndex,
                                            )}`}
                                          >
                                            {band}
                                          </span>
                                          <span className="tier-range mono">
                                            {range[0]}–{range[1]} 分
                                          </span>
                                        </div>
                                        <p className="tier-text">{desc || '—'}</p>
                                      </div>
                                    );
                                  })}
                                </div>
                              </div>
                            ))}
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          </section>

          <section className="card sec-card">
            <div className="sec-head">
              <div className="sec-head-left">
                <h2 className="sec-title">自动核对</h2>
                <span className="sec-count mono">
                  已开启 {enabledCount} / 共 {form.checks.length} 项
                </span>
                <span className="sec-desc">
                  {isDraft
                    ? '关闭后原来的设置会保留，随时可以重新打开；关闭的项目不再参与自动核对'
                    : '判卷前由程序自动核验并写入报告概览'}
                </span>
              </div>
            </div>

            {form.checks.length === 0 ? (
              <div className="check-empty">还没有自动核对项。</div>
            ) : (
              <div className="check-list">
                {form.checks.map((check, index) => {
                  const on = check.enabled !== false;
                  return (
                    <div
                      className={`check-row${on || !isDraft ? '' : ' is-off'}`}
                      key={`${check.id}-${index}`}
                    >
                      <div className="check-main">
                        {isDraft ? (
                          <button
                            type="button"
                            className={`toggle${on ? '' : ' off'}`}
                            aria-label={on ? '关闭自动核对项' : '开启自动核对项'}
                            aria-pressed={on}
                            title={on ? '点击关闭' : '点击开启'}
                            onClick={() => toggleCheck(index, !on)}
                          />
                        ) : (
                          <div className="check-icon" aria-hidden>
                            <svg
                              width="13"
                              height="13"
                              viewBox="0 0 24 24"
                              fill="none"
                              stroke="currentColor"
                              strokeWidth="2.5"
                              strokeLinecap="round"
                              strokeLinejoin="round"
                            >
                              <polyline points="20 6 9 17 4 12" />
                            </svg>
                          </div>
                        )}
                        <div>
                          <div className="check-title">{check.desc || check.id}</div>
                          <div className="check-sub">
                            <span>{checkParamText(check)}</span>
                            {isDraft ? (
                              check.feeds?.length ? (
                                <span>· 对应指标 {check.feeds.join('、')}</span>
                              ) : null
                            ) : (
                              check.feeds?.length ? (
                                <span className="check-target-chip mono">
                                  对应指标 {check.feeds.join('、')}
                                </span>
                              ) : null
                            )}
                            {!on && isDraft && <span>· 已关闭（设置保留）</span>}
                          </div>
                        </div>
                      </div>
                      <span
                        className={`pill ${on ? 'pill-ok' : 'pill-neutral'}`}
                      >
                        <span className="pill-dot" />
                        {on ? '已开启' : '已关闭'}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {isDraft && availableChecks.length > 0 && (
              <div className="addable-box">
                <div className="addable-label">可添加的自动核对项</div>
                {availableChecks.map((available) => {
                  const present = form.checks.some((check) =>
                    sameCheck(check, available.default_item),
                  );
                  return (
                    <div className="addable-row" key={`${available.type}-${available.default_item.id}`}>
                      <div style={{ minWidth: 0 }}>
                        <div
                          style={{
                            fontSize: 13,
                            fontWeight: 600,
                            color: 'var(--ink)',
                          }}
                        >
                          {availableCheckLabel(available.type, available.label)}
                        </div>
                        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
                          {availableCheckDesc(available.type, available.desc)}
                        </div>
                      </div>
                      {present ? (
                        <span className="pill pill-neutral">已添加</span>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => addCheck(available)}
                        >
                          + 添加
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="card sec-card">
            <div className="sec-head">
              <div className="sec-head-left">
                <h2 className="sec-title">暂不能自动核对的要求</h2>
                <span className="sec-count mono">{unmapped.length}</span>
                <span className="sec-desc">
                  这些要求不参与自动核对，由 AI 判卷时结合评分标准判断
                </span>
              </div>
            </div>

            {unmapped.length === 0 ? (
              <div className="check-empty">没有暂不能自动核对的要求。</div>
            ) : (
              <div className="req-list">
                {unmapped.map((rule, index) => (
                  <div className="req-row" key={`${rule.indicator}-${index}-${rule.rule}`}>
                    <span className="req-badge mono">{rule.indicator}</span>
                    <div className="req-content">
                      <div className="req-title">{rule.rule}</div>
                      <div className="req-reason">{rule.reason}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        <aside className="card ref-card">
          <div className="ref-head">
            <div className="ref-tabs">
              <button
                type="button"
                className={`ref-tab${tab === 'human' ? ' active' : ''}`}
                aria-pressed={tab === 'human'}
                onClick={() => setTab('human')}
              >
                校对稿
              </button>
              <button
                type="button"
                className={`ref-tab${tab === 'pdf' ? ' active' : ''}`}
                aria-pressed={tab === 'pdf'}
                onClick={() => setTab('pdf')}
              >
                原 PDF
              </button>
            </div>
            <button
              type="button"
              className="ref-expand-btn"
              title={tab === 'pdf' ? '在新窗口打开原 PDF' : '放大查看校对稿'}
              onClick={openReferenceFull}
            >
              <svg
                width="13"
                height="13"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden
              >
                <polyline points="15 3 21 3 21 9" />
                <polyline points="9 21 3 21 3 15" />
                <line x1="21" y1="3" x2="14" y2="10" />
                <line x1="3" y1="21" x2="10" y2="14" />
              </svg>
              放大
            </button>
          </div>

          {tab === 'human' ? (
            <div className="ref-body">
              {humanMd ? (
                <MarkdownDoc markdown={humanMd} />
              ) : (
                <div className="ref-empty">暂无校对稿</div>
              )}
            </div>
          ) : (
            <div className="ref-body">
              {hasSourcePdf && !isMock ? (
                <>
                  <iframe
                    title="评分细则原始 PDF"
                    className="rubric-pdf-frame"
                    src={fileUrl(`/rubrics/${rid}/source.pdf`)}
                  />
                  <div className="ref-pdf-actions">
                    <a
                      href={fileUrl(`/rubrics/${rid}/source.pdf`)}
                      target="_blank"
                      rel="noreferrer"
                      className="small"
                    >
                      在新窗口打开原 PDF
                    </a>
                  </div>
                </>
              ) : (
                <div className="ref-pdf-note">
                  {isMock && hasSourcePdf
                    ? '演示模式下不显示 PDF 预览；正式环境会在这里显示原始评分细则 PDF。'
                    : hasSourcePdf
                      ? '原始 PDF 暂时不可用。'
                      : '这是系统自带的评分细则，没有上传的原始 PDF。'}
                </div>
              )}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
