// Every call goes through the Next.js server-side proxy at /api/backend, which
// adds the X-API-Key header. The browser never sees the key.
import { firebaseAuth } from "./firebase";

export const API_URL = "/api/backend";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** FastAPI errors are {detail: "text"} or {detail: [{loc, msg}, ...]} for validation errors. */
function errorText(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const where = (d.loc || []).filter((x) => x !== "body").join(".");
        return (where ? `${where}: ` : "") + (d.msg || "invalid").replace(/^Value error, /, "");
      })
      .join("; ");
  }
  return `Request failed (HTTP ${status})`;
}

async function authHeader(): Promise<Record<string, string>> {
  const user = firebaseAuth().currentUser;
  if (!user) throw new ApiError(401, "Please sign in again");
  return { Authorization: `Bearer ${await user.getIdToken()}` };
}

export async function apiRaw(path: string, init: RequestInit = {}, auth = true): Promise<Response> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  // FormData (file upload) sets its own multipart Content-Type with the boundary.
  if (init.body && !(init.body instanceof FormData) && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  if (auth) Object.assign(headers, await authHeader());
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, `Can't reach the backend at ${API_URL}. Is it running (uv run agent-tester)?`);
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.json();
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, errorText(body, res.status));
  }
  return res;
}

export async function api<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const res = await apiRaw(path, init, auth);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const post = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
export const put = <T>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const del = (path: string) => api<void>(path, { method: "DELETE" });
/** multipart/form-data POST (file uploads). */
export const postForm = <T>(path: string, form: FormData) => api<T>(path, { method: "POST", body: form });

/** Download a file from an authenticated endpoint (a plain <a href> can't send the token). */
export async function download(path: string, filename: string): Promise<void> {
  const res = await apiRaw(path);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
