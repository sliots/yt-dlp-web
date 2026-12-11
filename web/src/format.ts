import type { ChannelTab, MediaType, RunMode, RuntimeState } from "./types";

export const TAB_LABELS: Record<ChannelTab, string> = {
  videos: "视频",
  streams: "直播",
  shorts: "Shorts",
};

export const MEDIA_LABELS: Record<MediaType, string> = { video: "视频", audio: "音频" };

export const MODE_LABELS: Record<RunMode, string> = {
  once: "单次运行",
  loop: "循环运行",
  first: "首次下载",
  selected: "运行所选",
};

export const STATE_LABELS: Record<RuntimeState, string> = {
  idle: "未运行",
  queued: "排队中",
  running: "下载中",
  success: "成功",
  warning: "有警告",
  error: "失败",
  stopped: "已停止",
  skipped: "已跳过",
};

export const STATE_TONES: Record<RuntimeState, string> = {
  idle: "neutral",
  queued: "info",
  running: "info",
  success: "success",
  warning: "warning",
  error: "danger",
  stopped: "neutral",
  skipped: "neutral",
};

export function formatDuration(seconds: number | undefined | null): string {
  const total = Math.max(0, Math.floor(seconds ?? 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h) return `${h} 小时 ${m} 分`;
  if (m) return `${m} 分 ${s} 秒`;
  return `${s} 秒`;
}

export function formatCountdown(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

export function relativeTime(value: string | null | undefined, now = Date.now()): string {
  if (!value) return "从未";
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return "—";
  const diff = Math.round((now - time) / 1000);
  if (diff < 45) return "刚刚";
  if (diff < 3600) return `${Math.round(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.round(diff / 3600)} 小时前`;
  if (diff < 86400 * 30) return `${Math.round(diff / 86400)} 天前`;
  return new Date(value).toLocaleDateString("zh-CN");
}

export function clockTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString("zh-CN", { hour12: false });
}

export function fullTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("zh-CN", { hour12: false });
}
