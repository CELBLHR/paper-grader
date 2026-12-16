import { useEffect, useRef, useState } from 'react';
import type { TextareaHTMLAttributes } from 'react';
import { Link, useBlocker, useNavigate, useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Alert, App as AntApp, Button, Modal, Tooltip } from 'antd';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  DownOutlined,
  DownloadOutlined,
  EditOutlined,
  ExportOutlined,
  FileExcelOutlined,
  FileSearchOutlined,
  LeftOutlined,
  RightOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import type {
  Team,
  TeamReport,
  TeamReportItem,
  TeamReportUpdate,
} from '../types';
import { api, ApiError, fileUrl, getSource } from '../api';
import { fmtDate, fmtScore, fmtSecs } from '../lib/format';
import {
  ABNORMAL_STATUS,
  fontMeta,
  hasScore,
  teamStatusMeta,
  verifyMeta,
  type Tone,
} from '../lib/status';
import { Pill } from '../components/Pill';
import { EmptyState } from '../components/EmptyState';

const SECTION_KEYS = ['3', '4', '5', '6', '7'] as const;
type SectionKey = (typeof SECTION_KEYS)[number];

const SECTION_NUM: Record<SectionKey, string> = {
  '3': '三',
  '4': '四',
  '5': '五',
  '6': '六',
  '7': '七',
};

const SECTION_FALLBACK: Record<SectionKey, string> = {
  '3': '主要优点',
  '4': '主要问题',
  '5': '问题分析',
  '6': '改进建议',
  '7': '总体评价',
};

const TOC_IDS = ['sec-1', 'sec-2', 'sec-3', 'sec-4', 'sec-5', 'sec-6', 'sec-7'];

const TEXT_FIELDS = ['evidence', 'deduction', 'advice'] as const;
type TextField = (typeof TEXT_FIELDS)[number];
const FIELD_NAMES: Record<TextField, string> = {
  evidence: '核心依据',
  deduction: '主要扣分点',
  advice: '改进建议',
};

const MAX_ITEM_TEXT = 150;
const MAX_SECTION_TEXT = 1500;
const MAX_REVIEWER = 50;
const MAX_NOTE = 200;

interface Draft {
  items: TeamReportItem[];
  sections: Record<SectionKey, string>;
  reviewer: string;
  note: string;
}

interface PopoverState {
  code: string;
  field: TextField;
  left: number;
  top: number;
  initial: string;
}

function cleanText(value: string | null | undefined): string {
  if (!value) return '';
  return value
    .split(/\r?\n/)
    .filter((line) => !/^\s*META\|/.test(line))
    .join('\n')
    .trim();
}

function charCount(value: string): number {
  return Array.from(value).length;
}

function errorDetail(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return '保存失败，请稍后再试';
}

function makeDraft(data: TeamReport): Draft {
  const sections = Object.fromEntries(
    SECTION_KEYS.map((key) => [key, cleanText(data.report?.sections?.[key]?.text)]),
  ) as Record<SectionKey, string>;
  return {
    items: (data.report?.items ?? []).map((item) => ({
      ...item,
      bands: { ...item.bands },
    })),
    sections,
    reviewer: data.manual?.reviewer ?? '',
    note: data.manual?.note ?? '',
  };
}

function calcTotal(items: TeamReportItem[]): number {
  return items.reduce((sum, item) => sum + (Number(item.score) || 0), 0);
}

function bandRangeText(item: TeamReportItem, rubricBands: string[]): string {
  const keys = rubricBands.length ? rubricBands : Object.keys(item.bands);
  return keys
    .map((band) => {
      const range = item.bands[band];
      if (!range) return band;
      return `${band} ${range[0]}${range[1] !== range[0] ? `–${range[1]}` : ''}`;
    })
    .join(' · ');
}

/**
 * 文字输入自动增高。
 * 删除时先回到 auto 再量 scrollHeight，避免高度只增不减。
 */
function AutoGrowTextarea({
  value,
  maxHeight,
  ...rest
}: TextareaHTMLAttributes<HTMLTextAreaElement> & { maxHeight?: number }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    const full = el.scrollHeight;
    const next = typeof maxHeight === 'number' ? Math.min(full, maxHeight) : full;
    el.style.height = `${next}px`;
    el.style.overflowY =
      typeof maxHeight === 'number' && full > maxHeight ? 'auto' : 'hidden';
  }, [value, maxHeight]);
  return <textarea ref={ref} value={value} {...rest} />;
}

function InlineMarkdown({ text }: { text: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        p: ({ children }) => <>{children}</>,
        a: ({ href, children }) => (
          <a href={href} target="_blank" rel="noreferrer">
            {children}
          </a>
        ),
      }}
    >
      {text}
    </ReactMarkdown>
  );
}

function railDotClass(team: Team): string {
  if (team.reviewed) return 'dot-reviewed';
  if (ABNORMAL_STATUS.has(team.status)) return 'dot-warn';
  return 'dot-ok';
}

