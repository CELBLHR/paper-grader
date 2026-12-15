import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App as AntApp,
  Button,
  Collapse,
  Input,
  InputNumber,
  Skeleton,
  Switch,
  Tabs,
  Tooltip,
} from 'antd';
import {
  ArrowRightOutlined,
  CheckCircleFilled,
  CheckOutlined,
  DeleteOutlined,
  InfoCircleOutlined,
  PlusOutlined,
  SaveOutlined,
  StopOutlined,
  UndoOutlined,
} from '@ant-design/icons';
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
import { Pill } from '../components/Pill';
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

function codeMentioned(errors: string[], code: string): boolean {
  try {
    return errors.some((e) =>
      new RegExp(`(^|[^A-Za-z0-9])${code}(?![A-Za-z0-9])`).test(e),
    );
  } catch {
    return errors.some((e) => e.includes(code));
  }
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
  const [lastSavedAt, setLastSavedAt] = useState('');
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
    setLastSavedAt(d.meta.updated_at);
    if (resetForm) {
      const next = formFromDetail(d);
      formRef.current = next;
      setForm(next);
      versionRef.current += 1;
      setDirty(false);
      setSaveError('');
      setOpenKeys([]);
      qc.setQueryData(['rubric', rid], d);
    }
  }

  function acceptSaved(res: RubricDetail) {
    setValidation(res.validation);
    setStatus(res.meta.status);
    statusRef.current = res.meta.status;
    setMeta(res.meta);
    setHumanMd(res.human_markdown);
    setLastSavedAt(res.meta.updated_at);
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
          setLastSavedAt(summary.updated_at);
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

  const readOnly = status !== 'draft';
  const stMeta = rubricStatusMeta(status);
  const deleteReason =
    meta.source === 'builtin'
      ? '系统自带的评分细则不能删除'
      : meta.used_batches > 0
        ? `已有 ${meta.used_batches} 个批次在使用，不能删除；可以停用`
        : '';
  const canConfirm =
    status === 'draft' && Boolean(validation?.ok) && !dirty && !saving && !saveError;

  const deleteButton = (
    <Tooltip title={deleteReason}>
      <span>
        <Button
          type="text"
          danger
          icon={<DeleteOutlined />}
          disabled={Boolean(deleteReason)}
          onClick={handleDelete}
        >
          删除
        </Button>
      </span>
    </Tooltip>
  );

  const headerActions = (
    <>
      {status === 'draft' && (
        <>
          {deleteButton}
          <Button
            icon={<SaveOutlined />}
            loading={saving}
            disabled={!dirty || saving}
            onClick={() => void saveNow()}
          >
            保存
          </Button>
        </>
      )}
      {status === 'active' && (
        <>
          {deleteButton}
          <Button icon={<StopOutlined />} onClick={() => setArchived(true)}>
            停用
          </Button>
          <Link to={`/batches/new?rubric=${encodeURIComponent(rid)}`}>
            <Button type="primary" icon={<ArrowRightOutlined />}>
              去新建批次
            </Button>
          </Link>
        </>
      )}
      {status === 'archived' && (
        <>
          {deleteButton}
          <Button type="primary" icon={<UndoOutlined />} onClick={() => setArchived(false)}>
            恢复启用
          </Button>
        </>
      )}
    </>
  );

  const enabledCount = form.checks.filter((c) => c.enabled !== false).length;
  const allCodes = form.structure.indicators.map((i) => i.code);

  const toggleAll = () => {
    setOpenKeys((keys) => (keys.length >= allCodes.length ? [] : allCodes));
  };

  return (
    <>
      <PageHeader
        back={{ to: '/rubrics', label: '返回评分细则' }}
        eyebrow="评分细则"
        title={
          <>
            {form.name || meta.name}
            <Pill tone={stMeta.tone}>{stMeta.label}</Pill>
          </>
        }
        sub={
          <>
            <span>来源：{RUBRIC_SOURCE[meta.source]}</span>
            <span className="sep">·</span>
            <span>总分 {form.total}</span>
            <span className="sep">·</span>
            <span>{form.structure.groups.length} 个一级指标</span>
            <span className="sep">·</span>
            <span>{form.structure.indicators.length} 个二级指标</span>
            <span className="sep">·</span>
            <span title={fmtTime(meta.updated_at)}>更新于 {fmtTime(meta.updated_at)}</span>
            {meta.source === 'imported' && meta.source_file && (
              <>
                <span className="sep">·</span>
                <span>文件 {meta.source_file}</span>
              </>
            )}
          </>
        }
        actions={headerActions}
      />

      {status === 'draft' && (
        <div className="reconcile warn">
          <InfoCircleOutlined className="ri" />
          <div>
            <b>待确认</b>：可以修改基本信息、分值、各档分数范围和评分标准原文，也可以打开或关闭自动核对项；
            修改后系统会自动检查。
            <div style={{ fontSize: 12, marginTop: 2, opacity: 0.85 }}>
              所有项目通过后才能启用；启用前不会出现在新建批次的评分细则选项中。
            </div>
          </div>
        </div>
      )}
      {status === 'active' && (
        <div className="reconcile ok">
          <CheckCircleFilled className="ri" />
          <div>
            <b>已启用</b>：内容不能再修改，新建批次时可以选择这份评分细则。
            <div style={{ fontSize: 12, marginTop: 2, opacity: 0.85 }}>
              如需调整评分标准，请重新上传一份新的评分细则；旧的可以停用，已批阅的历史批次不受影响。
            </div>
          </div>
        </div>
      )}
      {status === 'archived' && (
        <div className="reconcile warn">
          <StopOutlined className="ri" />
          <div>
            <b>已停用</b>：新建批次时不能再选择它；已批阅的历史批次仍可查看，随时可以恢复启用。
          </div>
        </div>
      )}

      <div className="rubric-layout">
        <div className="rubric-main">
          {/* 基本信息 */}
          <div className="card card-pad">
            <div className="card-title" style={{ marginBottom: 14 }}>
              基本信息
              <span className="card-hint" style={{ marginLeft: 8, fontWeight: 400 }}>
                可以修改名称、赛事、赛道、届次和总分；编号与来源由系统自动记录
              </span>
            </div>
            <div className="form-grid-2">
              <div className="field">
                <div className="form-label">细则名称</div>
                <Input
                  value={form.name}
                  maxLength={80}
                  disabled={readOnly}
                  onChange={(e) => updateMetaField('name', e.target.value)}
                />
              </div>
              <div className="field">
                <div className="form-label">赛事</div>
                <Input
                  value={form.event}
                  maxLength={80}
                  disabled={readOnly}
                  onChange={(e) => updateMetaField('event', e.target.value)}
                />
              </div>
              <div className="field">
                <div className="form-label">赛道 / 赛区</div>
                <Input
                  value={form.track}
                  maxLength={60}
                  disabled={readOnly}
                  onChange={(e) => updateMetaField('track', e.target.value)}
                />
              </div>
              <div className="field">
                <div className="form-label">届次</div>
                <Input
                  value={form.edition}
                  maxLength={20}
                  disabled={readOnly}
                  onChange={(e) => updateMetaField('edition', e.target.value)}
                />
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <div className="form-label">总分</div>
                <InputNumber
                  value={form.total}
                  min={1}
                  max={10000}
                  disabled={readOnly}
                  style={{ width: '100%' }}
                  onChange={(v) => updateTotal(numOrZero(v))}
                />
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <div className="form-label">其他信息</div>
                <div className="form-hint" style={{ marginTop: 8 }}>
                  来源：{RUBRIC_SOURCE[meta.source]} ·{' '}
                  {meta.used_batches > 0
                    ? `已有 ${meta.used_batches} 个批次使用`
                    : '尚未用于批次'}
                </div>
              </div>
            </div>
          </div>

          {/* 指标与档位 */}
          <div className="card card-pad section-gap">
            <div className="card-title" style={{ marginBottom: 14 }}>
              指标与档位
              <span className="count">
                {form.structure.groups.length} 一级 / {form.structure.indicators.length} 二级
              </span>
              <span className="card-hint" style={{ marginLeft: 8, fontWeight: 400 }}>
                可调整每个指标的分值、各档分数范围和评分标准原文；指标项本身不能增删
              </span>
              <Button size="small" style={{ marginLeft: 'auto' }} onClick={toggleAll}>
                {openKeys.length >= allCodes.length ? '收起全部' : '展开全部'}
              </Button>
            </div>

            {form.structure.groups.map((g) => {
              const sum = g.members.reduce((acc, code) => {
                const ind = form.structure.indicators.find((i) => i.code === code);
                return acc + (ind?.full ?? 0);
              }, 0);
              const groupErr = validation ? codeMentioned(validation.errors, g.code) : false;
              const items = g.members.flatMap((code) => {
                const ind = form.structure.indicators.find((i) => i.code === code);
                if (!ind) return [];
                const indErr = validation ? codeMentioned(validation.errors, ind.code) : false;
                return [
                  {
                    key: ind.code,
                    label: (
                      <div className="ind-head">
                        <span className="code-chip">{ind.code}</span>
                        <span className="ind-head-name">{ind.name}</span>
                        <span className="ind-head-meta">满分 {ind.full}</span>
                        {indErr && <Pill tone="bad">有错误</Pill>}
                      </div>
                    ),
                    children: (
                      <div className="ind-body">
                        <div className="ind-full-row">
                          <span className="ind-field-label">该指标满分</span>
                          <InputNumber
                            size="small"
                            min={0}
                            value={ind.full}
                            disabled={readOnly}
                            style={{ width: 96 }}
                            onChange={(v) => updateIndicatorFull(ind.code, numOrZero(v))}
                          />
                          <span className="form-hint" style={{ marginTop: 0 }}>
                            调整后系统会自动检查分值是否对得上。
                          </span>
                        </div>
                        {form.structure.bands.map((band) => {
                          const range = ind.bands?.[band] ?? [0, 0];
                          return (
                            <div className="band-grid" key={band}>
                              <div className="band-name">{band}</div>
                              <div className="band-range">
                                <InputNumber
                                  size="small"
                                  min={0}
                                  value={range[0]}
                                  disabled={readOnly}
                                  style={{ width: 74 }}
                                  onChange={(v) => updateBand(ind.code, band, 0, numOrZero(v))}
                                />
                                <span>–</span>
                                <InputNumber
                                  size="small"
                                  min={0}
                                  value={range[1]}
                                  disabled={readOnly}
                                  style={{ width: 74 }}
                                  onChange={(v) => updateBand(ind.code, band, 1, numOrZero(v))}
                                />
                              </div>
                              <Input.TextArea
                                value={form.criteria?.[ind.code]?.[band] ?? ''}
                                disabled={readOnly}
                                autoSize={{ minRows: 2, maxRows: 6 }}
                                onChange={(e) => updateCriterion(ind.code, band, e.target.value)}
                                placeholder="这一档的评分标准"
                              />
                            </div>
                          );
                        })}
                      </div>
                    ),
                  },
                ];
              });

              return (
                <div className="group-card" key={g.code}>
                  <div className="group-head">
                    <span className="code-chip">{g.code}</span>
                    <span className="group-name">{g.name}</span>
                    {groupErr && <Pill tone="bad">有错误</Pill>}
                    <div
                      className={`group-sum ${sum !== g.full ? 'bad' : ''}`}
                      style={{ marginLeft: 'auto' }}
                    >
                      <span>分项合计 {sum} / 满分</span>
                      <InputNumber
                        size="small"
                        min={0}
                        value={g.full}
                        disabled={readOnly}
                        style={{ width: 76 }}
                        onChange={(v) => updateGroupFull(g.code, numOrZero(v))}
                      />
                    </div>
                  </div>
                  <Collapse
                    ghost
                    className="ind-collapse"
                    items={items}
                    activeKey={openKeys.filter((k) => g.members.includes(k))}
                    onChange={(keys) => {
                      const arr = Array.isArray(keys) ? keys : [keys];
                      setOpenKeys((prev) => [
                        ...prev.filter((k) => !g.members.includes(k)),
                        ...arr.map(String),
                      ]);
                    }}
                  />
                </div>
              );
            })}
          </div>

          {/* 检查项 */}
          <div className="card card-pad section-gap">
            <div className="card-title" style={{ marginBottom: 14 }}>
              自动核对
              <span className="count">
                已开启 {enabledCount} / 共 {form.checks.length} 项
              </span>
              <span className="card-hint" style={{ marginLeft: 8, fontWeight: 400 }}>
                关闭后原来的设置会保留，随时可以重新打开；关闭的项目不再参与自动核对
              </span>
            </div>

            {form.checks.length === 0 && (
              <div className="form-hint" style={{ marginTop: 0 }}>
                还没有自动核对项，可以从下方添加。
              </div>
            )}

            <div className="check-inv">
              {form.checks.map((c, index) => {
                const on = c.enabled !== false;
                return (
                  <div className={`check-row ${on ? '' : 'off'}`} key={`${c.id}-${index}`}>
                    <Switch
                      size="small"
                      checked={on}
                      disabled={readOnly}
                      onChange={(v) => toggleCheck(index, v)}
                    />
                    <div className="check-main">
                      <div className="check-title">{c.desc || c.id}</div>
                      <div className="check-sub">
                        {checkParamText(c)}
                        {c.feeds?.length ? ` · 对应指标 ${c.feeds.join('、')}` : ''}
                        {!on ? ' · 已关闭（设置保留）' : ''}
                      </div>
                    </div>
                    <Pill tone={on ? 'ok' : 'neutral'}>{on ? '已开启' : '已关闭'}</Pill>
                  </div>
                );
              })}
            </div>

            {availableChecks.length > 0 && (
              <div className="avail-checks">
                <div className="avail-title">可添加的自动核对项</div>
                {availableChecks.map((a) => {
                  const present = form.checks.some((c) => sameCheck(c, a.default_item));
                  return (
                    <div className="avail-row" key={`${a.type}-${a.default_item.id}`}>
                      <div style={{ minWidth: 0 }}>
                        <div className="check-title">
                          {availableCheckLabel(a.type, a.label)}
                        </div>
                        <div className="check-sub">{availableCheckDesc(a.type, a.desc)}</div>
                      </div>
                      <Button
                        size="small"
                        icon={present ? undefined : <PlusOutlined />}
                        disabled={readOnly || present}
                        onClick={() => addCheck(a)}
                      >
                        {present ? '已添加' : '添加'}
                      </Button>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="form-hint">
              系统目前支持自动核对：正文字数、正文字体字号。其他要求由 AI 判卷时结合评分标准判断，
              并在下方单独列出。
            </div>
          </div>

          {/* 未覆盖条款 */}
          <div className="card card-pad section-gap">
            <div className="card-title" style={{ marginBottom: 14 }}>
              暂不能自动核对的要求
              <span className="count">{unmapped.length}</span>
              <span className="card-hint" style={{ marginLeft: 8, fontWeight: 400 }}>
                这些要求不参与自动核对，由 AI 判卷时结合评分标准判断
              </span>
            </div>
            {unmapped.length === 0 ? (
              <div className="form-hint" style={{ marginTop: 0 }}>
                没有需要单独列出的要求。
              </div>
            ) : (
              <div className="unmapped-list">
                {unmapped.map((u, i) => (
                  <div className="unmapped-row" key={`${u.indicator}-${i}`}>
                    <span className="code-chip">{u.indicator}</span>
                    <div style={{ minWidth: 0 }}>
                      <div className="unmapped-rule">{u.rule}</div>
                      <div className="form-hint" style={{ marginTop: 2 }}>
                        {u.reason}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* 右栏 */}
        <aside className="rubric-rail">
          <div className="card card-pad">
            <div className={`validation-box ${validation?.ok ? 'ok' : 'bad'}`}>
              <div className="vtitle">
                {validation
                  ? validation.ok
                    ? status === 'draft'
                      ? '核对无误，可以启用'
                      : '核对无误'
                    : `还需修改 ${validation.errors.length} 处`
                  : '正在核对…'}
              </div>
              {validation && !validation.ok && validation.errors.length > 0 && (
                <ul className="vlist">
                  {validation.errors.map((e) => (
                    <li key={e}>{e}</li>
                  ))}
                </ul>
              )}
              {validation && validation.warnings.length > 0 && (
                <div className="vwarn">
                  <div className="vwarn-title">提示（不影响启用）</div>
                  <ul className="vlist">
                    {validation.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <div
              className={`save-state ${saveError ? 'err' : dirty ? 'dirty' : ''}`}
              style={{ marginTop: 10 }}
            >
              {readOnly
                ? status === 'active'
                  ? '已启用，内容不可修改'
                  : '已停用，不能修改'
                : saveError
                  ? `保存失败：${saveError}`
                  : saving
                    ? '正在保存…'
                    : dirty
                      ? '有修改尚未保存，稍后自动保存…'
                      : lastSavedAt
                        ? `已保存 · ${fmtTime(lastSavedAt)}`
                        : '尚未保存'}
            </div>
            {!readOnly && (
              <div className="form-hint">
                修改后系统会自动保存并重新核对；全部通过后才能启用。
              </div>
            )}
          </div>

          <div className="card card-pad">
            <Tabs
              size="small"
              activeKey={tab}
              onChange={(k) => setTab(k as 'human' | 'pdf')}
              items={[
                {
                  key: 'human',
                  label: '校对稿',
                  children: (
                    <div className="rubric-preview">
                      {humanMd ? (
                        <MarkdownDoc markdown={humanMd} />
                      ) : (
                        <div className="form-hint">暂无预览</div>
                      )}
                    </div>
                  ),
                },
                {
                  key: 'pdf',
                  label: '原 PDF',
                  children: hasSourcePdf ? (
                    isMock ? (
                      <div>
                        <div className="form-hint" style={{ marginTop: 0 }}>
                          演示模式下不显示 PDF 预览；正式环境会在这里显示原始评分细则 PDF。
                        </div>
                        <Tooltip title="演示模式下没有 PDF 文件">
                          <span>
                            <Button size="small" disabled>
                              在新窗口打开原 PDF
                            </Button>
                          </span>
                        </Tooltip>
                      </div>
                    ) : (
                      <div>
                        <iframe
                          title="评分细则原始 PDF"
                          className="rubric-pdf-frame"
                          src={fileUrl(`/rubrics/${rid}/source.pdf`)}
                        />
                        <div style={{ marginTop: 8 }}>
                          <a
                            href={fileUrl(`/rubrics/${rid}/source.pdf`)}
                            target="_blank"
                            rel="noreferrer"
                            className="small"
                          >
                            在新窗口打开原 PDF
                          </a>
                        </div>
                      </div>
                    )
                  ) : (
                    <div className="form-hint" style={{ marginTop: 0 }}>
                      这是系统自带的评分细则，没有上传的原始 PDF。
                    </div>
                  ),
                },
              ]}
            />
          </div>
        </aside>
      </div>

      {status === 'draft' && (
        <div className="confirm-bar rubric-confirm-bar">
          <div className="summary">
            {form.structure.groups.length} 个一级指标 · {form.structure.indicators.length} 个二级指标
            · 总分 <b>{form.total}</b>
            <div className="faint small">
              {!validation?.ok
                ? '处理完所有需要修改的项目后才能启用。'
                : dirty || saving
                  ? '正在保存修改，保存完成后才能启用。'
                  : saveError
                    ? '上次保存失败，请先保存成功。'
                    : '启用后内容不可修改，新建批次时即可选用。'}
            </div>
          </div>
          <div style={{ marginLeft: 'auto', display: 'flex', gap: 10, alignItems: 'center' }}>
            {dirty && !saving && (
              <Button size="large" onClick={() => void saveNow()}>
                保存
              </Button>
            )}
            <Tooltip
              title={
                !validation?.ok
                  ? '还有内容需要修改'
                  : dirty || saving
                    ? '修改正在保存'
                    : saveError
                      ? '上次保存失败'
                      : undefined
              }
            >
              <span>
                <Button
                  type="primary"
                  size="large"
                  icon={<CheckOutlined />}
                  loading={confirming}
                  disabled={!canConfirm}
                  onClick={() => void handleConfirm()}
                >
                  确认启用
                </Button>
              </span>
            </Tooltip>
          </div>
        </div>
      )}
    </>
  );
}
