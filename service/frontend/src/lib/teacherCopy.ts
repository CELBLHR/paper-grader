import type { RubricCheck } from '../types';

/**
 * 给阅卷老师看的文案工具：把自动核对项里的内部字段翻译成日常说法。
 * 这里只影响界面显示，不影响接口字段与判分逻辑。
 */

const ROLE_LABEL: Record<string, string> = {
  title: '题目',
  heading1: '一级标题',
  heading2: '二级标题',
  heading3: '三级标题',
  body: '正文',
};

const OP_LABEL: Record<string, string> = {
  '>=': '不少于',
  '>': '多于',
  '<=': '不超过',
  '<': '少于',
  '==': '等于',
  '=': '等于',
};

const AVAILABLE_DESC: Record<string, string> = {
  text_length: '统计正文的字数，判断是否达到评分细则要求的字数。',
  pdf_font_profile:
    '读取正文的字体和字号是否符合要求；扫描件读不出文字时不会因此扣分。',
};

const AVAILABLE_LABEL: Record<string, string> = {
  text_length: '正文字数',
  pdf_font_profile: '正文字体字号',
};

export function roleLabel(role?: string): string {
  if (!role) return '正文';
  return ROLE_LABEL[role] ?? role;
}

export function opLabel(op?: string): string {
  if (!op) return '';
  return OP_LABEL[op] ?? op;
}

export function availableCheckLabel(type: string, fallback: string): string {
  return AVAILABLE_LABEL[type] ?? fallback;
}

export function availableCheckDesc(type: string, fallback: string): string {
  return AVAILABLE_DESC[type] ?? fallback;
}

/** 把 checks 的参数说成人话，例如「正文 不少于 4000 字」「正文：仿宋 四号」 */
export function checkParamText(c: RubricCheck): string {
  if (c.type === 'text_length') {
    const value = c.value ?? '?';
    return `${roleLabel(c.target)} ${opLabel(c.op)} ${value} 字`.replace(/\s+/g, ' ').trim();
  }
  if (c.type === 'pdf_font_profile') {
    const expects = (c.expect ?? []).map((e) => {
      const family = e.family ?? '未指定字体';
      const size = e.label ?? (e.size_pt != null ? `${e.size_pt} 磅` : '未指定字号');
      return `${roleLabel(e.role)}：${family} ${size}`;
    });
    return expects.length ? `期望 ${expects.join('；')}` : '未设置字体要求';
  }
  return '';
}
