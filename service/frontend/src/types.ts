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
  /** 人工复核状态（列表与报告接口都会带） */
  reviewed?: boolean;
  manual_by?: string | null;
  manual_at?: string | null;
  /** 作品名称（来自 AI 报告 META；无报告时为 null） */
  title?: string | null;
  /** AI 原判总分（不随人工复核变化） */
  ai_total?: number | null;
  /** AI 出分时间（ISO UTC） */
  scored_at?: string | null;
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

export interface TeamReportManual {
  reviewer: string;
  note: string;
  at: string;
}

export interface TeamReportItem {
  code: string;
  name: string;
  full: number;
  bands: Record<string, BandRange>;
  score: number;
  band: string;
  evidence: string;
  deduction: string;
  advice: string;
}

export interface TeamReportSection {
  title: string;
  text: string;
}

export interface TeamReportBody {
  items: TeamReportItem[];
  total: number;
  sections: Record<string, TeamReportSection>;
}

export interface TeamReportAiItem {
  score: number;
  band: string;
  evidence: string;
  deduction: string;
  advice: string;
}

export interface TeamReportAi {
  total: number;
  title?: string | null;
  items: Record<string, TeamReportAiItem>;
  sections: Record<string, TeamReportSection>;
}

export interface TeamReportRubric {
  id: string;
  total: number;
  bands: string[];
  groups: RubricGroup[];
  indicators: RubricIndicator[];
}

export interface TeamReport {
  batch_id: string;
  team: Team;
  report_markdown: string | null;
  has_pdf: boolean;
  run_dir: string | null;
  manual: TeamReportManual | null;
  rubric: TeamReportRubric | null;
  report: TeamReportBody | null;
  ai: TeamReportAi | null;
}

/** PUT /api/teams/{bid}/{code}/report；全部字段可选，缺省保留当前值 */
export interface TeamReportItemUpdate {
  code: string;
  score?: number;
  band?: string;
  evidence?: string;
  deduction?: string;
  advice?: string;
}

export interface TeamReportUpdate {
  reviewer?: string;
  note?: string;
  items?: TeamReportItemUpdate[];
  sections?: Record<string, string>;
}

export interface ConfirmResult {
  extracted: number;
  failed: number;
  missing: string[];
  gated: number;
  papers_dir?: string;
  bytes?: number;
}

// ─────────────────────────────────────────────────────────────────────────────
// 评分细则（契约 B，2026-12-15 冻结）。前端只消费这里，不自行生成 YAML。
// ─────────────────────────────────────────────────────────────────────────────

export type RubricStatus = 'draft' | 'active' | 'archived';
export type RubricSource = 'builtin' | 'imported';

export interface RubricSummary {
  id: string;
  name: string;
  event: string;
  track: string;
  edition: string;
  total: number;
  policy_id: string;
  source: RubricSource;
  status: RubricStatus;
  source_file: string;
  valid: boolean;
  /** 只包含 enabled !== false 的检查项摘要（服务端汇总） */
  checks_summary: string[];
  used_batches: number;
  created_at: string;
  updated_at: string;
}

export type BandRange = [number, number];

export interface RubricGroup {
  code: string;
  name: string;
  full: number;
  members: string[];
}

export interface RubricIndicator {
  code: string;
  group: string;
  name: string;
  full: number;
  bands: Record<string, BandRange>;
}

export interface RubricStructure {
  bands: string[];
  score_integer: boolean;
  groups: RubricGroup[];
  indicators: RubricIndicator[];
}

export type RubricCriteria = Record<string, Record<string, string>>;

export interface RubricFontExpect {
  role?: string;
  family?: string;
  size_pt?: number;
  label?: string;
}

/** checks 允许携带各 type 的参数；enabled 缺省按 true 处理（兼容历史 YAML） */
export interface RubricCheck {
  id: string;
  type: string;
  desc?: string;
  enabled?: boolean;
  feeds?: string[];
  target?: string;
  op?: string;
  value?: number;
  expect?: RubricFontExpect[];
  [key: string]: unknown;
}

export interface RubricDocument {
  id: string;
  event: string;
  track: string;
  doc_type?: string;
  edition: string;
  total: number;
  policy_ref?: string;
  structure: RubricStructure;
  criteria: RubricCriteria;
  checks: RubricCheck[];
}

export interface RubricValidation {
  ok: boolean;
  errors: string[];
  warnings: string[];
}

export interface RubricUnmappedRule {
  indicator: string;
  rule: string;
  reason: string;
}

export interface RubricAvailableCheck {
  type: string;
  label: string;
  desc: string;
  /** 可直接一键追加的参数模板（前端只负责深拷贝 + enabled: true） */
  default_item: RubricCheck;
}

export interface RubricDetail {
  meta: RubricSummary;
  rubric: RubricDocument;
  validation: RubricValidation;
  unmapped_rules: RubricUnmappedRule[];
  available_checks: RubricAvailableCheck[];
  has_source_pdf: boolean;
  human_markdown: string;
}

/** PUT 顶层块整块替换；未传的键保持原值（系统字段后端忽略） */
export interface RubricUpdate {
  name?: string;
  event?: string;
  track?: string;
  edition?: string;
  total?: number;
  structure?: RubricStructure;
  criteria?: RubricCriteria;
  checks?: RubricCheck[];
}

export interface RubricImportMeta {
  name?: string;
  event?: string;
  track?: string;
  edition?: string;
}

export interface RubricDeleteResult {
  ok: true;
  deleted: string;
}

/** GET /api/settings：运行期生效的上传与导入限额 */
export interface Settings {
  max_upload_gb: number;
  min_free_gb: number;
  max_rubric_pdf_mb: number;
  max_rubric_pdf_pages: number;
}

export type DataSource = 'mock' | 'real';
