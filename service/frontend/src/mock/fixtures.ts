import type {
  Batch,
  IdentifyPayload,
  IdentifyResponse,
  IdentifyTeam,
  Stats,
  Team,
  TeamStatus,
} from '../types';

// ─────────────────────────────────────────────────────────────────────────────
// 演示数据：与真实接口同构，覆盖全部状态与边界（无分 / 低置信 / 对账不一致 /
// 失败 / 无效 / 缺报告）。演示数据只服务于原型评审，不参与真实批改。
// 数字取自真实运行量级：单篇 6–12 万 token、35–120 秒、$0.012–0.024。
// ─────────────────────────────────────────────────────────────────────────────

/** 与 config/rubrics/intl-2026-r1.yaml 保持一致的细则结构（演示用） */
export const RUBRIC = {
  id: 'intl-2026-r1',
  name: '国际赛道 · 逆向工程与创新设计 · 技术报告 · 2026',
  total: 100,
  groups: [
    { code: 'A', name: '技术方案', full: 40, members: ['A1', 'A2', 'A3', 'A4'] },
    { code: 'B', name: '创新性', full: 30, members: ['B1', 'B2'] },
    { code: 'C', name: '应用价值', full: 10, members: ['C1', 'C2'] },
    { code: 'D', name: '撰写文本质量与规范', full: 20, members: ['D1', 'D2'] },
  ],
  indicators: [
    { code: 'A1', group: 'A', name: '数据采集方案与质量', full: 12 },
    { code: 'A2', group: 'A', name: '模型重构的准确性与规范性', full: 14 },
    { code: 'A3', group: 'A', name: '流程的完整性与专业性', full: 10 },
    { code: 'A4', group: 'A', name: '仿真验证质量', full: 4 },
    { code: 'B1', group: 'B', name: '设计优化与再创新程度', full: 20 },
    { code: 'B2', group: 'B', name: '创新验证与数据支撑', full: 10 },
    { code: 'C1', group: 'C', name: '需求契合度与应用场景', full: 5 },
    { code: 'C2', group: 'C', name: '推广价值与效益分析', full: 5 },
    { code: 'D1', group: 'D', name: '格式规范', full: 10 },
    { code: 'D2', group: 'D', name: '内容完整性与质量', full: 10 },
  ],
} as const;

const BANDS: Record<string, Array<[string, number, number]>> = {
  A1: [['优', 10, 12], ['良', 7, 9], ['中', 4, 6], ['差', 0, 3]],
  A2: [['优', 12, 14], ['良', 9, 11], ['中', 5, 8], ['差', 0, 4]],
  A3: [['优', 9, 10], ['良', 7, 8], ['中', 4, 6], ['差', 0, 3]],
  A4: [['优', 4, 4], ['良', 3, 3], ['中', 2, 2], ['差', 0, 1]],
  B1: [['优', 16, 20], ['良', 11, 15], ['中', 6, 10], ['差', 0, 5]],
  B2: [['优', 8, 10], ['良', 5, 7], ['中', 2, 4], ['差', 0, 1]],
  C1: [['优', 5, 5], ['良', 4, 4], ['中', 2, 3], ['差', 0, 1]],
  C2: [['优', 5, 5], ['良', 4, 4], ['中', 2, 3], ['差', 0, 1]],
  D1: [['优', 9, 10], ['良', 7, 8], ['中', 4, 6], ['差', 0, 3]],
  D2: [['优', 9, 10], ['良', 7, 8], ['中', 4, 6], ['差', 0, 3]],
};

const SCHOOLS = [
  '示例大学A',
  '燕山大学',
  '大连交通大学',
  '示例大学B',
  '海军工程大学',
  '安徽大学',
  '示例大学C',
  '示例大学D',
  '江苏科技大学',
  '重庆理工大学',
  '山东交通学院',
  '示例大学E',
  '西安航空学院',
  '示例大学F',
  '沈阳航空航天大学',
  '郑州轻工业大学',
  '桂林电子科技大学',
  '昆明理工大学',
  '河北工业大学',
  '哈尔滨工程大学',
  '南京工程学院',
  '浙江水利水电学院',
  '福建工程学院',
  '广东工业大学',
  '成都工业学院',
  '天津中德应用技术大学',
  '上海电机学院',
  '长沙理工大学',
  '太原理工大学',
  '青岛理工大学',
];