export function ReportPage({ reviewMode = false }: { reviewMode?: boolean }) {
  const { bid = '', code = '' } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const inReview = Boolean(reviewMode);

  const reportQ = useQuery({
    queryKey: ['report', bid, code],
    queryFn: () => api.getTeamReport(bid, code),
  });
  const teamsQ = useQuery({
    queryKey: ['teams', bid],
    queryFn: () => api.listTeams(bid),
  });
  const batchQ = useQuery({
    queryKey: ['batch', bid],
    queryFn: () => api.getBatch(bid),
  });

  const data = reportQ.data;
  const team = data?.team ?? null;
  const report = data?.report ?? null;
  const rubric = data?.rubric ?? null;
  const ai = data?.ai ?? null;
  const manual = data?.manual ?? null;
  const teams = teamsQ.data ?? [];

  const [draft, setDraft] = useState<Draft | null>(null);
  const [baseDraft, setBaseDraft] = useState<Draft | null>(null);
  const [sec1Editing, setSec1Editing] = useState(false);
  const [editingSection, setEditingSection] = useState<SectionKey | null>(null);
  const [editingBase, setEditingBase] = useState('');
  const [showAiSection, setShowAiSection] = useState(false);
  const [popover, setPopover] = useState<PopoverState | null>(null);
  const [showAiPop, setShowAiPop] = useState(false);
  const [focusedScore, setFocusedScore] = useState<string | null>(null);
  const [railCollapsed, setRailCollapsed] = useState<boolean>(() => window.innerWidth < 1340);
  const [railFilter, setRailFilter] = useState<'all' | 'warn' | 'reviewed'>('all');
  const [railSearch, setRailSearch] = useState('');
  const [activeSection, setActiveSection] = useState('sec-1');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const [reviewInfoOpen, setReviewInfoOpen] = useState(false);

  const draftKeyRef = useRef('');
  const railTouchedRef = useRef(false);
  const allowLeaveRef = useRef(false);
  const docCardRef = useRef<HTMLDivElement>(null);

  const expectedDraftKey = `${bid}/${code}/${manual?.at ?? 'ai'}/${report?.total ?? ''}`;
  const dirty = Boolean(
    inReview &&
      draft &&
      baseDraft &&
      JSON.stringify(draft) !== JSON.stringify(baseDraft),
  );

  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      inReview &&
      dirty &&
      !allowLeaveRef.current &&
      (currentLocation.pathname !== nextLocation.pathname ||
        currentLocation.search !== nextLocation.search),
  );

  // 进入复核态时从当前报告生成草稿；退出后清空。data 的缓存刷新不会重置正在编辑的草稿。
  useEffect(() => {
    if (!inReview) {
      draftKeyRef.current = '';
      setDraft(null);
      setBaseDraft(null);
      setSec1Editing(false);
      setEditingSection(null);
      setEditingBase('');
      setShowAiSection(false);
      setPopover(null);
      setShowAiPop(false);
      setFocusedScore(null);
      setSaveError('');
      setReviewInfoOpen(false);
      return;
    }
    if (!data?.report || !data?.rubric) return;
    if (draftKeyRef.current === expectedDraftKey) return;
    const next = makeDraft(data);
    draftKeyRef.current = expectedDraftKey;
    setDraft(next);
    setBaseDraft(structuredClone(next));
    setSec1Editing(false);
    setEditingSection(null);
    setEditingBase('');
    setShowAiSection(false);
    setPopover(null);
    setShowAiPop(false);
    setFocusedScore(null);
    setSaveError('');
    setReviewInfoOpen(false);
  }, [inReview, data, expectedDraftKey]);

  // 由“保存并离开 / 恢复 AI 后离开”主动导航时临时放行守卫。
  useEffect(() => {
    allowLeaveRef.current = false;
  }, [bid, code, inReview]);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  // 队伍栏默认在窄屏（<1340px）或仅 1 队时折叠；用户手动开合后不再自动改变。
  useEffect(() => {
    if (railTouchedRef.current || !teamsQ.data) return;
    setRailCollapsed(window.innerWidth < 1340 || teamsQ.data.length <= 1);
  }, [teamsQ.data]);

  useEffect(() => {
    const onResize = () => {
      if (railTouchedRef.current || !teamsQ.data) return;
      setRailCollapsed(window.innerWidth < 1340 || teamsQ.data.length <= 1);
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [teamsQ.data]);

  // 目录 ScrollSpy（HashRouter 下不能用 #section 链接，避免改掉路由 hash）
  useEffect(() => {
    const onScroll = () => {
      let current = 'sec-1';
      for (const id of TOC_IDS) {
        const el = document.getElementById(id);
        if (el && el.getBoundingClientRect().top <= 130) current = id;
      }
      setActiveSection(current);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  // 点浮层外侧或另一块可编辑单元格时关闭浮层；草稿内容在输入时已实时写入。
  useEffect(() => {
    if (!popover) return;
    const onDocClick = (e: MouseEvent) => {
      const target = e.target as Element | null;
      if (!target) return;
      if (target.closest('.cell-popover')) return;
      if (target.closest('.editable-text-cell')) return;
      setPopover(null);
      setShowAiPop(false);
    };
    document.addEventListener('click', onDocClick);
    return () => document.removeEventListener('click', onDocClick);
  }, [popover]);

  const loading =
    reportQ.isLoading ||
    (inReview &&
      Boolean(data?.report && data?.rubric) &&
      (!draft || draftKeyRef.current !== expectedDraftKey));

  if (loading) {
    return (
      <div className="report-shell">
        <div className="report-main-wrap">
          <div className="report-inner">
            <div className="card">
              <div className="report-state">正在读取评分报告…</div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (reportQ.isError || !data || !team || !report || !rubric) {
    const detail = reportQ.isError ? errorDetail(reportQ.error) : '';
    return (
      <div className="report-shell">
        <div className="report-main-wrap">
          <div className="report-inner">
            <div className="breadcrumb">
              <Link to="/">批次</Link>
              <span className="sep">/</span>
              <Link to={`/batches/${bid}`}>{batchQ.data?.name || bid}</Link>
            </div>
            <div className="card">
              <EmptyState
                icon={<FileSearchOutlined />}
                title={reportQ.isError ? '读取报告失败' : '这篇报告还没有结构化结果'}
                desc={
                  detail ||
                  '队伍还没有评分报告，或服务端返回的结构数据不完整。请回到队列查看状态。'
                }
                action={
                  <Link to={`/batches/${bid}`}>
                    <Button type="primary">回到队列看板</Button>
                  </Link>
                }
              />
            </div>
          </div>
        </div>
      </div>
    );
  }

  const workingDraft = inReview ? draft : null;
  const viewItems = workingDraft ? workingDraft.items : report.items;
  const viewSections = workingDraft
    ? workingDraft.sections
    : (Object.fromEntries(
        SECTION_KEYS.map((key) => [key, cleanText(report.sections?.[key]?.text)]),
      ) as Record<SectionKey, string>);

  const currentTotal = workingDraft ? calcTotal(viewItems) : report.total;
  const aiTotal = ai?.total ?? team.ai_total ?? null;
  const totalDiff = aiTotal !== null ? currentTotal - aiTotal : 0;

  const aiItems = ai?.items ?? {};
  const aiSectionText = (key: SectionKey): string | undefined => {
    const text = ai?.sections?.[key]?.text;
    return text === undefined ? undefined : cleanText(text);
  };

  const itemChanged = (item: TeamReportItem): boolean => {
    const orig = aiItems[item.code];
    if (!orig) return false;
    return (
      item.score !== orig.score ||
      item.band !== orig.band ||
      item.evidence !== orig.evidence ||
      item.deduction !== orig.deduction ||
      item.advice !== orig.advice
    );
  };
  const itemChangedCount = viewItems.filter(itemChanged).length;
  const sectionChanged = (key: SectionKey): boolean => {
    const orig = aiSectionText(key);
    return orig !== undefined && orig !== viewSections[key];
  };
  const sectionChangedKeys = SECTION_KEYS.filter(sectionChanged);
  const scoreOrBandChanged = viewItems.some((item) => {
    const orig = aiItems[item.code];
    return Boolean(orig && (item.score !== orig.score || item.band !== orig.band));
  });

  const modifiedSections = new Set<string>();
  if (itemChangedCount > 0) modifiedSections.add('sec-1');
  if (scoreOrBandChanged) modifiedSections.add('sec-2');
  for (const key of sectionChangedKeys) modifiedSections.add(`sec-${key}`);

  const changedSummaryParts: string[] = [];
  if (itemChangedCount > 0) changedSummaryParts.push(`${itemChangedCount} 项指标`);
  if (sectionChangedKeys.length > 0) changedSummaryParts.push(`${sectionChangedKeys.length} 节正文`);
  const changedSummary = changedSummaryParts.join('、');

  const tocItems = [
    { id: 'sec-1', label: '一、二级指标评分明细表' },
    { id: 'sec-2', label: '二、分数汇总' },
    ...SECTION_KEYS.map((key) => ({
      id: `sec-${key}`,
      label: `${SECTION_NUM[key]}、${report.sections?.[key]?.title || SECTION_FALLBACK[key]}`,
    })),
  ];

  const statusMeta: { label: string; tone: Tone } = inReview
    ? { label: '原地复核中', tone: 'run' }
    : manual
      ? { label: '已人工复核', tone: 'run' }
      : teamStatusMeta(team.status);

  const subtitle = inReview
    ? '保留原报告纸面 · 按需点击章节旁的「编辑」，全部改完在右侧栏统一保存'
    : manual
      ? `人工复核${manual.reviewer ? `：${manual.reviewer}` : ''} · ${fmtDate(
          manual.at,
        )} · AI 原判 ${fmtScore(aiTotal)} 分始终保留`
      : '评分报告在线预览 · 点击「人工复核」可在当前报告纸面上按章节原地修改';

  const reviewInfoSummary = (() => {
    const reviewer = workingDraft?.reviewer.trim() ?? '';
    const hasNote = Boolean(workingDraft?.note.trim());
    if (!reviewer && !hasNote) return '填写复核人 / 说明';
    return [reviewer, hasNote ? '已填说明' : ''].filter(Boolean).join(' · ');
  })();

  const bandOptions = rubric.bands.length
    ? rubric.bands
    : Array.from(new Set(viewItems.flatMap((item) => Object.keys(item.bands))));

  const groupRows = rubric.groups.map((group) => {
    const groupItems = viewItems.filter((item) => group.members.includes(item.code));
    const current = calcTotal(groupItems);
    const orig = group.members.reduce(
      (sum, member) => sum + (Number(aiItems[member]?.score) || 0),
      0,
    );
    const hasAi = group.members.some((member) => Boolean(aiItems[member]));
    return { group, current, diff: hasAi ? current - orig : 0 };
  });
  const anyDimensionDiff =
    totalDiff !== 0 || groupRows.some((row) => row.diff !== 0);

  // 左栏队伍列表 + 折叠状态下的上一队 / 下一队
  const railTeams = teams
    .slice()
    .sort((a, b) => a.code.localeCompare(b.code))
    .filter((t) => {
      if (railFilter === 'warn' && !ABNORMAL_STATUS.has(t.status)) return false;
      if (railFilter === 'reviewed' && !t.reviewed) return false;
      const kw = railSearch.trim().toLowerCase();
      if (!kw) return true;
      return t.code.toLowerCase().includes(kw) || (t.school ?? '').toLowerCase().includes(kw);
    });
  const allSortedTeams = teams.slice().sort((a, b) => a.code.localeCompare(b.code));
  const navTeams = railTeams.some((t) => t.code === code) ? railTeams : allSortedTeams;
  const navIndex = navTeams.findIndex((t) => t.code === code);
  const prevTeam = navIndex > 0 ? navTeams[navIndex - 1] : null;
  const nextTeam = navIndex >= 0 ? navTeams[navIndex + 1] ?? null : null;
  const navLabel =
    navIndex >= 0 ? `${navIndex + 1}/${navTeams.length}` : `—/${navTeams.length}`;

  const railCounts = {
    all: teams.length,
    warn: teams.filter((t) => ABNORMAL_STATUS.has(t.status)).length,
    reviewed: teams.filter((t) => t.reviewed).length,
  };

  const railScore = (t: Team): string => {
    if (inReview && workingDraft && t.code === code) return fmtScore(calcTotal(workingDraft.items));
    return hasScore(t) ? fmtScore(t.total) : '—';
  };

  // ---- 草稿修改 ----
  const updateItem = (itemCode: string, patch: Partial<TeamReportItem>) => {
    setDraft((current) =>
      current
        ? {
            ...current,
            items: current.items.map((item) =>
              item.code === itemCode ? { ...item, ...patch } : item,
            ),
          }
        : current,
    );
  };

  const updateSection = (key: SectionKey, value: string) => {
    setDraft((current) =>
      current ? { ...current, sections: { ...current.sections, [key]: value } } : current,
    );
  };

  const openPopover = (
    itemCode: string,
    field: TextField,
    initial: string,
    e: React.MouseEvent<HTMLTableCellElement>,
  ) => {
    const cardEl = docCardRef.current;
    if (!cardEl) return;
    const cardRect = cardEl.getBoundingClientRect();
    const tdRect = e.currentTarget.getBoundingClientRect();
    const popW = Math.min(392, cardRect.width - 24);
    let left = tdRect.left - cardRect.left - 10;
    if (left + popW > cardRect.width - 12) left = cardRect.width - popW - 12;
    if (left < 12) left = 12;
    const top = tdRect.top - cardRect.top - 8;
    setPopover({ code: itemCode, field, left, top, initial });
    setShowAiPop(false);
    setFocusedScore(null);
  };

  const closePopover = () => {
    setPopover(null);
    setShowAiPop(false);
  };

  const cancelPopover = () => {
    if (popover) updateItem(popover.code, { [popover.field]: popover.initial });
    closePopover();
  };

  const restoreAiField = () => {
    if (!popover) return;
    const orig = aiItems[popover.code];
    if (!orig) return;
    updateItem(popover.code, { [popover.field]: orig[popover.field] });
  };

  const toggleSec1Editing = () => {
    if (!inReview) return;
    if (sec1Editing) {
      closePopover();
      setSec1Editing(false);
    } else {
      if (editingSection) {
        setEditingSection(null);
        setShowAiSection(false);
      }
      setSec1Editing(true);
    }
  };

  const openSectionEditor = (key: SectionKey) => {
    if (!inReview || !draft || editingSection === key) return;
    closePopover();
    setSec1Editing(false);
    setEditingSection(key);
    setEditingBase(draft.sections[key]);
    setShowAiSection(false);
  };

  const completeSectionEditor = () => {
    setEditingSection(null);
    setShowAiSection(false);
  };

  const cancelSectionEditor = () => {
    if (editingSection) updateSection(editingSection, editingBase);
    setEditingSection(null);
    setShowAiSection(false);
  };

  const restoreSectionToAi = () => {
    if (!editingSection) return;
    const orig = aiSectionText(editingSection);
    if (orig === undefined) return;
    updateSection(editingSection, orig);
    setShowAiSection(true);
  };

  const saveReview = async (mode: 'preview' | 'proceed' = 'preview') => {
    if (!draft || saving) return;
    setSaving(true);
    setSaveError('');
    try {
      const payload: TeamReportUpdate = {
        reviewer: draft.reviewer,
        note: draft.note,
        items: draft.items.map((item) => ({
          code: item.code,
          score: item.score,
          band: item.band,
          evidence: item.evidence,
          deduction: item.deduction,
          advice: item.advice,
        })),
        sections: Object.fromEntries(
          SECTION_KEYS.map((key) => [key, draft.sections[key]]),
        ),
      };
      const res = await api.updateTeamReport(bid, code, payload);
      qc.setQueryData(['report', bid, code], res);
      void qc.invalidateQueries({ queryKey: ['teams', bid] });
      void qc.invalidateQueries({ queryKey: ['batch', bid] });
      message.success('已保存人工复核');
      closePopover();
      setEditingSection(null);
      setShowAiSection(false);
      setSec1Editing(false);
      allowLeaveRef.current = true;
      if (mode === 'proceed' && blocker.state === 'blocked') blocker.proceed();
      else navigate(`/batches/${bid}/teams/${code}`, { replace: true });
    } catch (e) {
      const detail = errorDetail(e);
      setSaveError(detail);
      message.error(detail);
      if (mode === 'proceed' && blocker.state === 'blocked') blocker.reset();
    } finally {
      setSaving(false);
    }
  };

  const restoreAllToAi = () => {
    modal.confirm({
      title: '恢复 AI 原判',
      content:
        '将丢弃当前复核草稿，并清除已保存的人工复核，恢复 AI 原判并重新生成报告。此操作不能撤销。',
      okText: '恢复 AI 原判',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: async () => {
        if (saving) return;
        setSaving(true);
        setSaveError('');
        try {
          const res = await api.resetTeamReport(bid, code);
          qc.setQueryData(['report', bid, code], res);
          void qc.invalidateQueries({ queryKey: ['teams', bid] });
          void qc.invalidateQueries({ queryKey: ['batch', bid] });
          message.success('已恢复 AI 原判');
          allowLeaveRef.current = true;
          navigate(`/batches/${bid}/teams/${code}`, { replace: true });
        } catch (e) {
          const detail = errorDetail(e);
          setSaveError(detail);
          message.error(detail);
        } finally {
          setSaving(false);
        }
      },
    });
  };

  const enterReview = () => navigate(`/batches/${bid}/teams/${code}/review`);
  const exitReview = () => navigate(`/batches/${bid}/teams/${code}`);
  const switchTeam = (t: Team | null) => {
    if (!t || t.code === code) return;
    navigate(`/batches/${bid}/teams/${t.code}`);
  };

  const openRail = () => {
    railTouchedRef.current = true;
    setRailCollapsed(false);
  };
  const collapseRail = () => {
    railTouchedRef.current = true;
    setRailCollapsed(true);
  };

  const scrollToSection = (id: string) => {
    const el = document.getElementById(id);
    if (!el) return;
    setActiveSection(id);
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const openPdf = (dl: boolean) => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会返回这篇报告的 PDF');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/teams/${bid}/${code}/report.pdf${dl ? '?dl=1' : ''}`);
    if (!dl) {
      a.target = '_blank';
      a.rel = 'noreferrer';
    }
    a.click();
  };

  const exportBatchXlsx = () => {
    if (getSource() === 'mock') {
      message.info('演示模式：正式环境会导出本批汇总表');
      return;
    }
    const a = document.createElement('a');
    a.href = fileUrl(`/batches/${bid}/export.xlsx`);
    a.click();
  };

  const vm = team.verify ? verifyMeta(team.verify) : null;
  const fm = team.font_status ? fontMeta(team.font_status) : null;

  const renderSection1 = () => {
    const canEdit = inReview && sec1Editing;
    return (
      <section className="doc-section" id="sec-1">
        <div className="doc-sec-head">
          <div className="doc-sec-title-wrap">
            <h2>一、二级指标评分明细表</h2>
            {itemChangedCount > 0 && (
              <span className="sec-mod-tag">已改 {itemChangedCount} 项</span>
            )}
          </div>
          {inReview && (
            <button
              type="button"
              className={`sec-edit-btn${sec1Editing ? ' active-done' : ''}`}
              onClick={toggleSec1Editing}
              disabled={saving}
            >
              {sec1Editing ? (
                '完成本节编辑'
              ) : (
                <>
                  <EditOutlined /> 编辑
                </>
              )}
            </button>
          )}
        </div>
        <div className="doc-table-wrap">
          <table className="doc-table">
            <colgroup>
              <col style={{ width: 116 }} />
              <col style={{ width: 48 }} />
              <col style={{ width: 62 }} />
              <col style={{ width: 60 }} />
            </colgroup>
            <thead>
              <tr>
                <th>二级指标</th>
                <th className="num">满分</th>
                <th className="num">得分</th>
                <th className="num">档位</th>
                <th>核心依据</th>
                <th>主要扣分点</th>
                <th>改进建议</th>
              </tr>
            </thead>
            <tbody>
              {viewItems.map((item) => {
                const orig = aiItems[item.code];
                const scoreChanged = Boolean(orig && item.score !== orig.score);
                const bandChanged = Boolean(orig && item.band !== orig.band);
                const rangeTip = orig
                  ? `${bandRangeText(item, rubric.bands)} · AI 原分 ${orig.score}（${orig.band}）`
                  : bandRangeText(item, rubric.bands);
                return (
                  <tr key={item.code}>
                    <td>
                      <span className="mono">{item.code}</span> {item.name}
                    </td>
                    <td className="num mono">{item.full}</td>
                    <td className="num">
                      {canEdit ? (
                        <>
                          <input
                            className={`inline-score-input${scoreChanged ? ' changed' : ''}`}
                            type="number"
                            step="1"
                            value={item.score}
                            aria-label={`${item.code} 得分`}
                            onFocus={(e) => {
                              setFocusedScore(item.code);
                              e.currentTarget.select();
                            }}
                            onBlur={() => setFocusedScore((current) => (current === item.code ? null : current))}
                            onChange={(e) => {
                              const num = e.target.value === '' ? 0 : Number(e.target.value);
                              if (!Number.isNaN(num)) updateItem(item.code, { score: num });
                            }}
                          />
                          {focusedScore === item.code && (
                            <span className="score-range-tooltip">{rangeTip}</span>
                          )}
                          {scoreChanged && orig && (
                            <span className="orig-hint">AI 原分 {orig.score}</span>
                          )}
                        </>
                      ) : (
                        <>
                          <span className={`mono${scoreChanged ? ' score-changed-val' : ''}`}>
                            {item.score}
                          </span>
                          {scoreChanged && orig && (
                            <span className="orig-hint">AI 原分 {orig.score}</span>
                          )}
                        </>
                      )}
                    </td>
                    <td className="num">
                      {canEdit ? (
                        <select
                          className={`inline-grade-select${bandChanged ? ' changed' : ''}`}
                          value={item.band}
                          aria-label={`${item.code} 档位`}
                          onChange={(e) => updateItem(item.code, { band: e.target.value })}
                        >
                          {bandOptions.map((band) => (
                            <option key={band} value={band}>
                              {band}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className={bandChanged ? 'score-changed-val' : undefined}>
                          {item.band}
                        </span>
                      )}
                    </td>
                    {TEXT_FIELDS.map((field) => {
                      const text = item[field];
                      const changed = Boolean(orig && text !== orig[field]);
                      const targeted =
                        popover?.code === item.code && popover.field === field;
                      return (
                        <td
                          key={field}
                          className={`${canEdit ? 'editable-text-cell' : ''}${targeted ? ' pop-target' : ''}`}
                          onClick={
                            canEdit
                              ? (e) => openPopover(item.code, field, text, e)
                              : undefined
                          }
                        >
                          {changed && <span className="cell-mod-dot" />}
                          {text ? (
                            <InlineMarkdown text={text} />
                          ) : canEdit ? (
                            <span className="faint">点击编辑…</span>
                          ) : (
                            '—'
                          )}
                          {canEdit && (
                            <span className={`cell-pencil${changed ? ' changed' : ''}`}>
                              <EditOutlined />
                            </span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    );
  };

  const renderSection2 = () => (
    <section className="doc-section" id="sec-2">
      <div className="doc-sec-head">
        <div className="doc-sec-title-wrap">
          <h2>二、分数汇总</h2>
          {anyDimensionDiff && (
            <span className="sec-mod-tag">随第一节实时重算</span>
          )}
        </div>
      </div>
      <table className="summary-table">
        <thead>
          <tr>
            <th>一级指标</th>
            <th className="num">满分</th>
            <th className="num">得分</th>
          </tr>
        </thead>
        <tbody>
          {groupRows.map(({ group, current, diff }) => (
            <tr key={group.code}>
              <td>
                {group.name}
              </td>
              <td className="num mono">{fmtScore(group.full)}</td>
              <td className="num mono">
                <span className={diff !== 0 ? 'score-changed-val' : undefined}>
                  {fmtScore(current)}
                </span>
                {diff !== 0 && (
                  <span className="delta-chip">
                    {diff > 0 ? '+' : ''}
                    {fmtScore(diff)}
                  </span>
                )}
              </td>
            </tr>
          ))}
          <tr className="total-row">
            <td>总分</td>
            <td className="num mono">{fmtScore(rubric.total)}</td>
            <td className="num mono">
              <span className={totalDiff !== 0 ? 'score-changed-val' : undefined}>
                {fmtScore(currentTotal)}
              </span>
              {totalDiff !== 0 && (
                <span className="delta-chip">
                  {totalDiff > 0 ? '+' : ''}
                  {fmtScore(totalDiff)}
                </span>
              )}
            </td>
          </tr>
        </tbody>
      </table>
    </section>
  );

  const renderTextSections = () =>
    SECTION_KEYS.map((key) => {
      const title = report.sections?.[key]?.title || SECTION_FALLBACK[key];
      const changed = sectionChanged(key);
      const editing = inReview && editingSection === key;
      const aiText = aiSectionText(key);
      const value = viewSections[key];
      return (
        <section className="doc-section" id={`sec-${key}`} key={key}>
          <div className="doc-sec-head">
            <div className="doc-sec-title-wrap">
              <h2>
                {SECTION_NUM[key]}、{title}
              </h2>
              {changed && <span className="sec-mod-tag">已修改</span>}
            </div>
            {inReview && !editing && (
              <button
                type="button"
                className="sec-edit-btn"
                onClick={() => openSectionEditor(key)}
              >
                <EditOutlined /> 编辑
              </button>
            )}
          </div>

          {editing ? (
            <div className="prose-editor-wrap">
              <AutoGrowTextarea
                className="prose-textarea"
                value={value}
                maxLength={MAX_SECTION_TEXT}
                autoFocus
                aria-label={`${title} 正文`}
                onChange={(e) => updateSection(key, e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') {
                    e.preventDefault();
                    cancelSectionEditor();
                  } else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                    e.preventDefault();
                    completeSectionEditor();
                  }
                }}
              />
              <div className="ai-diff-box" style={{ display: showAiSection ? 'block' : 'none' }}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    gap: 8,
                    marginBottom: 4,
                  }}
                >
                  <strong>AI 原判内容</strong>
                  {aiText !== undefined && (
                    <button type="button" className="link-btn primary" onClick={restoreSectionToAi}>
                      一键还原
                    </button>
                  )}
                </div>
                {aiText ?? '暂无 AI 原文'}
              </div>
              <div className="prose-editor-bar">
                <span>
                  {charCount(value)}/{MAX_SECTION_TEXT}
                  {key === '7' && (
                    <span className="small faint" style={{ marginLeft: 8 }}>
                      底层 META 标记已自动隐藏
                    </span>
                  )}
                </span>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => setShowAiSection((v) => !v)}
                  >
                    {showAiSection ? '收起 AI 原文' : '对照 AI 原文'}
                  </button>
                  {aiText !== undefined && (
                    <button
                      type="button"
                      className="link-btn primary"
                      onClick={restoreSectionToAi}
                    >
                      还原为 AI 原文
                    </button>
                  )}
                  <Button size="small" onClick={cancelSectionEditor}>
                    取消
                  </Button>
                  <Button size="small" type="primary" onClick={completeSectionEditor}>
                    完成本节
                  </Button>
                </span>
              </div>
            </div>
          ) : (
            <div
              className={`doc-prose doc-prose-rendered${inReview ? ' doc-prose-editable' : ''}`}
              onClick={inReview ? () => openSectionEditor(key) : undefined}
            >
              {value ? (
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    a: ({ href, children }) => (
                      <a href={href} target="_blank" rel="noreferrer">
                        {children}
                      </a>
                    ),
                  }}
                >
                  {value}
                </ReactMarkdown>
              ) : (
                <span className="faint">（本节暂无文字）</span>
              )}
            </div>
          )}
        </section>
      );
    });

  const popoverItem =
    popover && draft ? draft.items.find((item) => item.code === popover.code) : null;
  const popoverOrig = popover ? aiItems[popover.code] : null;

  return (
    <>
      <div className="report-shell">
        {!railCollapsed && (
          <aside className="team-rail" aria-label="本批次队伍">
            <div className="team-rail-head">
              <div className="team-rail-title">
                本批次队伍
                <span className="team-rail-count">{teams.length}</span>
              </div>
              <button
                type="button"
                className="icon-btn"
                aria-label="收起队伍栏"
                title="收起队伍栏"
                onClick={collapseRail}
              >
                <LeftOutlined />
              </button>
            </div>

            <div className="team-rail-filters">
              <input
                className="mini-search"
                value={railSearch}
                onChange={(e) => setRailSearch(e.target.value)}
                placeholder="搜队号或学校"
                aria-label="搜索本批次队伍"
              />
              <div className="filter-pills" role="tablist" aria-label="队伍筛选">
                {(
                  [
                    ['all', `全部 ${railCounts.all}`],
                    ['warn', `需人工 ${railCounts.warn}`],
                    ['reviewed', `已复核 ${railCounts.reviewed}`],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    className={`filter-pill${railFilter === value ? ' active' : ''}`}
                    onClick={() => setRailFilter(value)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <div className="team-list">
              {teamsQ.isLoading ? (
                <div className="team-rail-empty">正在读取队伍…</div>
              ) : teamsQ.isError ? (
                <div className="team-rail-empty">队伍列表暂时读不到</div>
              ) : railTeams.length === 0 ? (
                <div className="team-rail-empty">没有匹配的队伍</div>
              ) : (
                railTeams.map((t) => (
                  <button
                    key={t.code}
                    type="button"
                    className={`team-item${t.code === code ? ' active' : ''}`}
                    onClick={() => switchTeam(t)}
                  >
                    <span className="team-item-info">
                      <span className="team-item-code">
                        <span className={`team-status-dot ${railDotClass(t)}`} />
                        {t.code}
                      </span>
                      <span className="team-item-school">{t.school || '—'}</span>
                    </span>
                    <span className="team-item-right">
                      <span className="team-item-score">{railScore(t)}</span>
                    </span>
                  </button>
                ))
              )}
            </div>
          </aside>
        )}

        <div className="report-main-wrap">
          <div className="report-inner">
            <div className="report-crumb-row">
              <div className="breadcrumb">
                <Link to="/">批次</Link>
                <span className="sep">/</span>
                <Link to={`/batches/${bid}`}>{batchQ.data?.name || bid}</Link>
                <span className="sep">/</span>
                <span className="curr">报告</span>
              </div>
              {railCollapsed && teams.length > 0 && (
                <div className="collapsed-switcher" aria-label="切换队伍">
                  <button
                    type="button"
                    aria-label="上一队"
                    title="上一队"
                    disabled={!prevTeam}
                    onClick={() => switchTeam(prevTeam)}
                  >
                    <LeftOutlined />
                  </button>
                  <span className="switcher-count">{navLabel}</span>
                  <button
                    type="button"
                    aria-label="下一队"
                    title="下一队"
                    disabled={!nextTeam}
                    onClick={() => switchTeam(nextTeam)}
                  >
                    <RightOutlined />
                  </button>
                </div>
              )}
            </div>
            <div className="page-head">
              <div>
                <div className="page-title-row">
                  <h1 className="page-title">
                    {team.code} {team.school}
                  </h1>
                  <Pill tone={statusMeta.tone}>{statusMeta.label}</Pill>
                </div>
                <p className="page-sub">{subtitle}</p>
              </div>
              <div className="head-actions">
                {inReview ? (
                  <div className="review-actions-narrow">
                    <Button onClick={exitReview} disabled={saving}>
                      退出复核
                    </Button>
                    <Button
                      type="primary"
                      loading={saving}
                      onClick={() => void saveReview('preview')}
                    >
                      保存复核
                    </Button>
                  </div>
                ) : (
                  <>
                    <Button type="primary" icon={<EditOutlined />} onClick={enterReview}>
                      人工复核
                    </Button>
                    {data.has_pdf && (
                      <Button icon={<DownloadOutlined />} onClick={() => openPdf(true)}>
                        下载 PDF
                      </Button>
                    )}
                    {data.has_pdf && (
                      <Button icon={<ExportOutlined />} onClick={() => openPdf(false)}>
                        新窗口打开
                      </Button>
                    )}
                    <Button icon={<FileExcelOutlined />} onClick={exportBatchXlsx}>
                      汇总表
                    </Button>
                  </>
                )}
              </div>
            </div>

            {saveError && (
              <Alert
                type="error"
                showIcon
                style={{ marginBottom: 16, borderRadius: 10 }}
                message="没有保存成功"
                description={saveError}
              />
            )}

            <div className="report-body-grid">
              <div className="meta-strip">
                <div className="meta-cell primary">
                  <div className="meta-k">总分</div>
                  <div className="meta-score-line">
                    <span className="meta-score-big">{fmtScore(currentTotal)}</span>
                    <span className="meta-score-max">/ {fmtScore(rubric.total)}</span>
                    {aiTotal !== null && totalDiff !== 0 && (
                      <span className="meta-diff-pill" title={`AI 原判 ${fmtScore(aiTotal)} 分`}>
                        AI {fmtScore(aiTotal)}（{totalDiff > 0 ? '+' : ''}
                        {fmtScore(totalDiff)}）
                      </span>
                    )}
                  </div>
                </div>
                <div className="meta-cell">
                  <div className="meta-k">自动核对</div>
                  <div className="meta-v">
                    {vm ? <Pill tone={vm.tone} dot={false}>{vm.label}</Pill> : '—'}
                  </div>
                </div>
                <div className="meta-cell">
                  <div className="meta-k">字体字号</div>
                  <div className="meta-v">
                    {team.font_status === 'unknown' ? (
                      <Tooltip title="无法核对时不会判为不合格，也不会据此扣分">
                        <span>
                          <Pill tone={fm?.tone} dot={false}>{fm?.label}</Pill>
                        </span>
                      </Tooltip>
                    ) : fm ? (
                      <Pill tone={fm.tone} dot={false}>{fm.label}</Pill>
                    ) : (
                      '—'
                    )}
                  </div>
                </div>
                <div className="meta-cell">
                  <div className="meta-k">批改耗时</div>
                  <div className="meta-v mono">{fmtSecs(team.secs)}</div>
                </div>
              </div>

              <article
                className={`doc-card${inReview ? ' review-active' : ''}`}
                ref={docCardRef}
              >
                <div className="doc-header">
                  <h2 className="doc-title">《技术报告》评分报告</h2>
                  <div className="doc-meta-line">
                    <span className="gap">
                      队号：<strong>{team.code}</strong>
                    </span>
                    <span className="gap">
                      参赛单位：<strong>{team.school || '—'}</strong>
                    </span>
                    <span className="gap">
                      作品名称：<strong>{team.title || ai?.title || '—'}</strong>
                    </span>
                    <span className="gap">
                      总分：
                      <strong style={{ color: totalDiff !== 0 ? 'var(--primary-2)' : undefined }}>
                        {fmtScore(currentTotal)}
                      </strong>
                    </span>
                    <br />
                    <span className="gap">
                      评分日期：<strong>{fmtDate(team.scored_at)}</strong>
                    </span>
                    {manual && (
                      <>
                        <span className="gap">
                          人工复核：<strong>{manual.reviewer || '—'}</strong>
                        </span>
                        <span className="gap">
                          复核时间：<strong>{fmtDate(manual.at)}</strong>
                        </span>
                      </>
                    )}
                  </div>
                </div>

                {renderSection1()}
                {renderSection2()}
                {renderTextSections()}

                {inReview && popover && popoverItem && (
                  <div
                    className="cell-popover"
                    style={{ left: popover.left, top: popover.top }}
                    role="dialog"
                    aria-label="编辑评分明细文本"
                  >
                    <div className="pop-head">
                      <span className="pop-title">
                        {popoverItem.code} {popoverItem.name} · {FIELD_NAMES[popover.field]}
                      </span>
                      <span className="pop-meta">
                        {charCount(popoverItem[popover.field])}/{MAX_ITEM_TEXT}
                      </span>
                    </div>
                    <div className="pop-body">
                      <AutoGrowTextarea
                        className="pop-ta"
                        value={popoverItem[popover.field]}
                        maxLength={MAX_ITEM_TEXT}
                        maxHeight={180}
                        autoFocus
                        aria-label={FIELD_NAMES[popover.field]}
                        onChange={(e) =>
                          updateItem(popoverItem.code, {
                            [popover.field]: e.target.value,
                          })
                        }
                        onKeyDown={(e) => {
                          if (e.key === 'Escape') {
                            e.preventDefault();
                            cancelPopover();
                          } else if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                            e.preventDefault();
                            closePopover();
                          }
                        }}
                      />
                      {showAiPop && (
                        <div className="pop-ai-ref">
                          <div
                            style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              gap: 8,
                              marginBottom: 4,
                            }}
                          >
                            <strong>AI 原判内容</strong>
                            {popoverOrig && (
                              <button
                                type="button"
                                className="link-btn primary"
                                onClick={restoreAiField}
                              >
                                一键还原
                              </button>
                            )}
                          </div>
                          {popoverOrig ? popoverOrig[popover.field] || '（空）' : '暂无 AI 原文'}
                        </div>
                      )}
                      <div className="pop-foot">
                        <button
                          type="button"
                          className="link-btn"
                          onClick={() => setShowAiPop((v) => !v)}
                        >
                          {showAiPop ? '收起 AI 原文' : '对照 AI 原文'}
                        </button>
                        <span style={{ display: 'inline-flex', gap: 8 }}>
                          <Button size="small" onClick={cancelPopover}>
                            取消
                          </Button>
                          <Button size="small" type="primary" onClick={closePopover}>
                            确定
                          </Button>
                        </span>
                      </div>
                    </div>
                  </div>
                )}
              </article>

              <aside className="right-rail" aria-label="报告目录与复核">
                <div className="toc-heading">本页目录</div>
                <ul className="bare-toc">
                  {tocItems.map((item) => (
                    <li key={item.id}>
                      <button
                        type="button"
                        className={`toc-link${activeSection === item.id ? ' active' : ''}`}
                        onClick={() => scrollToSection(item.id)}
                      >
                        <span>{item.label}</span>
                        {modifiedSections.has(item.id) && <span className="toc-mod-dot" />}
                      </button>
                    </li>
                  ))}
                </ul>

                {inReview && (
                  <div className="review-console">
                    <div className="console-score-row">
                      <span className="console-label">当前总分</span>
                      <span className="console-score">
                        {fmtScore(currentTotal)}
                        <span className="meta-score-max"> / {fmtScore(rubric.total)}</span>
                      </span>
                    </div>
                    {aiTotal !== null && totalDiff !== 0 && (
                      <div>
                        <span className="delta-chip" style={{ marginLeft: 0 }}>
                          AI {fmtScore(aiTotal)}（{totalDiff > 0 ? '+' : ''}
                          {fmtScore(totalDiff)}）
                        </span>
                      </div>
                    )}
                    <div className="console-summary-text">
                      {changedSummary
                        ? `草稿与 AI 原判不同：${changedSummary}。全部确认后统一保存。`
                        : '尚未修改，当前草稿与 AI 原判一致。'}
                    </div>

                    <div className="review-info">
                      <button
                        type="button"
                        className="review-info-toggle"
                        aria-expanded={reviewInfoOpen}
                        onClick={() => setReviewInfoOpen((open) => !open)}
                      >
                        <span className="review-info-label">复核信息（选填）</span>
                        <span className="review-info-preview">{reviewInfoSummary}</span>
                        <DownOutlined
                          className={`review-info-caret${reviewInfoOpen ? ' open' : ''}`}
                        />
                      </button>
                      {reviewInfoOpen && (
                        <div className="review-info-fields">
                          <div className="console-field">
                            <label htmlFor="reviewer-input">复核人（选填）</label>
                            <input
                              id="reviewer-input"
                              className="console-input"
                              value={workingDraft?.reviewer ?? ''}
                              maxLength={MAX_REVIEWER}
                              onChange={(e) =>
                                setDraft((current) =>
                                  current ? { ...current, reviewer: e.target.value } : current,
                                )
                              }
                              placeholder="写入报告抬头"
                            />
                          </div>
                          <div className="console-field">
                            <label htmlFor="note-input">复核说明（选填）</label>
                            <input
                              id="note-input"
                              className="console-input"
                              value={workingDraft?.note ?? ''}
                              maxLength={MAX_NOTE}
                              onChange={(e) =>
                                setDraft((current) =>
                                  current ? { ...current, note: e.target.value } : current,
                                )
                              }
                              placeholder="简短记录修改原因"
                            />
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="console-actions">
                      <Button
                        className="console-save-btn"
                        type="primary"
                        block
                        loading={saving}
                        onClick={() => void saveReview('preview')}
                      >
                        保存复核
                      </Button>
                      <div className="console-sub-actions">
                        <button
                          type="button"
                          className="link-btn"
                          disabled={saving}
                          onClick={restoreAllToAi}
                        >
                          恢复 AI 原判
                        </button>
                        <button
                          type="button"
                          className="link-btn console-exit-link"
                          disabled={saving}
                          onClick={exitReview}
                        >
                          退出复核
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </aside>
            </div>
          </div>
        </div>
      </div>

      {railCollapsed && (
        <button
          type="button"
          className="rail-reopen-tab"
          onClick={openRail}
          aria-label="展开队伍栏"
          title="展开队伍栏"
        >
          <UnorderedListOutlined />
          队伍
        </button>
      )}

      <Modal
        open={blocker.state === 'blocked'}
        title="当前有未保存的复核草稿"
        closable={false}
        maskClosable={false}
        keyboard={false}
        width={480}
        footer={[
          <Button
            key="stay"
            onClick={() => {
              if (blocker.state === 'blocked') blocker.reset();
            }}
            disabled={saving}
          >
            留在当前页
          </Button>,
          <Button
            key="discard"
            danger
            onClick={() => {
              if (blocker.state === 'blocked') blocker.proceed();
            }}
            disabled={saving}
          >
            放弃改动并离开
          </Button>,
          <Button
            key="save"
            type="primary"
            loading={saving}
            onClick={() => void saveReview('proceed')}
          >
            保存后离开
          </Button>,
        ]}
      >
        <p style={{ margin: 0, lineHeight: 1.7 }}>
          你修改了当前队伍的评分或评语，尚未点击「保存复核」。离开将丢失这些未保存的改动。
        </p>
      </Modal>
    </>
  );
}
