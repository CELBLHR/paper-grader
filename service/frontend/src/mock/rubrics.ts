import type {
  BandRange,
  RubricAvailableCheck,
  RubricCheck,
  RubricCriteria,
  RubricDeleteResult,
  RubricDetail,
  RubricFontExpect,
  RubricGroup,
  RubricImportMeta,
  RubricIndicator,
  RubricSource,
  RubricStatus,
  RubricStructure,
  RubricSummary,
  RubricUnmappedRule,
  RubricUpdate,
  RubricValidation,
} from '../types';
import { ApiError } from '../lib/apiError';

// ─────────────────────────────────────────────────────────────────────────────
// 演示模式的评分细则（契约 B，2026-12-15）。
// 目的：真实后端就绪前，用同一份 JSON 契约跑通
// 「导入 → 确认页轻纠偏 → 实时校验 → 确认入库 → 新建批次可选」。
// 这里只是前端演示用的最小校验器，不代表 grader 的校验实现。
// ─────────────────────────────────────────────────────────────────────────────

const BASE_BANDS = ['优', '良', '中', '差'];

interface IndicatorDef {
  code: string;
  group: string;
  name: string;
  full: number;
  ranges: Array<[string, number, number]>;
}

const INDICATOR_DEFS: IndicatorDef[] = [
  { code: 'A1', group: 'A', name: '数据采集方案与质量', full: 12, ranges: [['优', 10, 12], ['良', 7, 9], ['中', 4, 6], ['差', 0, 3]] },
  { code: 'A2', group: 'A', name: '模型重构的准确性与规范性', full: 14, ranges: [['优', 12, 14], ['良', 9, 11], ['中', 5, 8], ['差', 0, 4]] },
  { code: 'A3', group: 'A', name: '流程的完整性与专业性', full: 10, ranges: [['优', 9, 10], ['良', 7, 8], ['中', 4, 6], ['差', 0, 3]] },
  { code: 'A4', group: 'A', name: '仿真验证质量', full: 4, ranges: [['优', 4, 4], ['良', 3, 3], ['中', 2, 2], ['差', 0, 1]] },
  { code: 'B1', group: 'B', name: '设计优化与再创新程度', full: 20, ranges: [['优', 16, 20], ['良', 11, 15], ['中', 6, 10], ['差', 0, 5]] },
  { code: 'B2', group: 'B', name: '创新验证与数据支撑', full: 10, ranges: [['优', 8, 10], ['良', 5, 7], ['中', 2, 4], ['差', 0, 1]] },
  { code: 'C1', group: 'C', name: '需求契合度与应用场景', full: 5, ranges: [['优', 5, 5], ['良', 4, 4], ['中', 2, 3], ['差', 0, 1]] },
  { code: 'C2', group: 'C', name: '推广价值与效益分析', full: 5, ranges: [['优', 5, 5], ['良', 4, 4], ['中', 2, 3], ['差', 0, 1]] },
  { code: 'D1', group: 'D', name: '格式规范', full: 10, ranges: [['优', 9, 10], ['良', 7, 8], ['中', 4, 6], ['差', 0, 3]] },
  { code: 'D2', group: 'D', name: '内容完整性与质量', full: 10, ranges: [['优', 9, 10], ['良', 7, 8], ['中', 4, 6], ['差', 0, 3]] },
];

const GROUPS: RubricGroup[] = [
  { code: 'A', name: '技术方案', full: 40, members: ['A1', 'A2', 'A3', 'A4'] },
  { code: 'B', name: '创新性', full: 30, members: ['B1', 'B2'] },
  { code: 'C', name: '应用价值', full: 10, members: ['C1', 'C2'] },
  { code: 'D', name: '撰写文本质量与规范', full: 20, members: ['D1', 'D2'] },
];

