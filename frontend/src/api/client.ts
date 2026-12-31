const rawBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export const API_BASE_URL = rawBaseUrl.replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export type QueryParamValue = string | number | boolean | null | undefined;
export type QueryParams = Record<string, QueryParamValue>;

export function buildQueryString(params?: QueryParams): string {
  if (!params) return "";
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

function extractErrorMessage(status: number, payload: unknown): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const formatted = detail
        .map((item) => {
          if (item && typeof item === "object") {
            const loc = Array.isArray((item as { loc?: unknown }).loc)
              ? (item as { loc: unknown[] }).loc
                  .filter((part) => part !== "body")
                  .join(".")
              : "";
            const msg =
              typeof (item as { msg?: unknown }).msg === "string"
                ? (item as { msg: string }).msg
                : "Validation error";
            return loc ? `${loc}: ${msg}` : msg;
          }
          return String(item);
        })
        .join("; ");
      if (formatted) return formatted;
    }
  }
  return `Request failed with status ${status}`;
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  const contentType = res.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      const json: unknown = await res.json();
      return new ApiError(res.status, extractErrorMessage(res.status, json), json);
    } catch {
      return new ApiError(res.status, `HTTP ${res.status} ${res.statusText}`.trim());
    }
  }
  try {
    const text = await res.text();
    return new ApiError(
      res.status,
      text.trim() || `HTTP ${res.status} ${res.statusText}`.trim(),
      text
    );
  } catch {
    return new ApiError(res.status, `HTTP ${res.status} ${res.statusText}`.trim());
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  params?: QueryParams;
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

export async function requestJson<T>(
  path: string,
  options: RequestOptions = {}
): Promise<T> {
  const { method = "GET", params, body, headers = {}, signal } = options;
  const url = `${API_BASE_URL}${path}${buildQueryString(params)}`;

  const requestHeaders: Record<string, string> = {
    Accept: "application/json",
    ...headers,
  };

  let requestBody: BodyInit | undefined;
  if (body instanceof FormData) {
    requestBody = body;
  } else if (body !== undefined) {
    requestHeaders["Content-Type"] = "application/json";
    requestBody = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: requestHeaders,
      body: requestBody,
      signal,
    });
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiError(
      0,
      err instanceof Error
        ? `Network error reaching API (${err.message})`
        : "Network error reaching API"
    );
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return (await response.json()) as T;
}

function parseFilenameFromHeader(headerValue: string | null, fallback: string): string {
  if (!headerValue) return fallback;
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i.exec(headerValue);
  if (match && match[1]) {
    return decodeURIComponent(match[1].trim());
  }
  return fallback;
}

export async function downloadFile(
  path: string,
  fallbackFilename: string,
  params?: QueryParams
): Promise<string> {
  const url = `${API_BASE_URL}${path}${buildQueryString(params)}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      headers: { Accept: "text/csv, application/octet-stream" },
    });
  } catch (err: unknown) {
    throw new ApiError(
      0,
      err instanceof Error
        ? `Network error downloading file (${err.message})`
        : "Network error downloading file"
    );
  }

  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  const blob = await response.blob();
  const filename = parseFilenameFromHeader(
    response.headers.get("Content-Disposition"),
    fallbackFilename
  );

  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }

  return filename;
}

export function formatApiError(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return "An unexpected error occurred";
}
