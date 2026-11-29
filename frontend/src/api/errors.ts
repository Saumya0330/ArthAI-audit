/** Normalised API error (FRONTEND_PLAN §6.1) — handles every error shape of contract §1.3. */
export interface FieldError {
  code: string;
  field: string;
  message: string;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  fieldErrors: FieldError[];
  code?: string;
  body: unknown;

  constructor(status: number, detail: string, fieldErrors: FieldError[] = [], code?: string, body?: unknown) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.fieldErrors = fieldErrors;
    this.code = code;
    this.body = body;
  }

  /** Errors for one form field (matches `field` exactly or as `field.sub`). */
  forField(field: string): FieldError[] {
    return this.fieldErrors.filter((e) => e.field === field || e.field.startsWith(`${field}.`));
  }

  get isNetwork() {
    return this.status === 0;
  }
}

interface FastApiDetail {
  loc?: (string | number)[];
  msg?: string;
  type?: string;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

const STATUS_TEXT: Record<number, string> = {
  400: "The request was not accepted.",
  401: "Please sign in again.",
  403: "You do not have access to this.",
  404: "Not found.",
  409: "This conflicts with the current state.",
  413: "The file is too large (limit 500 MB).",
  422: "Some values are not valid.",
  429: "Too many requests. Try again shortly.",
  502: "The server is busy. Try again.",
  503: "The server is busy. Try again.",
};

export function normaliseError(status: number, body: unknown): ApiError {
  let detail = STATUS_TEXT[status] ?? `Request failed (${status}).`;
  let fieldErrors: FieldError[] = [];
  let code: string | undefined;

  if (isRecord(body)) {
    const d = body.detail;
    if (typeof d === "string") detail = d;
    else if (Array.isArray(d)) {
      // FastAPI request-shape validation: [{loc, msg, type}]
      fieldErrors = (d as FastApiDetail[]).map((x) => ({
        code: x.type ?? "invalid",
        field: (x.loc ?? []).filter((p) => p !== "body" && p !== "query" && p !== "path").join("."),
        message: x.msg ?? "Invalid value",
      }));
      detail = fieldErrors.length
        ? fieldErrors.map((f) => (f.field ? `${f.field}: ${f.message}` : f.message)).join("; ")
        : detail;
    }
    if (Array.isArray(body.errors)) {
      fieldErrors = fieldErrors.concat(
        (body.errors as Record<string, unknown>[]).map((x) => ({
          code: String(x.code ?? "invalid"),
          field: String(x.field ?? ""),
          message: String(x.message ?? ""),
        })),
      );
    }
    if (typeof body.code === "string") code = body.code;
  } else if (typeof body === "string" && body.trim()) {
    detail = body.slice(0, 300);
  }
  return new ApiError(status, detail, fieldErrors, code, body);
}