const CRITERIA_BASE: RubricCriteria = {
  A1: {
    优: '详细说明扫描设备与扫描策略，能处理高反光、深孔等难点；点云完整、噪声少、拼接精度高，附扫描照片与点云截图。',
    良: '设备与扫描策略说明基本完整，数据基本满足建模需求，存在少量噪点或拼接误差。',
    中: '方案说明简略，数据存在明显缺失或噪声，需大量人工干预。',
    差: '方案粗糙，数据严重缺失或无法使用。',
  },
  A2: {
    优: '详细描述曲面重构方法，重构精度有定量数据（如整体误差≤0.05 mm），结构树清晰、特征完整，附误差色谱图。',
    良: '重构方法描述清楚，主要特征还原，局部细节有简化，精度数据基本可靠。',
    中: '方法描述简略，关键特征缺失较多，无精度分析。',
    差: '模型严重失真，或无法从数据生成有效模型。',
  },
  A3: {
    优: '全流程（扫描→处理→建模→优化→仿真→应用）逻辑清晰，每个环节均有详细描述，方法先进规范。',
    良: '流程完整，各环节均有体现，方法常规有效。',
    中: '流程基本完整，个别环节薄弱或方法描述不清。',
    差: '流程缺失多个环节或描述混乱。',
  },
  A4: {
    优: '仿真边界条件、材料参数、网格划分设置合理，结果与优化结论匹配，有对比数据支撑。',
    良: '仿真基本合理，与优化结论匹配，但存在简化。',
    中: '仿真与优化结论匹配一般，依据不足。',
    差: '仿真错误、缺失或与优化无关联。',
  },
  B1: {
    优: '在精准复原基础上有显著性能提升（如减重≥15%）、结构改进或功能拓展，参数化调整过程明确，技术难度高。',
    良: '有明确的优化改进设计，具有一定创新性，改进方案合理，技术难度适中。',
    中: '仅做简单修改或外观调整，创新性不足，改进方案缺乏充分依据。',
    差: '仅为单纯复制，无任何创新优化设计。',
  },
  B2: {
    优: '每项创新点均有仿真或理论验证数据，优化前后对比清晰，验证方法科学合理。',
    良: '有验证但不够充分，或仅有定性描述。',
    中: '验证简单粗糙，与创新点关联弱。',
    差: '无任何验证。',
  },
  C1: {
    优: '精准定位明确的产业或社会需求，应用场景具体、真实，解决方案与需求高度契合。',
    良: '有明确的潜在应用场景，契合度较好。',
    中: '应用场景设想较为空泛，需求分析不具体。',
    差: '无实际应用价值或与需求脱节。',
  },
  C2: {
    优: '推广路径清晰可行，有经济效益或社会效益的定量估算，数据来源可靠。',
    良: '有基本推广思路和效益分析，但不够深入。',
    中: '推广和效益分析简单，缺乏量化数据。',
    差: '无推广或效益分析。',
  },
  D1: {
    优: '题目中英文，黑体二号标题、黑体三号一级标题、仿宋四号正文，行距统一；图表均有编号标题；参考文献格式统一且含英文文献。',
    良: '有 1–2 项格式不符合要求，大部分图表有编号标题，参考文献格式基本统一。',
    中: '多项格式错误，图表无编号标题，参考文献格式错误。',
    差: '格式严重错误且排版混乱。',
  },
  D2: {
    优: '正文≥4000 字，七个必要章节齐全，语言流畅准确，条理清楚。',
    良: '正文≥4000 字，必要章节齐全，语言基本通顺。',
    中: '正文不足 4000 字，缺 1–2 个章节，表达问题较多。',
    差: '正文不足 4000 字，缺 3 个及以上章节，逻辑混乱。',
  },
};

const FONT_EXPECT_FULL: RubricFontExpect[] = [
  { role: 'title', family: '黑体', size_pt: 22, label: '二号' },
  { role: 'heading1', family: '黑体', size_pt: 16, label: '三号' },
  { role: 'body', family: '仿宋', size_pt: 14, label: '四号' },
];
const FONT_EXPECT_BODY: RubricFontExpect[] = [
  { role: 'body', family: '仿宋', size_pt: 14, label: '四号' },
];

function baseStructure(): RubricStructure {
  const indicators: RubricIndicator[] = INDICATOR_DEFS.map((d) => ({
    code: d.code,
    group: d.group,
    name: d.name,
    full: d.full,
    bands: Object.fromEntries(
      d.ranges.map(([band, lo, hi]) => [band, [lo, hi] as BandRange]),
    ) as Record<string, BandRange>,
  }));
  return {
    bands: [...BASE_BANDS],
    score_integer: true,
    groups: GROUPS.map((g) => ({ ...g, members: [...g.members] })),
    indicators,
  };
}

