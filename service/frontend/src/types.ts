// ─────────────────────────────────────────────────────────────────────────────
// 接口类型：逐字段对应《前端对接_API与功能要求.md》第 4 节 / 第 5 节。
// 契约已冻结：只加字段、不改名。前端所有页面只从这里取类型。
// ─────────────────────────────────────────────────────────────────────────────

export type BatchStatus =
  | 'created'
  | 'uploaded'
  | 'identified'
  | 'confirmed'
  | 'running'
  | 'finished';

export type TeamStatus =
  | 'discovered'
  | 'gated'
  | 'converted'
  | 'graded'
  | 'normalized'
  | 'verified'
  | 'rendered'
  | 'done'
  | 'edited'
  | 'failed'
  | 'invalid'
  | 'missing';

export type Confidence = 'high' | 'medium' | 'low';
export type VerifyResult = 'pass' | 'fail' | null;
export type FontStatus = 'pass' | 'fail' | 'unknown' | null;

export interface Stats {
  total: number;
  by_status: Record<string, number>;
  /** 已出结果：done + edited */
  done: number;
  /** 需人工：failed + invalid + missing */
  needs_human: number;
  pending: number;
}

export interface Batch {
  id: string;
  name: string;
  event?: string | null;
  track?: string | null;
  /** 列表接口叫 rubric，详情接口叫 rubric_id，客户端统一成 rubricId */
  rubric?: string | null;
  rubric_id?: string | null;
  policy_id?: string | null;
  fact_version?: string | null;
  status: BatchStatus;
  notes?: string | null;
  created_at: string;
  updated_at?: string | null;
  stats: Stats;
}

export interface Team {
  code: string;
  school: string;
  status: TeamStatus;
  total: number | null;
  verify: VerifyResult;
  font_status: FontStatus;
  tokens: number;
  steps: number | null;
  usd: number | null;
  secs: number | null;
  error: string | null;
  /** 报告 PDF 是否存在于服务端；false 表示不要显示下载入口 */
  has_pdf?: boolean;
}

export interface Candidate {
  path: string;
  name: string;
  score: number;
}

export interface IdentifyTeam {
  code: string;
  dir: string;
  chosen: string | null;
  chosen_name?: string | null;
  ext?: string | null;
  size?: number | null;
  score?: number;
  confidence: Confidence;
  reason: string;
  n_candidates: number;
  candidates: Candidate[];
}

export interface Reconcile {
  provided: boolean;
  roster_count: number;
  identified_count: number;
  missing: string[];
  extra: string[];
  ok: boolean;
}

export interface IdentifyPayload {
  teams: IdentifyTeam[];
  low_confidence: string[];
  no_candidate: string[];
  reconcile: Reconcile;
  stats: {
    teams_identified: number;
    high: number;
    medium: number;
    low: number;
    need_convert: number;
  };
}

export interface ScanInfo {
  zip: string;
  size_mb: number;
  total_uncompressed_mb?: number;
  total_entries?: number;
  report_entries?: number;
}

export interface IdentifyResponse {
  triage: string;
  scan: ScanInfo;
  extras?: { junk?: number; unsupported?: number };
  identify: IdentifyPayload;
}

export interface CreateBatchResult {
  batch_id: string;
  triage: string;
  summary: string;
  identify: IdentifyPayload;
}

export interface Progress {
  batch: string;
  status: BatchStatus;
  running: boolean;
  elapsed_s: number;
  error: string | null;
  scored: number;
  stats: Stats;
}

export interface TeamReport {
  batch_id: string;
  team: Team;
  report_markdown: string | null;
  has_pdf: boolean;
  run_dir: string | null;
}

export interface ConfirmResult {
  extracted: number;
  failed: number;
  missing: string[];
  gated: number;
  papers_dir?: string;
  bytes?: number;
}

export type DataSource = 'mock' | 'real';
