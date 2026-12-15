import type {
  Batch,
  ConfirmResult,
  IdentifyResponse,
  Progress,
  Team,
  TeamStatus,
} from '../types';
import {
  IDENTIFY_SUMMARY,
  MOCK_BATCHES,
  MOCK_TEAMS,
  computeStats,
  identifyFixture,
  makeMockReport,
} from './fixtures';
import { mockListRubrics, mockSetRubricUsage } from './rubrics';
import { ApiError } from '../lib/apiError';

// ─────────────────────────────────────────────────────────────────────────────
// 演示模式的内存库：确认、开始批改、进度推进都是真的在改这份状态，
// 这样原型不只是静态图，能完整走一遍「上传 → 确认 → 批改 → 报告」。
// 真实模式下这些函数不会被调用（api/index.ts 分支到 fetch）。
// ─────────────────────────────────────────────────────────────────────────────

interface RunState {
  startedAt: number;
  running: boolean;
  error: string | null;
  timer: ReturnType<typeof setInterval> | null;
}

const state = {
  batches: structuredClone(MOCK_BATCHES) as Batch[],
  teams: structuredClone(MOCK_TEAMS) as Record<string, Team[]>,
  identify: { 'b20261207-04': identifyFixture() } as Record<string, IdentifyResponse>,
  runs: {} as Record<string, RunState>,
  seq: 0,
};

function syncStats(batch: Batch): Batch {
  const teams = state.teams[batch.id];
  if (teams && teams.length) batch.stats = computeStats(teams);
  return batch;
}

function schoolFromDir(dir: string): string {
  const last = dir.split('/').filter(Boolean).pop() ?? dir;
  return last.replace(/^[A-Z]\d{3}\s*/, '') || last;
}

function schoolFromPath(path: string | null, code: string): string {
  if (!path) return '—';
  const parts = path.split('/');
  const idx = parts.findIndex((p) => p.startsWith(code));
  return idx >= 0 ? schoolFromDir(parts[idx]) : '—';
}

function cloneBatch(b: Batch): Batch {
  // 返回副本：React Query 按引用比较数据，原地改对象会导致看板不刷新
  return { ...b, stats: { ...b.stats, by_status: { ...b.stats.by_status } } };
}

export function mockListBatches(): Batch[] {
  return state.batches
    .map(syncStats)
    .map(cloneBatch)
    .slice()
    .sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
}

export function mockGetBatch(id: string): Batch | undefined {
  const b = state.batches.find((x) => x.id === id);
  return b ? cloneBatch(syncStats(b)) : undefined;
}

export function mockTeams(id: string): Team[] {
  return (state.teams[id] ?? []).map((t) => ({ ...t }));
}

export function mockIdentify(id: string): IdentifyResponse {
  const res = state.identify[id];
  if (!res) throw new Error('该批次没有识别结果');
  return res;
}

export function mockCreateBatch(input: {
  name: string;
  event?: string;
  track?: string;
  rubricId?: string;
}): { batch_id: string; triage: string; summary: string; identify: IdentifyResponse['identify'] } {
  const rubricId = input.rubricId || 'intl-2026-r1';
  const chosen = mockListRubrics('active').find((r) => r.id === rubricId);
  if (!chosen) throw new ApiError('评分细则不存在或未启用', 400);

  const now = new Date();
  const p = (n: number) => String(n).padStart(2, '0');
  state.seq += 1;
  const id = `b${now.getFullYear()}${p(now.getMonth() + 1)}${p(now.getDate())}-0${state.seq + 4}`;
  const identify = identifyFixture();
  // 演示新批次时换掉包名，避免看起来像缓存
  identify.scan.zip = `${input.name || '新批次'}安装包.zip`;
  const batch: Batch = {
    id,
    name: input.name || '未命名批次',
    event: input.event || chosen.event || '逆向工程与创新设计',
    track: input.track || chosen.track || '国际赛道',
    rubric: chosen.id,
    rubric_id: chosen.id,
    policy_id: chosen.policy_id || 'default-v2',
    fact_version: 'facts-v4',
    status: 'identified',
    notes: '刚刚上传',
    created_at: now.toISOString(),
    updated_at: now.toISOString(),
    stats: { total: 5, by_status: { discovered: 5 }, done: 0, needs_human: 0, pending: 5 },
  };
  state.batches.unshift(batch);
  state.identify[id] = identify;
  mockSetRubricUsage(chosen.id, 1);
  return { batch_id: id, triage: identify.triage, summary: IDENTIFY_SUMMARY, identify: identify.identify };
}