function baseChecks(fontExpect: RubricFontExpect[]): RubricCheck[] {
  return [
    {
      id: 'body_wordcount',
      type: 'text_length',
      desc: '正文字数 ≥4000',
      target: 'body',
      op: '>=',
      value: 4000,
      feeds: ['D2'],
      enabled: true,
    },
    {
      id: 'font_profile',
      type: 'pdf_font_profile',
      desc: '正文字体要求仿宋四号',
      expect: structuredClone(fontExpect),
      feeds: ['D1'],
      enabled: true,
    },
  ];
}

/** available_checks：白名单内可一键追加的检查项模板 */
const AVAILABLE_CHECKS: RubricAvailableCheck[] = [
  {
    type: 'text_length',
    label: '正文字数阈值',
    desc: '按 Word 口径统计正文字数，±15% 死区',
    default_item: {
      id: 'body_wordcount',
      type: 'text_length',
      desc: '正文字数 ≥4000',
      target: 'body',
      op: '>=',
      value: 4000,
      feeds: ['D2'],
      enabled: true,
    },
  },
  {
    type: 'pdf_font_profile',
    label: '正文字体字号',
    desc: '从 PDF/DOCX 提取正文主体字体与字号，扫描件自动 unknown 不扣分',
    default_item: {
      id: 'font_profile',
      type: 'pdf_font_profile',
      desc: '正文字体要求仿宋四号',
      expect: structuredClone(FONT_EXPECT_BODY),
      feeds: ['D1'],
      enabled: true,
    },
  },
];

const UNMAPPED_BASE: RubricUnmappedRule[] = [
  { indicator: 'D1', rule: '1 倍行间距', reason: '暂无程序硬核验工具，由 AI 语义/视觉把握' },
  { indicator: 'D1', rule: '参考文献至少 1 篇英文', reason: '暂无程序硬核校验工具，由 AI 读文把握' },
];

interface RubricRecord {
  name: string;
  source: RubricSource;
  status: RubricStatus;
  source_file: string;
  rubric: RubricDocumentLite;
  validation: RubricValidation;
  unmapped_rules: RubricUnmappedRule[];
  has_source_pdf: boolean;
  human_markdown: string;
  used_batches: number;
  created_at: string;
  updated_at: string;
}

// 与契约 B.3 的 rubric 字段一致（这里只取前端/演示用到的字段）
interface RubricDocumentLite {
  id: string;
  event: string;
  track: string;
  doc_type: string;
  edition: string;
  total: number;
  policy_ref: string;
  structure: RubricStructure;
  criteria: RubricCriteria;
  checks: RubricCheck[];
}

function enabled(c: RubricCheck): boolean {
  return c.enabled !== false;
}

function checkSummary(c: RubricCheck): string {
  const base = c.desc || c.type || c.id;
  const feeds = c.feeds?.length ? ` (${c.feeds.join('、')})` : '';
  return `${base}${feeds}`;
}

function checksSummary(checks: RubricCheck[]): string[] {
  return checks.filter(enabled).map(checkSummary);
}

