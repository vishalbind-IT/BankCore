/** Shared BankCore browser client. Tokens stay in sessionStorage — never in URLs. */
const ACCESS_KEY = "bankcore.access";
const REFRESH_KEY = "bankcore.refresh";

function uuid() {
  return crypto.randomUUID();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function fmtMoney(value) {
  if (value === null || value === undefined || value === "") return "—";
  return `${escapeHtml(value)} INR`;
}

function fmtWhen(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return escapeHtml(iso);
  return escapeHtml(d.toISOString().replace("T", " ").slice(0, 19) + "Z");
}

function getAccess() {
  return sessionStorage.getItem(ACCESS_KEY);
}
function getRefresh() {
  return sessionStorage.getItem(REFRESH_KEY);
}
function setTokens(access, refresh) {
  if (access) sessionStorage.setItem(ACCESS_KEY, access);
  if (refresh) sessionStorage.setItem(REFRESH_KEY, refresh);
}
function clearTokens() {
  sessionStorage.removeItem(ACCESS_KEY);
  sessionStorage.removeItem(REFRESH_KEY);
}

function toast(message, kind) {
  document.querySelectorAll(".toast").forEach((n) => n.remove());
  const el = document.createElement("div");
  el.className = "toast";
  el.setAttribute("role", "status");
  el.innerHTML = `<strong class="${kind || ""}">${escapeHtml(message)}</strong>`;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

async function rawFetch(path, { method = "GET", body, token, idem, headers } = {}) {
  const h = { Accept: "application/json", ...(headers || {}) };
  if (body !== undefined) h["Content-Type"] = "application/json";
  if (token) h.Authorization = `Bearer ${token}`;
  if (idem) h["Idempotency-Key"] = idem;
  const res = await fetch(path, {
    method,
    headers: h,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = {};
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { raw: text };
    }
  }
  return { res, data };
}

async function refreshAccess() {
  const refresh = getRefresh();
  if (!refresh) return null;
  const { res, data } = await rawFetch("/api/v1/auth/refresh", {
    method: "POST",
    body: { refresh_token: refresh },
  });
  if (!res.ok) {
    clearTokens();
    return null;
  }
  setTokens(data.access_token, data.refresh_token);
  return data.access_token;
}

async function api(path, opts = {}) {
  let token = getAccess();
  let { res, data } = await rawFetch(path, { ...opts, token });
  if (res.status === 401 && getRefresh()) {
    token = await refreshAccess();
    if (token) {
      ({ res, data } = await rawFetch(path, { ...opts, token }));
    }
  }
  if (!res.ok) {
    const err = new Error((data.error && data.error.message) || res.statusText || "Request failed");
    err.status = res.status;
    err.code = data.error && data.error.code;
    err.details = data.error && data.error.details;
    err.payload = data;
    throw err;
  }
  return data;
}

function errorText(err) {
  if (!err) return "Something went wrong.";
  const code = err.code ? `${err.code}: ` : "";
  return `${code}${err.message || "Request failed"}`;
}

function hasPerm(me, code) {
  return !!(me && Array.isArray(me.permissions) && me.permissions.includes(code));
}

function isStaff(me) {
  const roles = (me && me.roles) || [];
  return roles.includes("employee") || roles.includes("admin");
}
