/** 展示层格式化：单位与口径遵循接口文档第 7 节（token 用 k、费用用 $0.017） */

const nf = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 1 });

export function fmtScore(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—';
  return Number.isInteger(n) ? String(n) : nf.format(n);
}

/** 84075 → 84k；未出分时为 — */
export function fmtTokens(n: number | null | undefined): string {
  if (!n) return '—';
  if (n < 1000) return String(n);
  return `${Math.round(n / 1000)}k`;
}

export function fmtUSD(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—';
  return `$${n.toFixed(3)}`;
}

export function fmtSecs(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—';
  if (n < 60) return `${Math.round(n)} 秒`;
  const m = Math.floor(n / 60);
  const s = Math.round(n % 60);
  return s ? `${m} 分 ${s} 秒` : `${m} 分钟`;
}

export function fmtClock(secs: number): string {
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = secs % 60;
  if (h) return `${h} 小时 ${m} 分`;
  if (m) return `${m} 分 ${s} 秒`;
  return `${s} 秒`;
}

export function fmtMB(mb: number | null | undefined): string {
  if (mb === null || mb === undefined) return '—';
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb.toFixed(1)} MB`;
}

export function fmtBytes(bytes: number | null | undefined): string {
  if (!bytes) return '—';
  return fmtMB(bytes / 1024 / 1024);
}

/** ISO → 本地时间 12-07 10:44 */
export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(
    d.getDate(),
  ).padStart(2, '0')}`;
}

export function pct(a: number, b: number): number {
  if (!b) return 0;
  return Math.round((a / b) * 100);
}

export function truncate(s: string, max: number): string {
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

/** 从 markdown 提取二三级标题，用于报告页右侧目录 */
export interface TocItem {
  level: 2 | 3;
  text: string;
  id: string;
}

export function slugify(text: string): string {
  return (
    text
      .trim()
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, '-')
      .replace(/^-+|-+$/g, '') || 'section'
  );
}

export function extractToc(markdown: string): TocItem[] {
  const items: TocItem[] = [];
  let inFence = false;
  const seen = new Map<string, number>();
  for (const raw of markdown.split('\n')) {
    if (raw.trim().startsWith('```')) {
      inFence = !inFence;
      continue;
    }
    if (inFence) continue;
    const m = /^(#{2,3})\s+(.+?)\s*#*$/.exec(raw);
    if (!m) continue;
    const text = m[2].replace(/[*`]/g, '').trim();
    let id = slugify(text);
    const n = (seen.get(id) ?? 0) + 1;
    seen.set(id, n);
    if (n > 1) id = `${id}-${n}`;
    items.push({ level: m[1].length as 2 | 3, text, id });
  }
  return items;
}

export function fmtRelative(iso: string | null | undefined): string {
  if (!iso) return '—';
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '—';
  const diff = Math.max(0, Date.now() - t);
  const min = Math.floor(diff / 60000);
  if (min < 1) return '刚刚';
  if (min < 60) return `${min} 分钟前`;
  const h = Math.floor(min / 60);
  if (h < 24) return `${h} 小时前`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d} 天前`;
  return fmtDate(iso);
}