function renderHumanMarkdown(
  name: string,
  r: RubricDocumentLite,
  validation: RubricValidation,
  unmapped: RubricUnmappedRule[],
): string {
  const cell = (s: unknown) => String(s ?? '').replace(/\|/g, '\\|').replace(/\n+/g, ' ');
  const byCode = new Map(r.structure.indicators.map((i) => [i.code, i]));

  const groupRows = r.structure.groups
    .map((g) => {
      const members = g.members
        .map((code) => {
          const ind = byCode.get(code);
          return ind ? `${ind.code} ${ind.name}（${ind.full} 分）` : `${code}（未找到）`;
        })
        .join('；');
      return `| ${g.code} ${cell(g.name)} | ${g.full} | ${cell(members)} |`;
    })
    .join('\n');

  const criteriaSections = r.structure.indicators
    .map((ind) => {
      const crit = r.criteria?.[ind.code] ?? {};
      const rows = r.structure.bands
        .map((band) => {
          const range = ind.bands?.[band];
          const rangeText = range
            ? range[0] === range[1]
              ? `${range[0]}`
              : `${range[0]}–${range[1]}`
            : '未配置';
          return `| ${band} | ${rangeText} | ${cell(crit[band] ?? '（未填写判据）')} |`;
        })
        .join('\n');
      return `### ${ind.code} ${ind.name}（满分 ${ind.full}）

| 档位 | 区间 | 判据原文 |
|---|---|---|
${rows}`;
    })
    .join('\n\n');

  const checkRows = r.checks.length
    ? r.checks
        .map((c) => {
          const params: string[] = [];
          if (c.type === 'text_length') params.push(`${c.target ?? 'body'} ${c.op ?? '>='} ${c.value ?? '?'}`);
          if (c.type === 'pdf_font_profile') {
            const expects = (c.expect ?? [])
              .map((e) => `${e.role ?? ''} ${e.family ?? ''} ${e.size_pt ?? ''}pt`.trim())
              .join('；');
            params.push(expects || '未配置字体参数');
          }
          if (c.feeds?.length) params.push(`影响 ${c.feeds.join('、')}`);
          return `| ${cell(c.desc || c.id)} | ${c.type} | ${enabled(c) ? '启用' : '已停用'} | ${cell(
            params.join('；'),
          )} |`;
        })
        .join('\n')
    : '';

  const checksBlock = checkRows
    ? `| 检查项 | 类型 | 状态 | 参数 |
|---|---|---|---|
${checkRows}`
    : '_本细则未配置程序硬校验项。_';

  const unmappedBlock =
    unmapped.length > 0
      ? unmapped
          .map((u) => `- **${u.indicator}**：${u.rule} —— ${u.reason}`)
          .join('\n')
      : '_无未覆盖条款。_';

  const validationLine = validation.ok
    ? `通过${validation.warnings.length ? `（${validation.warnings.length} 条提醒）` : ''}`
    : `未通过（${validation.errors.length} 处错误）`;

  return `# ${name}

> ${r.event} · ${r.track} · ${r.edition} ｜ 总分 ${r.total} ｜ 细则 ${r.id} ｜ 策略 ${r.policy_ref}

## 一、指标结构

| 一级指标 | 满分 | 二级指标 |
|---|---|---|
${groupRows}
| **合计** | **${r.total}** |  |

## 二、档位判据

${criteriaSections}

## 三、程序硬校验（确定性检查）

${checksBlock}

## 四、未覆盖条款（不进入硬校验，由 AI 语义/视觉把握）

${unmappedBlock}

## 五、校验状态

${validationLine}。
`;
}

function validateMockRubric(r: RubricDocumentLite): RubricValidation {
  const errors: string[] = [];
  const warnings: string[] = [];
  const s = r.structure;
  const byCode = new Map(s.indicators.map((i) => [i.code, i]));

  if (!Array.isArray(s.bands) || s.bands.length === 0) errors.push('structure.bands 不能为空');

  let totalSum = 0;
  for (const g of s.groups) {
    totalSum += g.full;
    let sum = 0;
    let skipSum = false;
    for (const code of g.members) {
      const ind = byCode.get(code);
      if (!ind) {
        errors.push(`${g.code} ${g.name}: 成员指标 ${code} 不存在`);
        skipSum = true;
        continue;
      }
      if (ind.group !== g.code) {
        errors.push(`${ind.code} ${ind.name}: 所属分组 ${ind.group} 与 ${g.code} 不一致`);
      }
      sum += ind.full;
    }
    if (!skipSum && sum !== g.full) {
      errors.push(`${g.code} ${g.name}: 下级加和 ${sum} != full ${g.full}`);
    }
  }
  for (const ind of s.indicators) {
    if (!s.groups.some((g) => g.members.includes(ind.code))) {
      errors.push(`${ind.code} ${ind.name}: 未挂到任何一级指标`);
    }
  }
  if (totalSum !== r.total) errors.push(`一级指标合计 ${totalSum} != total ${r.total}`);

  for (const ind of s.indicators) {
    const ranges: Array<[string, number, number]> = [];
    for (const band of s.bands) {
      const range = ind.bands?.[band];
      if (!Array.isArray(range) || range.length !== 2) {
        errors.push(`${ind.code} ${ind.name}: 缺少档位「${band}」的区间`);
        continue;
      }
      const [lo, hi] = range;
      if (!Number.isFinite(lo) || !Number.isFinite(hi)) {
        errors.push(`${ind.code} ${ind.name}: 档位「${band}」区间不是数字`);
        continue;
      }
      if (s.score_integer && (!Number.isInteger(lo) || !Number.isInteger(hi))) {
        errors.push(`${ind.code} ${ind.name}: 档位「${band}」区间必须为整数`);
      }
      if (lo > hi) errors.push(`${ind.code} ${ind.name}: 档位「${band}」区间 ${lo}-${hi} 下界大于上界`);
      if (lo < 0 || hi > ind.full) {
        errors.push(`${ind.code} ${ind.name}: 档位「${band}」区间 ${lo}-${hi} 超出 0-${ind.full}`);
      }
      ranges.push([band, lo, hi]);
    }
    for (const key of Object.keys(ind.bands ?? {})) {
      if (!s.bands.includes(key)) errors.push(`${ind.code} ${ind.name}: 存在未定义的档位「${key}」`);
    }
    if (ranges.length === s.bands.length && s.bands.length > 0) {
      const sorted = ranges.slice().sort((a, b) => a[1] - b[1]);
      let expect = 0;
      let coverageOk = true;
      for (const [band, lo, hi] of sorted) {
        if (lo !== expect) {
          coverageOk = false;
          if (lo > expect) {
            errors.push(
              `${ind.code} ${ind.name}: 0-${ind.full} 区间在 ${expect}-${lo - 1} 处有缺口`,
            );
          } else {
            errors.push(`${ind.code} ${ind.name}: 档位「${band}」区间 ${lo}-${hi} 与前档重叠`);
          }
          if (hi >= expect) expect = hi + 1;
        } else {
          expect = hi + 1;
        }
      }
      if (coverageOk && expect - 1 !== ind.full) {
        errors.push(
          `${ind.code} ${ind.name}: 档位区间未覆盖到满分 ${ind.full}（最高到 ${expect - 1}）`,
        );
      }
    }
    const crit = r.criteria?.[ind.code];
    if (!crit) {
      errors.push(`${ind.code} ${ind.name}: 缺少档位判据`);
    } else {
      for (const band of s.bands) {
        if (!crit[band] || !crit[band].trim()) {
          errors.push(`${ind.code} ${ind.name}: 档位「${band}」判据为空`);
        }
      }
    }
  }

  if (!Array.isArray(r.checks)) {
    errors.push('checks 必须为数组');
  } else {
    for (const c of r.checks) {
      if (!c.id) errors.push('检查项缺少 id');
      if (!c.type) errors.push(`检查项 ${c.id || '?'} 缺少 type`);
      if (c.enabled === false) {
        warnings.push(`检查项「${c.desc || c.id}」已关闭，不参与硬校验`);
      }
    }
  }

  return { ok: errors.length === 0, errors, warnings };
}

