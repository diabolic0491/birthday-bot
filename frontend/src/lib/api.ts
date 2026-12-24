import type { components } from "./schema";
export type Me = components["schemas"]["MeOutput"];
export type Profile = components["schemas"]["OwnProfile"];
export type Wish = components["schemas"]["WishOutput"];
export type Employee = components["schemas"]["EmployeeDetail"];
let token: string | undefined;
let expiryTimer: ReturnType<typeof setTimeout> | undefined;
export function setToken(value?: string, expires?: string) {
  clearTimeout(expiryTimer);
  token = value;
  if (value && expires)
    expiryTimer = setTimeout(
      () => {
        token = undefined;
        window.dispatchEvent(new CustomEvent("api-denied", { detail: 401 }));
      },
      Math.max(0, Date.parse(expires) - Date.now()),
    );
}
async function request(url: string, options: RequestInit) {
  try {
    return await fetch(url, options);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiError(0, {
      code: "offline",
      message: "Нет соединения. Проверь интернет и повтори.",
    });
  }
}
export class ApiError extends Error {
  status: number;
  code: string;
  fields: Record<string, string>;
  constructor(
    status: number,
    data: {
      message?: string;
      code?: string;
      field_errors?: Record<string, string>;
    },
  ) {
    super(data.message || "Не удалось выполнить запрос.");
    this.status = status;
    this.code = data.code || "unavailable";
    this.fields = data.field_errors || {};
  }
}
export async function api<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    key?: string;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.key) headers["Idempotency-Key"] = options.key;
  const isFile = options.body instanceof FormData;
  if (options.body && !isFile) headers["Content-Type"] = "application/json";
  const response = await request("/api/v1" + path, {
    method: options.method || "GET",
    headers,
    body: options.body
      ? isFile
        ? (options.body as FormData)
        : JSON.stringify(options.body)
      : undefined,
    signal: options.signal,
    cache: "no-store",
    credentials: "omit",
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (
      !path.startsWith("/auth/") &&
      (response.status === 401 || response.status === 403)
    )
      window.dispatchEvent(
        new CustomEvent("api-denied", { detail: response.status }),
      );
    throw new ApiError(response.status, data);
  }
  return response.json() as Promise<T>;
}
export async function download(path: string) {
  const response = await request("/api/v1" + path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: "no-store",
    credentials: "omit",
  });
  if (!response.ok) {
    if (response.status === 401 || response.status === 403)
      window.dispatchEvent(
        new CustomEvent("api-denied", { detail: response.status }),
      );
    throw new ApiError(
      response.status,
      await response.json().catch(() => ({})),
    );
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  const disposition=response.headers.get("Content-Disposition")||"";
  const match=/filename="([a-zA-Z0-9._-]+)"/.exec(disposition);
  a.download=match?.[1]||"birthdai.xlsx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}
