/**
 * 统一错误类型。
 * - 通用错误体：{"error": "...", "detail": "..."}
 * - confirm 校验失败的 400 会在顶层额外带 errors: string[]（逐条错误列表）
 */
export class ApiError extends Error {
  status: number;
  detail?: string;
  errors?: string[];

  constructor(message: string, status = 0, detail?: string, errors?: string[]) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.errors = errors;
  }
}