function makeRecord(input: {
  name: string;
  event: string;
  track: string;
  edition: string;
  source: RubricSource;
  status: RubricStatus;
  sourceFile: string;
  usedBatches: number;
  hasSourcePdf: boolean;
  fontExpect: RubricFontExpect[];
  unmapped: RubricUnmappedRule[];
  createdAt: string;
  updatedAt: string;
  id?: string;
  total?: number;
}): RubricRecord {
  const id = input.id ?? nextRubricId();
  const rubric: RubricDocumentLite = {
    id,
    event: input.event,
    track: input.track,
    doc_type: '技术报告',
    edition: input.edition,
    total: input.total ?? 100,
    policy_ref: 'default-v2',
    structure: baseStructure(),
    criteria: structuredClone(CRITERIA_BASE),
    checks: baseChecks(input.fontExpect),
  };
  const validation = validateMockRubric(rubric);
  const record: RubricRecord = {
    name: input.name,
    source: input.source,
    status: input.status,
    source_file: input.sourceFile,
    rubric,
    validation,
    unmapped_rules: structuredClone(input.unmapped),
    has_source_pdf: input.hasSourcePdf,
    human_markdown: '',
    used_batches: input.usedBatches,
    created_at: input.createdAt,
    updated_at: input.updatedAt,
  };
  record.human_markdown = renderHumanMarkdown(
    record.name,
    record.rubric,
    record.validation,
    record.unmapped_rules,
  );
  return record;
}

