import type {
  Batch,
  ConfirmResult,
  CreateBatchResult,
  DataSource,
  IdentifyResponse,
  Progress,
  RubricDeleteResult,
  RubricDetail,
  RubricImportMeta,
  RubricStatus,
  RubricSummary,
  RubricUpdate,
  Settings,
  Team,
  TeamReport,
  TeamReportUpdate,
} from '../types';
import * as mock from '../mock/store';
import * as rubricMock from '../mock/rubrics';
import { ApiError } from '../lib/apiError';

export { ApiError };

const SOURCE_KEY = 'grader.source';
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '';
/** mock 模式与真实后端的默认限额保持一致（真实环境以 /api/settings 为准） */
const MOCK_SETTINGS: Settings = {
  max_upload_gb: 1.5,
  min_free_gb: 5.0,
  max_rubric_pdf_mb: 20,
  max_rubric_pdf_pages: 20,
};

export function getSource(): DataSource {
  try {
    // **默认连真实后端**：只有显式切到「演示数据」才用 mock。
    // 交付给老师/评委时绝不能默认展示虚构队伍——那是不可接受的误导。
    return localStorage.getItem(SOURCE_KEY) === 'mock' ? 'mock' : 'real';
  } catch {
    return 'real';
  }
}

export function setSource(source: DataSource): void {
  try {
    localStorage.setItem(SOURCE_KEY, source);
  } catch {
    /* 隐身模式下忽略 */
  }
  // 数据源切换会改变全部缓存口径，直接重载最稳
  window.location.reload();
}

/** 下载/预览类地址：必须用 <a href>，不要 fetch + blob（大文件吃内存） */
export function fileUrl(path: string): string {
  return `${API_BASE}${path}`;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const latency = () => sleep(120 + Math.random() * 180);

interface ErrorBody {
  error?: string;
  detail?: string;
  errors?: unknown;
}

function errorsOf(body: unknown): string[] | undefined {
  if (!body || typeof body !== 'object') return undefined;
  const raw = (body as ErrorBody).errors;
  if (!Array.isArray(raw)) return undefined;
  return raw.filter((x): x is string => typeof x === 'string');
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    const obj = (body ?? {}) as ErrorBody;
    throw new ApiError(
      obj.error || `请求失败（HTTP ${res.status}）`,
      res.status,
      obj.detail,
      errorsOf(body),
    );
  }
  return body as T;
}

function normalizeBatch(raw: Batch): Batch {
  return { ...raw, rubric_id: raw.rubric_id ?? raw.rubric ?? null };
}

export interface UploadInput {
  zip: File;
  roster: File;
  name: string;
  event: string;
  track: string;
  rubricId: string;
}

