import { reactive } from "vue";
import { api, ApiError, clearToken, getToken, setToken, websocketUrl } from "./api";
import type { LogEntry, RunMode, SettingsResponse, Status, Subscription } from "./types";

export interface Toast {
  id: number;
  tone: "success" | "danger" | "info";
  text: string;
}

const LOG_LIMIT = 2000;

export const state = reactive({
  ready: false,
  authed: false,
  authMessage: "",
  connection: "offline" as "offline" | "connecting" | "online",
  status: null as Status | null,
  subscriptions: [] as Subscription[],
  subscriptionsLoaded: false,
  settings: null as SettingsResponse | null,
  logs: [] as LogEntry[],
  toasts: [] as Toast[],
});

let toastSeq = 0;

export function toast(text: string, tone: Toast["tone"] = "success"): void {
  const id = ++toastSeq;
  state.toasts.push({ id, tone, text });
  setTimeout(() => dismissToast(id), tone === "danger" ? 7000 : 3500);
}

export function dismissToast(id: number): void {
  const index = state.toasts.findIndex((item) => item.id === id);
  if (index >= 0) state.toasts.splice(index, 1);
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function toastError(error: unknown): void {
  toast(errorText(error), "danger");
}

// ---------------------------------------------------------------- confirm

export const confirmState = reactive({
  open: false,
  title: "",
  message: "",
  confirmLabel: "确认",
  danger: true,
  resolve: null as ((value: boolean) => void) | null,
});

export function confirmAction(
  title: string,
  message: string,
  options: { confirmLabel?: string; danger?: boolean } = {},
): Promise<boolean> {
  confirmState.resolve?.(false);
  Object.assign(confirmState, {
    open: true,
    title,
    message,
    confirmLabel: options.confirmLabel ?? "确认",
    danger: options.danger ?? true,
  });
  return new Promise((resolve) => {
    confirmState.resolve = resolve;
  });
}

export function settleConfirm(value: boolean): void {
  const resolve = confirmState.resolve;
  confirmState.open = false;
  confirmState.resolve = null;
  resolve?.(value);
}

// ------------------------------------------------------------------- data

export async function refreshStatus(): Promise<void> {
  const previous = state.status;
  const next = await api<Status>("/status");
  state.status = next;
  const progressChanged =
    previous?.progress?.subscription_id !== next.progress?.subscription_id;
  if (previous && (previous.active !== next.active || progressChanged)) {
    void refreshSubscriptions();
  }
}

export async function refreshSubscriptions(): Promise<void> {
  const result = await api<{ items: Subscription[] }>("/subscriptions");
  state.subscriptions = result.items;
  state.subscriptionsLoaded = true;
}

export function applySubscriptions(result: { items: Subscription[] }): void {
  state.subscriptions = result.items;
}

export async function loadSettings(): Promise<void> {
  state.settings = await api<SettingsResponse>("/settings");
}

export async function startRun(mode: RunMode, ids: string[] = []): Promise<boolean> {
  try {
    const result = await api<{ ok: boolean; reason?: string }>("/runs", {
      method: "POST",
      json: { mode, subscription_ids: ids },
    });
    if (!result.ok) {
      toast(result.reason ?? "无法启动", "danger");
      return false;
    }
    toast(mode === "selected" ? `已开始运行 ${ids.length} 个订阅` : "任务已开始");
    await refreshStatus();
    return true;
  } catch (error) {
    toastError(error);
    return false;
  }
}

export async function stopRun(): Promise<void> {
  try {
    await api("/runs/stop", { method: "POST" });
    toast("正在停止", "info");
    await refreshStatus();
  } catch (error) {
    toastError(error);
  }
}

// ------------------------------------------------------------ polling

let pollTimer: number | undefined;
let subscriptionTimer: number | undefined;

async function poll(): Promise<void> {
  window.clearTimeout(pollTimer);
  if (state.authed && document.visibilityState === "visible") {
    try {
      await refreshStatus();
      if (state.connection === "offline" && !socket) connectLogs();
    } catch (error) {
      if (error instanceof ApiError && error.status === 0) state.connection = "offline";
    }
  }
  pollTimer = window.setTimeout(poll, state.status?.active ? 1000 : 3000);
}

function pollSubscriptions(): void {
  window.clearTimeout(subscriptionTimer);
  if (state.authed && state.status?.active && document.visibilityState === "visible") {
    void refreshSubscriptions().catch(() => undefined);
  }
  subscriptionTimer = window.setTimeout(pollSubscriptions, 5000);
}

// --------------------------------------------------------------- logs

let socket: WebSocket | null = null;
let reconnectTimer: number | undefined;
let reconnectDelay = 1000;
let lastSeq = 0;

export function clearLogs(): void {
  state.logs.splice(0, state.logs.length);
}

export function connectLogs(): void {
  if (!getToken()) return;
  window.clearTimeout(reconnectTimer);
  socket?.close();
  state.connection = "connecting";
  const ws = new WebSocket(websocketUrl());
  socket = ws;
  ws.addEventListener("open", () => {
    reconnectDelay = 1000;
    state.connection = "online";
  });
  ws.addEventListener("message", (event) => {
    let entry: LogEntry;
    try {
      entry = JSON.parse(event.data as string) as LogEntry;
    } catch {
      return;
    }
    if (entry.level === "PING" || entry.level === "SYNC") return;
    if (entry.seq <= lastSeq) return;
    lastSeq = entry.seq;
    state.logs.push(entry);
    if (state.logs.length > LOG_LIMIT) state.logs.splice(0, state.logs.length - LOG_LIMIT);
  });
  ws.addEventListener("close", () => {
    if (socket !== ws) return;
    socket = null;
    state.connection = "offline";
    if (!state.authed) return;
    reconnectTimer = window.setTimeout(connectLogs, reconnectDelay);
    reconnectDelay = Math.min(reconnectDelay * 2, 30000);
  });
}

function disconnectLogs(): void {
  window.clearTimeout(reconnectTimer);
  const ws = socket;
  socket = null;
  ws?.close();
  state.connection = "offline";
}

// --------------------------------------------------------------- auth

async function loadAll(): Promise<void> {
  await Promise.all([refreshStatus(), refreshSubscriptions(), loadSettings()]);
}

export async function login(token: string): Promise<boolean> {
  setToken(token.trim());
  try {
    await api("/auth/check");
  } catch (error) {
    const unauthorized = error instanceof ApiError && error.status === 401;
    if (unauthorized) clearToken();
    state.authMessage = unauthorized ? "Token 不正确" : errorText(error);
    return false;
  }
  state.authed = true;
  state.authMessage = "";
  lastSeq = 0;
  clearLogs();
  await loadAll().catch(toastError);
  connectLogs();
  return true;
}

export function logout(message = ""): void {
  clearToken();
  state.authed = false;
  state.authMessage = message;
  disconnectLogs();
}

export async function initStore(): Promise<void> {
  window.addEventListener("auth-required", () => {
    if (state.authed) logout("Token 已失效，请重新输入");
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void poll();
  });
  if (getToken()) await login(getToken());
  state.ready = true;
  void poll();
  pollSubscriptions();
}