const records: RubricRecord[] = [
  makeRecord({
    id: 'intl-2026-r1',
    name: '国际赛道 · 逆向工程与创新设计 · 技术报告 · 2026',
    event: '逆向工程与创新设计竞赛',
    track: '国际赛道',
    edition: '2026',
    source: 'builtin',
    status: 'active',
    sourceFile: 'intl-2026-r1.yaml',
    usedBatches: 4,
    hasSourcePdf: false,
    fontExpect: FONT_EXPECT_FULL,
    unmapped: [],
    createdAt: '2026-11-25T00:00:00+00:00',
    updatedAt: '2026-11-25T00:00:00+00:00',
  }),
  makeRecord({
    id: 'r20261215-01',
    name: '福建赛区 · 2026 技术报告',
    event: '逆向工程与创新设计竞赛',
    track: '福建赛区',
    edition: '2026',
    source: 'imported',
    status: 'active',
    sourceFile: '技术报告评分细则.pdf',
    usedBatches: 0,
    hasSourcePdf: true,
    fontExpect: FONT_EXPECT_BODY,
    unmapped: UNMAPPED_BASE,
    createdAt: '2026-12-15T08:30:00+00:00',
    updatedAt: '2026-12-15T08:32:10+00:00',
  }),
  makeRecord({
    id: 'r20261215-02',
    name: '江苏赛区 · 2026 技术报告',
    event: '逆向工程与创新设计竞赛',
    track: '江苏赛区',
    edition: '2026',
    source: 'imported',
    status: 'draft',
    sourceFile: '江苏赛区技术报告评分细则.pdf',
    usedBatches: 0,
    hasSourcePdf: true,
    fontExpect: FONT_EXPECT_BODY,
    unmapped: UNMAPPED_BASE,
    createdAt: '2026-12-15T09:10:00+00:00',
    updatedAt: '2026-12-15T09:12:00+00:00',
  }),
  makeRecord({
    id: 'r20261210-01',
    name: '2025 技术报告（示例赛区）',
    event: '逆向工程与创新设计竞赛',
    track: '示例赛区',
    edition: '2025',
    source: 'imported',
    status: 'archived',
    sourceFile: '2025技术报告评分细则.pdf',
    usedBatches: 1,
    hasSourcePdf: true,
    fontExpect: FONT_EXPECT_BODY,
    unmapped: UNMAPPED_BASE,
    createdAt: '2026-12-10T03:00:00+00:00',
    updatedAt: '2026-12-10T04:20:00+00:00',
  }),
];

let seq = 2;