export function mockConfirm(id: string, overrides: Record<string, string>): ConfirmResult {
  const batch = state.batches.find((x) => x.id === id);
  if (!batch) throw new Error('批次不存在');
  const res = state.identify[id];
  if (!res) throw new Error('该批次没有识别结果');
  if (['confirmed', 'running', 'finished'].includes(batch.status)) {
    throw new Error('该批次已确认，无需重复确认');
  }

  const teams: Team[] = [];
  let bytes = 0;
  for (const t of res.identify.teams) {
    if (!t.chosen) continue;
    const path = overrides[t.code] || t.chosen;
    const school = schoolFromPath(path, t.code);
    teams.push({
      code: t.code,
      school,
      status: 'gated',
      total: null,
      verify: null,
      font_status: null,
      tokens: 0,
      steps: null,
      usd: null,
      secs: null,
      error: null,
    });
    bytes += t.size ?? 0;
  }
  for (const code of res.identify.reconcile.missing) {
    teams.push({
      code,
      school: '—',
      status: 'missing',
      total: null,
      verify: null,
      font_status: null,
      tokens: 0,
      steps: null,
      usd: null,
      secs: null,
      error: '名单里有这支队伍，但压缩包里没找到报告文件夹',
    });
  }
  // 没有候选的队伍同样进人工队列（真实后端按 missing 落库）
  for (const code of res.identify.no_candidate) {
    if (teams.some((t) => t.code === code)) continue;
    teams.push({
      code,
      school: '—',
      status: 'missing',
      total: null,
      verify: null,
      font_status: null,
      tokens: 0,
      steps: null,
      usd: null,
      secs: null,
      error: '没有找到可批改的技术报告，需要参赛队补交',
    });
  }

  state.teams[id] = teams;
  batch.status = 'confirmed';
  batch.updated_at = new Date().toISOString();
  syncStats(batch);

  return {
    extracted: teams.filter((t) => t.status === 'gated').length,
    failed: 0,
    missing: res.identify.reconcile.missing,
    gated: teams.filter((t) => t.status === 'gated').length,
    papers_dir: `F:\\…\\service-work\\${id}`,
    bytes,
  };
}

const RUNNING_STATES: TeamStatus[] = ['gated', 'converted'];

function tick(id: string): void {
  const run = state.runs[id];
  if (!run || !run.running) return;
  const teams = state.teams[id] ?? [];
  const next = teams.find((t) => RUNNING_STATES.includes(t.status));
  if (!next) {
    run.running = false;
    if (run.timer) clearInterval(run.timer);
    run.timer = null;
    const b = state.batches.find((x) => x.id === id);
    if (b) {
      b.status = 'finished';
      b.updated_at = new Date().toISOString();
      syncStats(b);
    }
    return;
  }
  // 模拟「2–4 分钟/篇」换算到演示时间：每 4 秒出一篇
  const tokens = 62000 + Math.floor(Math.random() * 58000);
  next.status = 'done';
  next.total = 48 + Math.floor(Math.random() * 42);
  next.verify = 'pass';
  next.font_status = Math.random() > 0.9 ? 'unknown' : 'pass';
  next.tokens = tokens;
  next.steps = 16 + Math.floor(Math.random() * 40);
  next.usd = Number((tokens * 2.03e-7).toFixed(4));
  next.secs = Math.round(40 + Math.random() * 90);
  const b = state.batches.find((x) => x.id === id);
  if (b) syncStats(b);
}

export function mockStartRun(id: string): { started: boolean; reason: string } {
  const batch = state.batches.find((x) => x.id === id);
  if (!batch) throw new Error('批次不存在');
  const run = state.runs[id];
  if (run?.running) return { started: false, reason: '该批次已在批改中' };
  const teams = state.teams[id] ?? [];
  if (!teams.some((t) => RUNNING_STATES.includes(t.status))) {
    return { started: false, reason: '没有待批改的队伍' };
  }
  state.runs[id] = {
    startedAt: Date.now(),
    running: true,
    error: null,
    timer: setInterval(() => tick(id), 4000),
  };
  batch.status = 'running';
  batch.updated_at = new Date().toISOString();
  syncStats(batch);
  return { started: true, reason: '' };
}

export function mockProgress(id: string): Progress {
  const batch = mockGetBatch(id);
  if (!batch) throw new Error('批次不存在');
  const run = state.runs[id];
  const teams = state.teams[id] ?? [];
  const scored = teams.filter((t) =>
    ['verified', 'rendered', 'done', 'edited'].includes(t.status),
  ).length;
  return {
    batch: id,
    status: batch.status,
    running: Boolean(run?.running),
    elapsed_s: run ? Math.round((Date.now() - run.startedAt) / 1000) : 0,
    error: run?.error ?? null,
    scored,
    stats: { ...batch.stats, by_status: { ...batch.stats.by_status } },
  };
}

export function mockReport(id: string, code: string) {
  const batch = state.batches.find((x) => x.id === id);
  if (!batch) throw new Error('批次不存在');
  const team = (state.teams[id] ?? []).find((t) => t.code === code);
  if (!team) throw new Error('队伍不存在');
  return {
    batch_id: id,
    team: { ...team },
    ...makeMockReport(team, batch.name),
  };
}

// 让“第二批”开箱就在跑：页面一打开就能看到进度态
function boot(): void {
  if ((globalThis as { __graderMockBooted?: boolean }).__graderMockBooted) return;
  (globalThis as { __graderMockBooted?: boolean }).__graderMockBooted = true;
  state.runs['b20261207-02'] = {
    startedAt: Date.now() - 128_000,
    running: true,
    error: null,
    timer: setInterval(() => tick('b20261207-02'), 5000),
  };
}

boot();

export { state as mockState };