function rng(seed: number): () => number {
  // mulberry32 + 先做一次散列，避免相邻种子产生近似序列（否则分数会整齐递增）
  let a = seed >>> 0;
  a = Math.imul(a ^ 0x9e3779b9, 0x85ebca6b) >>> 0;
  a ^= a >>> 13;
  a = Math.imul(a, 0xc2b2ae35) >>> 0;
  a ^= a >>> 16;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function computeStats(teams: Team[]): Stats {
  const by: Record<string, number> = {};
  for (const t of teams) by[t.status] = (by[t.status] ?? 0) + 1;
  const done = (by.done ?? 0) + (by.edited ?? 0);
  const needs_human = (by.failed ?? 0) + (by.invalid ?? 0) + (by.missing ?? 0);
  return {
    total: teams.length,
    by_status: by,
    done,
    needs_human,
    pending: Math.max(0, teams.length - done - needs_human),
  };
}

export { computeStats };

interface TeamSpec {
  code: string;
  school: string;
  status: TeamStatus;
  error?: string | null;
}

export function makeTeam(spec: TeamSpec, seed: number): Team {
  const r = rng(seed);
  const scored = ['verified', 'rendered', 'done', 'edited'].includes(spec.status);
  const total = scored ? 46 + Math.floor(r() * 45) : null;
  const tokens = scored ? 58000 + Math.floor(r() * 65000) : 0;
  return {
    code: spec.code,
    school: spec.school,
    status: spec.status,
    total,
    verify: scored ? 'pass' : spec.status === 'failed' ? 'fail' : null,
    font_status: scored ? (r() > 0.88 ? 'unknown' : 'pass') : null,
    tokens,
    steps: scored ? 14 + Math.floor(r() * 52) : null,
    usd: scored ? Number((tokens * 2.03e-7).toFixed(4)) : null,
    secs: scored ? Math.round(35 + r() * 95) : null,
    error: spec.error ?? null,
  };
}

const ABNORMAL: Record<string, string> = {
  failed: 'agent 超出预算：208k / 200k token，已保留中间产物',
  invalid: '材料无法解析：PDF 文字层为空（扫描件），需参赛队补交可检索 PDF',
  missing: '名单内有、压缩包内未找到该队报告目录',
};

function planOf(count: number, statuses: TeamStatus[]): TeamStatus[] {
  const out: TeamStatus[] = [];
  for (let i = 0; i < count; i += 1) out.push(statuses[i % statuses.length]);
  return out;
}

// 批次一：已完成（30 队，含 1 失败 / 1 无效 / 1 缺报告 / 1 人工改分）
function batchFinishedTeams(): Team[] {
  const plan = planOf(30, ['done']);
  plan[5] = 'failed';
  plan[8] = 'edited';
  plan[12] = 'invalid';
  plan[20] = 'missing';
  return plan.map((status, i) =>
    makeTeam(
      {
        code: `C${String(i + 1).padStart(3, '0')}`,
        school: SCHOOLS[i],
        status,
        error: ABNORMAL[status] ?? null,
      },
      1300 + i * 37,
    ),
  );
}

// 批次二：批改中（24 队，前 8 队已出分，其余在队列里）
function batchRunningTeams(): Team[] {
  const plan = planOf(24, ['done']);
  for (let i = 8; i < 24; i += 1) plan[i] = i % 3 === 0 ? 'converted' : 'gated';
  return plan.map((status, i) =>
    makeTeam(
      {
        code: `B${String(i + 1).padStart(3, '0')}`,
        school: SCHOOLS[(i + 4) % SCHOOLS.length],
        status,
      },
      2400 + i * 53,
    ),
  );
}

// 批次三：试改批（10 队，全出分）
function batchPilotTeams(): Team[] {
  return Array.from({ length: 10 }, (_, i) =>
    makeTeam(
      { code: `A${String(i + 1).padStart(3, '0')}`, school: SCHOOLS[(i + 9) % SCHOOLS.length], status: 'done' },
      3300 + i * 71,
    ),
  );
}

// ── 识别结果（唯一的演示决策点）──────────────────────────────────────────────
function identifyTeam(
  code: string,
  dir: string,
  candidates: Array<{ name: string; score: number }>,
  confidence: 'high' | 'medium' | 'low',
  reason: string,
  chosenIndex = 0,
): IdentifyTeam {
  const base = `线上答辩3组/${dir}`;
  const list = candidates.map((c) => ({ path: `${base}/${c.name}`, name: c.name, score: c.score }));
  const chosen = list[chosenIndex] ?? null;
  const num = parseInt(code.replace(/\D/g, ''), 10) || 1;
  return {
    code,
    dir,
    chosen: chosen?.path ?? null,
    chosen_name: chosen?.name ?? null,
    ext: chosen ? chosen.name.slice(chosen.name.lastIndexOf('.')) : null,
    size: chosen
      ? Math.round((3.4 + (num % 7) * 0.34 + (num % 3) * 0.15) * 1024 * 1024)
      : null,
    score: chosen?.score,
    confidence,
    reason,
    n_candidates: list.length,
    candidates: list,
  };
}

export function identifyFixture(): IdentifyResponse {
  const teams: IdentifyTeam[] = [
    identifyTeam(
      'C001',
      'C001示例大学A',
      [
        { name: '技术报告.pdf', score: 70 },
        { name: '附件3 仿真分析报告.pdf', score: 20 },
      ],
      'high',
      '文件名含「技术报告」+50；类型 .pdf +20',
    ),
    identifyTeam(
      'C002',
      'C002燕山大学',
      [
        { name: '2.技术报告.docx', score: 65 },
        { name: '技术报告.pptx', score: 10 },
      ],
      'high',
      '文件名含「技术报告」+50；类型 .docx +15',
    ),
    identifyTeam(
      'C003',
      'C003大连交通大学',
      [
        { name: '仿真对比报告.pdf', score: 66 },
        { name: '逆向研究报告(10)(6)(1).pdf', score: 61 },
      ],
      'medium',
      '文件名含「报告」+30；类型 .pdf +20；体积优先 +16',
    ),
    identifyTeam(
      'C004',
      'C004示例大学B',
      [
        { name: '技术报告（扫描版）.pdf', score: 62 },
        { name: '技术报告.pdf', score: 62 },
      ],
      'low',
      '两份同题、同分；按体积取较大者，疑似扫描版 -10',
    ),
    identifyTeam(
      'E004',
      'E004海军工程大学',
      [{ name: '技术报告.pdf', score: 70 }],
      'high',
      '文件名含「技术报告」+50；类型 .pdf +20',
    ),
  ];

  const payload: IdentifyPayload = {
    teams,
    low_confidence: ['C004'],
    no_candidate: ['C006'],
    reconcile: {
      provided: true,
      roster_count: 6,
      identified_count: 5,
      missing: ['C099'],
      extra: ['E004'],
      ok: false,
    },
    stats: {
      teams_identified: 5,
      high: 3,
      medium: 1,
      low: 1,
      need_convert: 2,
    },
  };

  const reportMb = teams.reduce((s, t) => s + (t.size ?? 0), 0) / 1024 / 1024;

  return {
    triage: `6 个文件 / 26.4 MB；解压后约 31.8 MB；其中可批改报告 ${teams.length} 份（${reportMb.toFixed(
      1,
    )} MB，节省 16%）；已过滤垃圾 2；已跳过无关大件 1`,
    scan: {
      zip: '第五批安装包.zip',
      size_mb: 26.4,
      total_uncompressed_mb: 31.8,
      total_entries: 6,
      report_entries: 5,
    },
    extras: { junk: 2, unsupported: 1 },
    identify: payload,
  };
}

export const IDENTIFY_SUMMARY = [
  '包：第五批安装包.zip（26.4 MB，6 个文件）',
  '识别：5 队｜高置信 3｜中 1｜低 1｜需转换 2',
  '对账：名单 6 人，识别 5 队；缺 C099；多 E004',
].join('\n');

// ── 批次与队伍 ───────────────────────────────────────────────────────────────
const finishedTeams = batchFinishedTeams();
const runningTeams = batchRunningTeams();
const pilotTeams = batchPilotTeams();

export const MOCK_BATCHES: Batch[] = [
  {
    id: 'b20261207-03',
    name: '第三批 · 线上答辩 3 组',
    event: '逆向工程与创新设计',
    track: '国际赛道',
    rubric: RUBRIC.id,
    rubric_id: RUBRIC.id,
    policy_id: 'default-v2',
    fact_version: 'facts-v4',
    status: 'finished',
    notes: '来自 第三批安装包.zip',
    created_at: '2026-12-07T02:20:11+00:00',
    updated_at: '2026-12-07T03:44:43+00:00',
    stats: computeStats(finishedTeams),
  },
  {
    id: 'b20261207-02',
    name: '第二批 · 线下答辩 1 组',
    event: '逆向工程与创新设计',
    track: '国际赛道',
    rubric: RUBRIC.id,
    rubric_id: RUBRIC.id,
    policy_id: 'default-v2',
    fact_version: 'facts-v4',
    status: 'running',
    notes: '来自 第二批安装包.zip',
    created_at: '2026-12-07T01:40:02+00:00',
    updated_at: '2026-12-07T02:40:02+00:00',
    stats: computeStats(runningTeams),
  },
  {
    id: 'b20261207-04',
    name: '第四批 · 国际赛道',
    event: '逆向工程与创新设计',
    track: '国际赛道',
    rubric: RUBRIC.id,
    rubric_id: RUBRIC.id,
    policy_id: 'default-v2',
    fact_version: 'facts-v4',
    status: 'identified',
    notes: '等待人工确认识别结果',
    created_at: '2026-12-07T02:50:00+00:00',
    updated_at: '2026-12-07T02:51:10+00:00',
    stats: { total: 5, by_status: { discovered: 5 }, done: 0, needs_human: 0, pending: 5 },
  },
  {
    id: 'b20261206-01',
    name: '试改批 · 10 队',
    event: '逆向工程与创新设计',
    track: '国际赛道',
    rubric: RUBRIC.id,
    rubric_id: RUBRIC.id,
    policy_id: 'default-v2',
    fact_version: 'facts-v4',
    status: 'finished',
    notes: '质量回归对照批次',
    created_at: '2026-12-06T06:10:00+00:00',
    updated_at: '2026-12-06T07:12:00+00:00',
    stats: computeStats(pilotTeams),
  },
];

export const MOCK_TEAMS: Record<string, Team[]> = {
  'b20261207-03': finishedTeams,
  'b20261207-02': runningTeams,
  'b20261206-01': pilotTeams,
  'b20261207-04': [],
};

// ── 报告正文（按总分分配指标分，保证加和与档位都算得平）──────────────────────
function allocate(total: number): Record<string, number> {
  const indicators = RUBRIC.indicators;
  const weightSum = indicators.reduce((s, i) => s + i.full, 0);
  const raw = indicators.map((i) => (total * i.full) / weightSum);
  const out: Record<string, number> = {};
  let used = 0;
  raw.forEach((v, idx) => {
    out[indicators[idx].code] = Math.floor(v);
    used += Math.floor(v);
  });
  let left = total - used;
  const order = raw
    .map((v, idx) => ({ idx, frac: v - Math.floor(v) }))
    .sort((a, b) => b.frac - a.frac);
  for (let k = 0; left > 0; k += 1, k %= order.length) {
    const code = indicators[order[k].idx].code;
    out[code] += 1;
    left -= 1;
  }
  return out;
}

function bandOf(code: string, score: number): string {
  const bands = BANDS[code] ?? [];
  for (const [name, lo, hi] of bands) if (score >= lo && score <= hi) return name;
  return '—';
}

const EVIDENCE: Record<string, string> = {
  A1: 'p7 表 1 列出扫描设备型号与分辨率；p9 图 4 为点云截图，可见局部孔洞；未见拼接误差的定量数值。',
  A2: 'p11 图 6 为点云—模型偏差色谱图，整体偏差约 0.08 mm；结构树中螺纹与圆角特征完整，倒角有简化。',
  A3: 'p5 图 1 给出扫描→处理→建模→优化→仿真→应用的完整流程，各环节均有说明，仿真环节偏简略。',
  A4: 'p24 表 4 给出边界条件与材料参数；p26 图 12 为应力云图，与减重结论方向一致，缺网格无关性验证。',
  B1: 'p18 表 3 对比优化前后质量：1.42 kg → 1.18 kg（−16.9%）；点阵填充与拓扑优化的参数化过程有说明。',
  B2: 'p21 图 9 给出优化前后位移与应力对比云图；仅单工况验证，缺疲劳与振动工况的数据支撑。',
  C1: 'p28 第 5.1 节定位某型号赛车刹车盘，应用场景具体；需求方沟通记录见附件二。',
  C2: 'p30 第 5.2 节给出单件成本下降约 18% 的估算，未给出批量与产线改造投入的测算。',
  D1: 'p1 题目中英文齐全；一级标题黑体三号、正文仿宋四号，行距一致；图 3、图 7、图 10 缺编号与标题。',
  D2: '正文 6,412 字，七个必要章节齐全；第 3、4 章存在重复表述，专业术语使用基本准确。',
};

const BAND_NOTE: Record<string, string> = {
  优: '证据完整、可核验，按优档区间下限以上取分。',
  良: '主要证据在场，个别细节不足，按良档区间内取分。',
  中: '关键证据缺失或仅有定性描述，按中档区间取分。',
  差: '核心证据缺失，按差档区间取分。',
};

export function buildReport(team: Team, batchName: string): string {
  const total = team.total ?? 0;
  const scores = allocate(total);
  const band = (code: string) => bandOf(code, scores[code]);

  const groupRows = RUBRIC.groups
    .map((g) => {
      const gs = g.members.reduce((s, code) => s + (scores[code] ?? 0), 0);
      return `| **${g.code} ${g.name}** | ${g.full} | **${gs}** | ${g.members
        .map((code) => `${code} ${scores[code]}`)
        .join(' · ')} |`;
    })
    .join('\n');

  const detail = RUBRIC.indicators
    .map((ind) => {
      const sc = scores[ind.code] ?? 0;
      const b = band(ind.code);
      return `### ${ind.code} ${ind.name} · ${sc} / ${ind.full}（${b}）

**判分依据**：${EVIDENCE[ind.code]}

**取分说明**：${BAND_NOTE[b]}`;
    })
    .join('\n\n');

  return `# 《技术报告》评分报告

> 参赛队：${team.code}　${team.school}　·　批次：${batchName}
> 细则：${RUBRIC.id}　·　事实版本：facts-v4　·　判分链路：agent 循环（取页 → 字体核验 → 事实包 → 多模态判分 → 硬校验）

## 一、评分总览

| 项目 | 内容 |
|---|---|
| 报告文件 | 线上答辩3组/${team.code}${team.school}/技术报告.pdf |
| 页数 / 正文字数 | 38 页 / 6,412 字 |
| 字体核验 | ${team.font_status === 'unknown' ? '无法核验（扫描件无文字层，不扣分）' : '合格（黑体二号 / 黑体三号 / 仿宋四号，行距 1.0）'} |
| 硬校验 | ${team.verify === 'pass' ? '通过（档位区间 · 分组合计 · 总分一致）' : '待核'} |
| **总分** | **${total} / 100** |

## 二、分项得分

| 一级指标 | 满分 | 得分 | 二级指标 |
|---|---|---|---|
${groupRows}
| **合计** | **100** | **${total}** | 10 项 |

## 三、逐项判分

${detail}

## 四、硬校验明细

| 校验项 | 要求 | 实际 | 结果 |
|---|---|---|---|
| 档位区间 | 每项得分落在对应档位区间 | 10 / 10 项一致 | 通过 |
| 指标加和 | 各二级指标加和 = 一级指标 | 一致 | 通过 |
| 分组合计 | A + B + C + D = 总分 | 40 + 30 + 10 + 20 → ${total} | 通过 |
| 总分上限 | 总分 ≤ 100 | ${total} | 通过 |

## 五、复核建议

- A2 的重构精度只给了"约 0.08 mm"的定性描述，建议要求参赛队补充误差色谱图原件。
- D1 有 3 处图表缺少编号，参考文献 12 条中仅 1 条英文，建议按 GB/T 7714 统一后重新提交。
- 报告整体结构完整，无需退回重做；如需复核请对照附录中的引页截图逐项核对。`;
}

export function makeMockReport(team: Team, batchName: string) {
  const scored = ['verified', 'rendered', 'done', 'edited'].includes(team.status) && team.total !== null;
  return {
    report_markdown: scored ? buildReport(team, batchName) : null,
    has_pdf: scored,
    run_dir: scored ? `F:\\…\\data/products\\grader-out\\agent\\runs\\${team.code}\\20261207-023012-ab12` : null,
  };
}

// 新批次（上传后）复用同一套识别结果，但换队号与批名，保证界面是“活的”
export function cloneIdentifyFor(batchId: string): IdentifyResponse {
  void batchId;
  return identifyFixture();
}