export const api = {
  source: getSource,

  async login(password: string): Promise<void> {
    if (getSource() === 'mock') {
      await sleep(260);
      if (password !== 'demo2026') throw new ApiError('口令不正确', 401);
      return;
    }
    await http('/api/login', { method: 'POST', body: JSON.stringify({ password }) });
  },

  async logout(): Promise<void> {
    if (getSource() === 'mock') {
      await sleep(80);
      return;
    }
    await http('/api/logout', { method: 'POST' });
  },

  async me(): Promise<boolean> {
    if (getSource() === 'mock') return true;
    try {
      const r = await http<{ authenticated: boolean }>('/api/me');
      return Boolean(r.authenticated);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return false;
      throw e;
    }
  },

  async getSettings(): Promise<Settings> {
    if (getSource() === 'mock') {
      await latency();
      return { ...MOCK_SETTINGS };
    }
    return http<Settings>('/api/settings');
  },

  async listBatches(): Promise<Batch[]> {
    if (getSource() === 'mock') {
      await latency();
      return mock.mockListBatches();
    }
    const rows = await http<Batch[]>('/api/batches');
    return rows.map(normalizeBatch);
  },

  async getBatch(id: string): Promise<Batch> {
    if (getSource() === 'mock') {
      await latency();
      const b = mock.mockGetBatch(id);
      if (!b) throw new ApiError('批次不存在', 404);
      return b;
    }
    return normalizeBatch(await http<Batch>(`/api/batches/${id}`));
  },

  async createBatch(input: UploadInput, onProgress: (pct: number) => void): Promise<CreateBatchResult> {
    if (getSource() === 'mock') {
      // 演示「大包也要慢慢传」的真实感：分 12 段推进
      for (let i = 0; i <= 12; i += 1) {
        await sleep(i === 0 ? 120 : 170);
        onProgress(Math.round((i / 12) * 100));
      }
      await sleep(420); // 识别阶段（读中央目录，不落盘）
      return mock.mockCreateBatch({
        name: input.name,
        event: input.event,
        track: input.track,
        rubricId: input.rubricId,
      });
    }

    return new Promise<CreateBatchResult>((resolve, reject) => {
      const fd = new FormData();
      fd.append('zip_file', input.zip);
      fd.append('roster_file', input.roster);
      fd.append('name', input.name);
      fd.append('event', input.event);
      fd.append('track', input.track);
      fd.append('rubric_id', input.rubricId);

      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/api/batches`);
      xhr.withCredentials = true;
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
      };
      xhr.onload = () => {
        let body: { error?: string; detail?: string } & Partial<CreateBatchResult> = {};
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          body = {};
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          onProgress(100);
          resolve(body as CreateBatchResult);
        } else {
          // 502/503/504/0 且响应体为空：几乎都是链路中途被掐（VPN、代理、公司网关），
          // 服务端此时只会记到一条“请求体没传完”，用 HTTP 状态误导人。给一句可操作的提示。
          const linkDropped =
            (xhr.status === 0 || xhr.status >= 502) && !xhr.responseText;
          const hint = linkDropped ? '（链路中途中断：若开着 VPN/代理，关掉后重试）' : '';
          reject(
            new ApiError(
              body.error || `上传失败（HTTP ${xhr.status}）${hint}`,
              xhr.status,
              body.detail,
            ),
          );
        }
      };
      xhr.onerror = () => reject(new ApiError('网络中断，上传未完成', 0));
      xhr.send(fd);
    });
  },

  async getIdentify(id: string): Promise<IdentifyResponse> {
    if (getSource() === 'mock') {
      await latency();
      return mock.mockIdentify(id);
    }
    const raw = await http<{
      triage: string;
      scan: IdentifyResponse['scan'];
      extras?: IdentifyResponse['extras'];
      identify: IdentifyResponse['identify'];
    }>(`/api/batches/${id}/identify`);
    return {
      triage: raw.triage,
      scan: raw.scan,
      extras: raw.extras,
      identify: raw.identify,
    };
  },

  async confirmBatch(id: string, overrides: Record<string, string>): Promise<ConfirmResult> {
    if (getSource() === 'mock') {
      await sleep(700);
      return mock.mockConfirm(id, overrides);
    }
    return http<ConfirmResult>(`/api/batches/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ overrides }),
    });
  },

  async listTeams(id: string): Promise<Team[]> {
    if (getSource() === 'mock') {
      await latency();
      return mock.mockTeams(id);
    }
    return http<Team[]>(`/api/batches/${id}/teams`);
  },

  async startRun(id: string, concurrency: number): Promise<{ started: boolean; reason: string }> {
    if (getSource() === 'mock') {
      await sleep(420);
      return mock.mockStartRun(id);
    }
    return http<{ started: boolean; reason: string }>(`/api/batches/${id}/run`, {
      method: 'POST',
      body: JSON.stringify({ concurrency }),
    });
  },

  async getProgress(id: string): Promise<Progress> {
    if (getSource() === 'mock') {
      await sleep(60);
      return mock.mockProgress(id);
    }
    return http<Progress>(`/api/batches/${id}/progress`);
  },

  async getTeamReport(id: string, code: string): Promise<TeamReport> {
    if (getSource() === 'mock') {
      await latency();
      return mock.mockReport(id, code);
    }
    return http<TeamReport>(`/api/teams/${id}/${code}`);
  },

  async updateTeamReport(
    id: string,
    code: string,
    payload: TeamReportUpdate,
  ): Promise<TeamReport> {
    if (getSource() === 'mock') {
      await latency();
      return mock.mockUpdateTeamReport(id, code, payload);
    }
    return http<TeamReport>(`/api/teams/${id}/${code}/report`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  async resetTeamReport(id: string, code: string): Promise<TeamReport> {
    if (getSource() === 'mock') {
      await latency();
      return mock.mockResetTeamReport(id, code);
    }
    return http<TeamReport>(`/api/teams/${id}/${code}/report/reset`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  // ── 评分细则（契约 B，2026-12-15）────────────────────────────────────────

  async listRubrics(status: RubricStatus | 'all' = 'all'): Promise<RubricSummary[]> {
    if (getSource() === 'mock') {
      await latency();
      return rubricMock.mockListRubrics(status);
    }
    const q = status && status !== 'all' ? `?status=${encodeURIComponent(status)}` : '';
    return http<RubricSummary[]>(`/api/rubrics${q}`);
  },

  async getRubric(id: string): Promise<RubricDetail> {
    if (getSource() === 'mock') {
      await latency();
      return rubricMock.mockGetRubric(id);
    }
    return http<RubricDetail>(`/api/rubrics/${encodeURIComponent(id)}`);
  },

  async importRubric(
    pdf: File,
    meta: RubricImportMeta,
    onProgress?: (pct: number) => void,
  ): Promise<RubricDetail> {
    if (getSource() === 'mock') {
      if (!/\.pdf$/i.test(pdf.name)) throw new ApiError('仅支持 PDF 文件', 400);
      if (pdf.size > MOCK_SETTINGS.max_rubric_pdf_mb * 1024 * 1024) {
        throw new ApiError(`PDF 不能超过 ${MOCK_SETTINGS.max_rubric_pdf_mb} MB`, 413);
      }
      for (let i = 0; i <= 10; i += 1) {
        await sleep(i === 0 ? 80 : 70);
        onProgress?.(i * 10);
      }
      await sleep(2200); // 模拟解析 + 校验
      return rubricMock.mockImportRubric({ fileName: pdf.name, meta });
    }

    return new Promise<RubricDetail>((resolve, reject) => {
      const fd = new FormData();
      fd.append('pdf_file', pdf);
      if (meta.name?.trim()) fd.append('name', meta.name.trim());
      if (meta.event?.trim()) fd.append('event', meta.event.trim());
      if (meta.track?.trim()) fd.append('track', meta.track.trim());
      if (meta.edition?.trim()) fd.append('edition', meta.edition.trim());

      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/api/rubrics/import`);
      xhr.withCredentials = true;
      // 解析 10–30 秒（扫描件更久）：不设短超时；与现网 nginx 的 3600s 对齐留足余量
      xhr.timeout = 300_000;
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress?.(Math.round((e.loaded / e.total) * 100));
      };
      // 上传完立即进入「解析中」，不必等浏览器恰好发一次 100% 的 progress
      xhr.upload.onload = () => onProgress?.(100);
      xhr.onload = () => {
        let body: (ErrorBody & Partial<RubricDetail>) | null = null;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          body = null;
        }
        if (xhr.status >= 200 && xhr.status < 300 && body) {
          onProgress?.(100);
          resolve(body as RubricDetail);
        } else {
          reject(
            new ApiError(
              body?.error || `导入失败（HTTP ${xhr.status}）`,
              xhr.status,
              body?.detail,
              errorsOf(body),
            ),
          );
        }
      };
      xhr.onerror = () => reject(new ApiError('网络中断，导入未完成', 0));
      xhr.ontimeout = () => reject(new ApiError('解析超时，请稍后重试', 0));
      xhr.send(fd);
    });
  },

  async updateRubric(id: string, patch: RubricUpdate): Promise<RubricDetail> {
    if (getSource() === 'mock') {
      await sleep(180);
      return rubricMock.mockUpdateRubric(id, patch);
    }
    return http<RubricDetail>(`/api/rubrics/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify(patch),
    });
  },

  async confirmRubric(id: string): Promise<RubricDetail> {
    if (getSource() === 'mock') {
      await sleep(480);
      return rubricMock.mockConfirmRubric(id);
    }
    return http<RubricDetail>(`/api/rubrics/${encodeURIComponent(id)}/confirm`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async archiveRubric(id: string, archived: boolean): Promise<RubricSummary> {
    if (getSource() === 'mock') {
      await sleep(260);
      return rubricMock.mockArchiveRubric(id, archived);
    }
    return http<RubricSummary>(`/api/rubrics/${encodeURIComponent(id)}/archive`, {
      method: 'POST',
      body: JSON.stringify({ archived }),
    });
  },

  async deleteRubric(id: string): Promise<RubricDeleteResult> {
    if (getSource() === 'mock') {
      await sleep(240);
      return rubricMock.mockDeleteRubric(id);
    }
    return http<RubricDeleteResult>(`/api/rubrics/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  },
};

export type Api = typeof api;
