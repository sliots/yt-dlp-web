import { uuid } from "./api";
import { MEDIA_LABELS, TAB_LABELS } from "./format";
import type { ChannelTab, Rule, SourceKind, Subscription, SubscriptionDraft } from "./types";

export const ALL_TABS: ChannelTab[] = ["videos", "streams", "shorts"];

export const PRESETS: { label: string; pattern: string }[] = [
  { label: "ASMR / 安眠 / KU100", pattern: "(?i)(ASMR|安眠|KU100)" },
  { label: "歌枠 / 歌回", pattern: "(?i)(歌枠|歌回|karaoke|singing)" },
  { label: "実写", pattern: "(?i)(実写)" },
  { label: "切り抜き / clip", pattern: "(?i)(切り抜き|clip)" },
];

export function newRule(media: Rule["media"] = "audio"): Rule {
  return { id: uuid(), name: "", enabled: true, media, include: "", exclude: "", tabs: [], subfolder: "" };
}

export function emptyDraft(): SubscriptionDraft {
  return {
    name: "",
    url: "",
    channel_id: null,
    title: null,
    resolved_at: null,
    folder: "",
    tabs: ["videos", "streams"],
    playlist_newest: "end",
    enabled: true,
    first_run: true,
    members_only: "skip",
    rules: [newRule("audio")],
  };
}

export function toDraft(sub: Subscription): SubscriptionDraft {
  return {
    name: sub.name,
    url: sub.url,
    channel_id: sub.channel_id ?? null,
    title: sub.title ?? null,
    resolved_at: sub.resolved_at ?? null,
    folder: sub.folder,
    tabs: [...sub.tabs],
    playlist_newest: sub.playlist_newest,
    enabled: sub.enabled,
    first_run: sub.first_run,
    members_only: sub.members_only ?? "skip",
    rules: sub.rules.map((rule) => ({ ...rule, tabs: [...rule.tabs] })),
  };
}

export function detectKind(value: string): SourceKind {
  const raw = value.trim();
  if (/[?&]list=/.test(raw)) return "playlist";
  if (/^(PL|OL|UU|FL|UL|PU)[A-Za-z0-9_-]{16,}$/.test(raw)) return "playlist";
  return "channel";
}

export function sourceLabel(sub: Pick<Subscription, "url" | "kind">): string {
  const url = sub.url;
  const handle = url.match(/youtube\.com\/(@[^/?]+)/);
  if (handle) return decodeURIComponent(handle[1]);
  const list = url.match(/[?&]list=([^&]+)/);
  if (list) return list[1];
  return url.replace(/^https:\/\/www\.youtube\.com\//, "");
}

export function ruleLabel(rule: Rule, index: number): string {
  if (rule.name) return rule.name;
  if (/^\(\?i\)\(ASMR\|安眠\|KU100/.test(rule.include) && !rule.exclude) return `${MEDIA_LABELS[rule.media]} · ASMR`;
  const media = MEDIA_LABELS[rule.media];
  if (!rule.include && !rule.exclude) return `${media} · 全部`;
  const preset = PRESETS.find((p) => p.pattern === rule.include && !rule.exclude);
  if (preset) return `${media} · ${preset.label.split(" / ")[0]}`;
  return `${media} · 规则 ${index + 1}`;
}

export function ruleScope(rule: Rule, sub: Pick<SubscriptionDraft, "tabs">, kind: SourceKind): string {
  if (kind === "playlist") return "";
  const tabs = rule.tabs.length ? rule.tabs : sub.tabs;
  return tabs.map((tab) => TAB_LABELS[tab]).join(" / ");
}

export function sameDraft(a: SubscriptionDraft, b: SubscriptionDraft): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}