function nextRubricId(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, '0');
  const stamp = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}`;
  let n = seq + 1;
  let id = `r${stamp}-${p(n)}`;
  while (records.some((r) => r.rubric.id === id)) {
    n += 1;
    id = `r${stamp}-${p(n)}`;
  }
  seq = n;
  return id;
}

function summaryOf(rec: RubricRecord): RubricSummary {
  return {
    id: rec.rubric.id,
    name: rec.name,
    event: rec.rubric.event,
    track: rec.rubric.track,
    edition: rec.rubric.edition,
    total: rec.rubric.total,
    policy_id: rec.rubric.policy_ref,
    source: rec.source,
    status: rec.status,
    source_file: rec.source_file,
    valid: rec.validation.ok,
    checks_summary: checksSummary(rec.rubric.checks),
    used_batches: rec.used_batches,
    created_at: rec.created_at,
    updated_at: rec.updated_at,
  };
}

function detailOf(rec: RubricRecord): RubricDetail {
  return structuredClone({
    meta: summaryOf(rec),
    rubric: rec.rubric,
    validation: rec.validation,
    unmapped_rules: rec.unmapped_rules,
    available_checks: AVAILABLE_CHECKS,
    has_source_pdf: rec.has_source_pdf,
    human_markdown: rec.human_markdown,
  });
}

function getRec(id: string): RubricRecord {
  const rec = records.find((r) => r.rubric.id === id);
  if (!rec) throw new ApiError('评分细则不存在', 404);
  return rec;
}

export function mockListRubrics(status?: RubricStatus | 'all'): RubricSummary[] {
  const filtered = status && status !== 'all' ? records.filter((r) => r.status === status) : records;
  return filtered
    .slice()
    .sort((a, b) => {
      if (a.source !== b.source) return a.source === 'builtin' ? -1 : 1;
      return a.created_at < b.created_at ? 1 : -1;
    })
    .map((r) => structuredClone(summaryOf(r)));
}

export function mockGetRubric(id: string): RubricDetail {
  return detailOf(getRec(id));
}

export function mockImportRubric(input: {
  fileName: string;
  meta?: RubricImportMeta;
}): RubricDetail {
  const edition = input.meta?.edition?.trim() || String(new Date().getFullYear());
  const track = input.meta?.track?.trim() || '未指定赛区';
  const event = input.meta?.event?.trim() || '逆向工程与创新设计竞赛';
  const name = input.meta?.name?.trim() || `${track} · ${edition} 技术报告`;
  const rec = makeRecord({
    name,
    event,
    track,
    edition,
    source: 'imported',
    status: 'draft',
    sourceFile: input.fileName,
    usedBatches: 0,
    hasSourcePdf: true,
    fontExpect: FONT_EXPECT_BODY,
    unmapped: UNMAPPED_BASE,
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
  });
  records.unshift(rec);
  return detailOf(rec);
}

export function mockUpdateRubric(id: string, patch: RubricUpdate): RubricDetail {
  const rec = getRec(id);
  if (rec.status !== 'draft') {
    throw new ApiError('只有待确认（draft）状态的细则可以修改', 400);
  }
  if (patch.name !== undefined) rec.name = String(patch.name);
  if (patch.event !== undefined) rec.rubric.event = String(patch.event);
  if (patch.track !== undefined) rec.rubric.track = String(patch.track);
  if (patch.edition !== undefined) rec.rubric.edition = String(patch.edition);
  if (patch.total !== undefined) rec.rubric.total = Number(patch.total);
  if (patch.structure !== undefined) {
    const s = patch.structure;
    if (
      !s ||
      !Array.isArray(s.bands) ||
      !Array.isArray(s.groups) ||
      !Array.isArray(s.indicators)
    ) {
      throw new ApiError('细则结构格式不合法', 400, 'structure 需包含 bands/groups/indicators');
    }
    rec.rubric.structure = structuredClone(s);
  }
  if (patch.criteria !== undefined) {
    if (typeof patch.criteria !== 'object' || patch.criteria === null || Array.isArray(patch.criteria)) {
      throw new ApiError('档位判据格式不合法', 400);
    }
    rec.rubric.criteria = structuredClone(patch.criteria);
  }
  if (patch.checks !== undefined) {
    if (!Array.isArray(patch.checks)) throw new ApiError('checks 必须为数组', 400);
    rec.rubric.checks = structuredClone(patch.checks);
  }
  rec.updated_at = new Date().toISOString();
  rec.validation = validateMockRubric(rec.rubric);
  rec.human_markdown = renderHumanMarkdown(
    rec.name,
    rec.rubric,
    rec.validation,
    rec.unmapped_rules,
  );
  return detailOf(rec);
}

export function mockConfirmRubric(id: string): RubricDetail {
  const rec = getRec(id);
  if (rec.status !== 'draft') {
    throw new ApiError('只有待确认（draft）状态的细则可以确认入库', 400);
  }
  const validation = validateMockRubric(rec.rubric);
  rec.validation = validation;
  if (!validation.ok) {
    const n = validation.errors.length;
    throw new ApiError(
      `细则校验未通过，共 ${n} 处错误，请修正后再入库`,
      400,
      validation.errors.join('；'),
      validation.errors,
    );
  }
  rec.status = 'active';
  rec.updated_at = new Date().toISOString();
  rec.human_markdown = renderHumanMarkdown(
    rec.name,
    rec.rubric,
    rec.validation,
    rec.unmapped_rules,
  );
  return detailOf(rec);
}

export function mockArchiveRubric(id: string, archived: boolean): RubricSummary {
  const rec = getRec(id);
  if (rec.status === 'draft') {
    throw new ApiError('待确认的草案不能停用或恢复', 400);
  }
  if (archived && rec.status !== 'active') {
    throw new ApiError('只有已启用的细则可以停用', 400);
  }
  if (!archived && rec.status !== 'archived') {
    throw new ApiError('只有已停用的细则可以恢复', 400);
  }
  rec.status = archived ? 'archived' : 'active';
  rec.updated_at = new Date().toISOString();
  return structuredClone(summaryOf(rec));
}

export function mockDeleteRubric(id: string): RubricDeleteResult {
  const rec = getRec(id);
  if (rec.source === 'builtin') throw new ApiError('内置细则不可删除', 400);
  if (rec.used_batches > 0) {
    throw new ApiError(
      '该细则已被批次引用，只能停用不能删除',
      400,
      `used_batches=${rec.used_batches}`,
    );
  }
  const idx = records.indexOf(rec);
  records.splice(idx, 1);
  return { ok: true, deleted: id };
}

/** 新建批次使用细则时，演示数据里同步 used_batches */
export function mockSetRubricUsage(id: string, delta: number): void {
  const rec = records.find((r) => r.rubric.id === id);
  if (rec) rec.used_batches = Math.max(0, rec.used_batches + delta);
}
