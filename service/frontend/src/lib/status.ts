import type {
  BatchStatus,
  Confidence,
  FontStatus,
  RubricSource,
  RubricStatus,
  Team,
  TeamStatus,
  VerifyResult,
} from '../types';

export type Tone = 'ok' | 'run' | 'wait' | 'warn' | 'bad' | 'neutral';

/**
 * 铁律：只有 status ∈ {verified, rendered, done, edited} 且 total != null 才算“有分”。
 * 任何页面判断有没有分都必须走这里，绝不能用 total 的真假值判断。
 */
export const HAS_SCORE_STATUS: ReadonlySet<TeamStatus> = new Set<TeamStatus>([
  'verified',
  'rendered',
  'done',
  'edited',
]);

export function hasScore(team: Pick<Team, 'status' | 'total'>): boolean {
  return HAS_SCORE_STATUS.has(team.status) && team.total !== null;
}

interface StatusMeta {
  label: string;
  tone: Tone;
}

/** 批次状态：文案直接抄接口文档 3.4，不自行意译 */
export const BATCH_STATUS: Record<BatchStatus, StatusMeta> = {
  created: { label: '已创建', tone: 'neutral' },
  uploaded: { label: '已识别', tone: 'wait' },
  identified: { label: '已识别', tone: 'wait' },
  confirmed: { label: '已确认', tone: 'wait' },
  running: { label: '批改中', tone: 'run' },
  finished: { label: '已完成', tone: 'ok' },
};

/** 队伍状态：12 个值全部有中文，避免页面里出现英文枚举 */
export const TEAM_STATUS: Record<TeamStatus, StatusMeta> = {
  discovered: { label: '已识别', tone: 'wait' },
  gated: { label: '待批改', tone: 'wait' },
  converted: { label: '已归一化', tone: 'neutral' },
  graded: { label: '已批改', tone: 'run' },
  normalized: { label: '已标准化', tone: 'run' },
  verified: { label: '已校验', tone: 'ok' },
  rendered: { label: '已出 PDF', tone: 'ok' },
  done: { label: '完成', tone: 'ok' },
  edited: { label: '人工改分', tone: 'ok' },
  failed: { label: '失败', tone: 'bad' },
  invalid: { label: '无效', tone: 'warn' },
  missing: { label: '缺报告', tone: 'warn' },
};

export const ABNORMAL_STATUS: ReadonlySet<TeamStatus> = new Set<TeamStatus>([
  'failed',
  'invalid',
  'missing',
]);

export function teamStatusMeta(status: string): StatusMeta {
  return TEAM_STATUS[status as TeamStatus] ?? { label: status, tone: 'neutral' };
}

export function batchStatusMeta(status: string): StatusMeta {
  return BATCH_STATUS[status as BatchStatus] ?? { label: status, tone: 'neutral' };
}

export const CONFIDENCE_LABEL: Record<Confidence, string> = {
  high: '高置信',
  medium: '中置信',
  low: '低置信',
};

/** 评分细则状态（契约 B.1）：中文固定，不意译 */
export const RUBRIC_STATUS: Record<RubricStatus, { label: string; tone: Tone }> = {
  draft: { label: '待确认', tone: 'wait' },
  active: { label: '已启用', tone: 'ok' },
  archived: { label: '已停用', tone: 'neutral' },
};

export const RUBRIC_SOURCE: Record<RubricSource, string> = {
  builtin: '内置',
  imported: '导入',
};

export function rubricStatusMeta(status: string): { label: string; tone: Tone } {
  return RUBRIC_STATUS[status as RubricStatus] ?? { label: status, tone: 'neutral' };
}

export const VERIFY_LABEL: Record<'pass' | 'fail', string> = {
  pass: '通过',
  fail: '不通过',
};

export const FONT_LABEL: Record<'pass' | 'fail' | 'unknown', string> = {
  pass: '合格',
  fail: '不合格',
  unknown: '无法核验',
};

export function verifyMeta(v: VerifyResult): StatusMeta {
  if (v === 'pass') return { label: '通过', tone: 'ok' };
  if (v === 'fail') return { label: '不通过', tone: 'bad' };
  return { label: '—', tone: 'neutral' };
}

export function fontMeta(v: FontStatus): StatusMeta {
  // unknown 不扣分，绝不能显示成“不合格”
  if (v === 'pass') return { label: '合格', tone: 'ok' };
  if (v === 'fail') return { label: '不合格', tone: 'warn' };
  if (v === 'unknown') return { label: '无法核验', tone: 'neutral' };
  return { label: '—', tone: 'neutral' };
}

/** 看板顶部四个口径的归类，顺序与视觉权重一致 */
export const BOARD_GROUPS = {
  doing: ['gated', 'converted', 'graded', 'normalized'] as TeamStatus[],
  abnormal: ['failed', 'invalid', 'missing'] as TeamStatus[],
};
