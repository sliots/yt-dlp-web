export type SourceKind = "channel" | "playlist";
export type ChannelTab = "videos" | "streams" | "shorts";
export type MediaType = "video" | "audio";
export type Outcome = "success" | "warning" | "error" | "stopped" | "skipped";
export type RuntimeState = "idle" | "queued" | "running" | Outcome;

export interface Rule {
  id?: string;
  name: string;
  enabled: boolean;
  media: MediaType;
  include: string;
  exclude: string;
  tabs: ChannelTab[];
  subfolder: string;
}

export interface SubscriptionDraft {
  name: string;
  url: string;
  channel_id: string | null;
  title: string | null;
  resolved_at: string | null;
  folder: string;
  tabs: ChannelTab[];
  playlist_newest: "start" | "end";
  enabled: boolean;
  first_run: boolean;
  members_only: "skip" | "download";
  rules: Rule[];
}

export interface Counters {
  downloaded: number;
  archived: number;
  filtered: number;
  member_only: number;
  errors: number;
  warnings: number;
}

export interface TaskRuntime extends Counters {
  rule_id: string;
  rule_label: string;
  tab: ChannelTab | null;
  media: MediaType;
  outcome: Outcome;
  message: string;
  duration_seconds: number;
}

export interface Runtime extends Partial<Counters> {
  state: RuntimeState;
  outcome?: Outcome;
  message?: string;
  last_started_at?: string;
  last_finished_at?: string;
  duration_seconds?: number;
  tasks?: TaskRuntime[];
}

export interface Subscription extends SubscriptionDraft {
  id: string;
  kind: SourceKind;
  rules: (Rule & { id: string })[];
  output_path: string;
  runtime: Runtime;
  same_source: string[];
  same_folder: string[];
  known_members: number;
}

export interface RunSummary extends Counters {
  started_at: string;
  finished_at: string | null;
  duration_seconds: number;
  mode: RunMode;
  outcome: "success" | "partial" | "failed" | "stopped" | null;
  total: number;
  processed: number;
  succeeded: number;
  warned: number;
  failed: number;
}

export type RunMode = "once" | "loop" | "first" | "selected";

export interface Progress {
  subscription_id: string;
  subscription_name: string;
  subscription_index: number;
  subscription_total: number;
  task_index: number;
  task_total: number;
  task_label: string;
  percent: number;
}

export interface Status {
  state: "idle" | "running" | "waiting" | "stopping";
  active: boolean;
  mode: RunMode | null;
  progress: Progress | null;
  next_run_at: string | null;
  next_run_seconds: number;
  current_run: RunSummary | null;
  last_run: RunSummary | null;
  self_update_enabled: boolean;
  browser_available: boolean;
  browser_profile: string;
}

export interface GeneralSettings {
  proxy_url: string;
  sleep_requests: number;
  sleep_time: string;
  wait_time_minutes: number;
  autostart_loop: boolean;
  dateafter: string;
  filename_format: string;
  normal_limit: number;
  first_run_limit: number;
  normal_timeout: number;
  first_run_timeout: number;
  cookies_source: "file" | "browser" | "none";
  cookies_browser: string;
  cookies_browser_profile: string;
  cookies_browser_container: string;
  po_token_enabled: boolean;
  po_token_base_url: string;
  log_max_history: number;
  youtube_player_client: string;
}

export interface SettingsResponse {
  general: GeneralSettings;
  paths: { download_root: string; config_dir: string; archive_file: string; cookies_file: string };
  cookies_file_exists: boolean;
  self_update_enabled: boolean;
}

export interface ResolveResult {
  ok: boolean;
  message?: string;
  kind: SourceKind;
  url: string;
  channel_id: string | null;
  title: string | null;
  uploader: string | null;
  playlist_count: number | null;
  available_tabs: ChannelTab[] | null;
  suggested_name: string;
  suggested_folder: string;
  resolved_at: string;
}

export interface PreviewItem {
  id: string;
  title: string;
  url: string;
  matched_rule_ids: string[];
  winner_rule_id: string | null;
  archived: boolean;
  live: boolean;
  members_only: boolean;
  skipped_members: boolean;
}

export interface PreviewTarget {
  tab: ChannelTab | null;
  url: string;
  ok: boolean;
  error: string;
  items: PreviewItem[];
}

export interface PreviewResult {
  ok: boolean;
  items_spec: string;
  targets: PreviewTarget[];
}

export interface LogEntry {
  seq: number;
  ts: string;
  level: string;
  msg: string;
}
