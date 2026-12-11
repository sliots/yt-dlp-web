<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { api, ApiError, uuid } from "../api";
import { formatDuration, fullTime, relativeTime, STATE_LABELS, STATE_TONES, TAB_LABELS } from "../format";
import { navigate } from "../router";
import { applySubscriptions, confirmAction, errorText, startRun, state, toast, toastError } from "../store";
import {
  ALL_TABS,
  detectKind,
  emptyDraft,
  newRule,
  sameDraft,
  toDraft,
} from "../subscriptionUtils";
import type { ChannelTab, PreviewResult, ResolveResult, Subscription, SubscriptionDraft } from "../types";
import Icon from "./Icon.vue";
import PreviewPanel from "./PreviewPanel.vue";
import RuleCard from "./RuleCard.vue";

const props = defineProps<{ id: string }>();
const clone = <T,>(value: T): T => JSON.parse(JSON.stringify(value)) as T;

const isNew = computed(() => props.id === "new");
const existing = computed<Subscription | undefined>(() =>
  state.subscriptions.find((s) => s.id === props.id),
);

const pendingCopy = sessionStorage.getItem("ytdlpweb.copy");
sessionStorage.removeItem("ytdlpweb.copy");
const initial: SubscriptionDraft = (() => {
  if (!isNew.value && existing.value) return toDraft(existing.value);
  if (isNew.value && pendingCopy) return JSON.parse(pendingCopy) as SubscriptionDraft;
  return emptyDraft();
})();
const draft = reactive<SubscriptionDraft>(clone(initial));
const baseline = ref<SubscriptionDraft>(clone(initial));
const touched = reactive({ name: Boolean(initial.name), folder: Boolean(initial.folder) });

const dialog = ref<HTMLDialogElement | null>(null);
const sourceInput = ref<HTMLInputElement | null>(null);
const errors = ref<Record<string, string>>({});
const saving = ref(false);
const resolving = ref(false);
const resolveInfo = ref<ResolveResult | null>(null);
const resolveError = ref("");
const preview = ref<PreviewResult | null>(null);
const previewKey = ref("");
const previewLoading = ref(false);
const previewError = ref("");

const kind = computed(() => detectKind(draft.url));
const dirty = computed(() => !sameDraft(draft, baseline.value));
const downloadRoot = computed(() => state.settings?.paths.download_root ?? "/downloads");
const availableTabs = computed<ChannelTab[] | null>(() => resolveInfo.value?.available_tabs ?? null);
const general = computed(() => state.settings?.general);
const notFound = computed(() => !isNew.value && !existing.value && state.subscriptionsLoaded);

const sameSource = computed(() => {
  const url = draft.url.trim().toLowerCase();
  if (!url) return [];
  return state.subscriptions.filter((s) => {
    if (s.id === props.id) return false;
    if (draft.channel_id && s.channel_id === draft.channel_id) return true;
    return s.url.toLowerCase() === url || (resolveInfo.value && s.url.toLowerCase() === resolveInfo.value.url.toLowerCase());
  });
});
const sameFolder = computed(() =>
  state.subscriptions.filter(
    (s) => s.id !== props.id && draft.folder && s.folder.toLowerCase() === draft.folder.trim().toLowerCase(),
  ),
);

const previewMatchCounts = computed(() => {
  if (!preview.value) return new Map<string, number>();
  const counts = new Map<string, number>();
  for (const target of preview.value.targets) {
    for (const item of target.items) {
      if (item.winner_rule_id && !item.archived && !item.live && !item.skipped_members) {
        counts.set(item.winner_rule_id, (counts.get(item.winner_rule_id) ?? 0) + 1);
      }
    }
  }
  return counts;
});

const hasVideo = computed(() => draft.rules.some((r) => r.enabled && r.media === "video"));
const hasAudio = computed(() => draft.rules.some((r) => r.enabled && r.media === "audio"));

watch(
  () => draft.tabs.join(),
  () => {
    for (const rule of draft.rules) {
      rule.tabs = rule.tabs.filter((tab) => draft.tabs.includes(tab));
      if (rule.tabs.length === draft.tabs.length) rule.tabs = [];
    }
  },
);

let applyingResolve = false;
watch(
  () => draft.url,
  (value, old) => {
    if (applyingResolve) return;
    if ((resolveInfo.value || draft.channel_id) && value.trim() !== old?.trim()) {
      resolveInfo.value = null;
      draft.channel_id = null;
      draft.title = null;
      draft.resolved_at = null;
    }
  },
);

function close(force = false): void {
  if (!force && dirty.value) {
    void confirmAction("放弃更改？", "当前订阅有未保存的更改。", { confirmLabel: "放弃更改" }).then((ok) => {
      if (ok) navigate("subscriptions");
    });
    return;
  }
  navigate("subscriptions");
}

function onCancel(event: Event): void {
  event.preventDefault();
  close();
}

async function resolve(): Promise<void> {
  if (!draft.url.trim()) {
    errors.value = { url: "请先输入频道或播放列表地址" };
    return;
  }
  resolving.value = true;
  resolveError.value = "";
  try {
    const result = await api<ResolveResult>("/sources/resolve", { method: "POST", json: { input: draft.url } });
    if (!result.ok) {
      resolveError.value = result.message ?? "解析失败";
      return;
    }
    applyingResolve = true;
    draft.url = result.url;
    await nextTick();
    applyingResolve = false;
    resolveInfo.value = result;
    draft.channel_id = result.channel_id;
    draft.title = result.title;
    draft.resolved_at = result.resolved_at;
    if (!touched.name || !draft.name) draft.name = result.suggested_name;
    if (!touched.folder || !draft.folder) draft.folder = result.suggested_folder;
    if (result.available_tabs && isNew.value) {
      const preferred = draft.tabs.filter((t) => result.available_tabs!.includes(t));
      draft.tabs = preferred.length ? preferred : [result.available_tabs[0]];
    }
    const { url: _url, ...rest } = errors.value;
    errors.value = rest;
  } catch (error) {
    resolveError.value = errorText(error);
  } finally {
    resolving.value = false;
  }
}

function toggleTab(tab: ChannelTab): void {
  const next = draft.tabs.includes(tab) ? draft.tabs.filter((t) => t !== tab) : [...draft.tabs, tab];
  draft.tabs = ALL_TABS.filter((t) => next.includes(t));
}

function addRule(media: "video" | "audio"): void {
  draft.rules.push(newRule(media));
}

function removeRule(index: number): void {
  draft.rules.splice(index, 1);
}

function duplicateRule(index: number): void {
  const copy = { ...clone(draft.rules[index]), id: uuid() };
  draft.rules.splice(index + 1, 0, copy);
}

function moveRule(index: number, delta: number): void {
  const target = index + delta;
  if (target < 0 || target >= draft.rules.length) return;
  const [rule] = draft.rules.splice(index, 1);
  draft.rules.splice(target, 0, rule);
}

function payload(): SubscriptionDraft {
  const value = clone(draft as SubscriptionDraft);
  value.url = value.url.trim();
  value.name = value.name.trim();
  value.folder = value.folder.trim();
  if (kind.value === "playlist") value.tabs = [];
  return value;
}

async function save(runAfter = false): Promise<void> {
  saving.value = true;
  errors.value = {};
  try {
    let id = props.id;
    if (isNew.value) {
      const result = await api<{ id: string; items: Subscription[] }>("/subscriptions", { method: "POST", json: payload() });
      applySubscriptions(result);
      id = result.id;
    } else {
      applySubscriptions(await api(`/subscriptions/${props.id}`, { method: "PUT", json: payload() }));
    }
    baseline.value = clone(toRaw());
    toast(isNew.value ? "订阅已添加" : "订阅已保存");
    if (runAfter) await startRun("selected", [id]);
    navigate("subscriptions");
  } catch (error) {
    if (error instanceof ApiError && Object.keys(error.fields).length) {
      errors.value = error.fields;
      await nextTick();
      dialog.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
    }
    toastError(error);
  } finally {
    saving.value = false;
  }
}

function toRaw(): SubscriptionDraft {
  return clone(draft as SubscriptionDraft);
}

async function runPreview(limit: number): Promise<void> {
  previewLoading.value = true;
  previewError.value = "";
  try {
    preview.value = await api<PreviewResult>("/preview", {
      method: "POST",
      json: { subscription: payload(), limit },
    });
    previewKey.value = JSON.stringify([draft.url, draft.tabs, draft.playlist_newest, draft.rules]);
  } catch (error) {
    if (error instanceof ApiError && Object.keys(error.fields).length) {
      errors.value = Object.fromEntries(
        Object.entries(error.fields).map(([key, value]) => [key.replace(/^subscription\./, ""), value]),
      );
    }
    previewError.value = errorText(error);
  } finally {
    previewLoading.value = false;
  }
}

const previewStale = computed(
  () => Boolean(preview.value) && previewKey.value !== JSON.stringify([draft.url, draft.tabs, draft.playlist_newest, draft.rules]),
);

async function remove(): Promise<void> {
  if (!existing.value) return;
  const ok = await confirmAction(`删除“${existing.value.name}”`, "只删除订阅配置，已下载的文件和下载记录都会保留。", { confirmLabel: "删除" });
  if (!ok) return;
  try {
    applySubscriptions(await api(`/subscriptions/${props.id}`, { method: "DELETE" }));
    toast("订阅已删除");
    navigate("subscriptions");
  } catch (error) {
    toastError(error);
  }
}

async function runNow(): Promise<void> {
  if (dirty.value || isNew.value) {
    await save(true);
    return;
  }
  if (await startRun("selected", [props.id])) navigate("subscriptions");
}

async function duplicate(): Promise<void> {
  if (dirty.value) {
    const ok = await confirmAction("复制订阅", "副本会包含当前未保存的更改，原订阅的这些更改不会保存。", {
      confirmLabel: "继续复制",
      danger: false,
    });
    if (!ok) return;
  }
  const copy = payload();
  copy.name = `${copy.name}（副本）`;
  copy.rules = copy.rules.map((rule) => ({ ...rule, id: uuid() }));
  sessionStorage.setItem("ytdlpweb.copy", JSON.stringify(copy));
  baseline.value = toRaw();
  navigate("subscriptions/new");
}

onMounted(async () => {
  dialog.value?.showModal();
  await nextTick();
  if (isNew.value && !draft.url) sourceInput.value?.focus();
});

const runtime = computed(() => existing.value?.runtime);
</script>

<template>
  <dialog ref="dialog" class="drawer" aria-labelledby="editor-title" @cancel="onCancel">
    <form class="drawer-inner" novalidate @submit.prevent="save()">
      <header class="drawer-head">
        <div>
          <p class="eyebrow">{{ isNew ? "新订阅" : kind === "playlist" ? "播放列表" : "频道" }}</p>
          <h2 id="editor-title">{{ isNew ? "添加订阅" : existing?.name ?? "订阅" }}</h2>
        </div>
        <button class="icon-btn" type="button" aria-label="关闭" @click="close()"><Icon name="x" /></button>
      </header>

      <div v-if="notFound" class="drawer-body">
        <p class="banner" data-tone="warning"><Icon name="alert" />订阅不存在或已被删除。</p>
      </div>

      <div v-else class="drawer-body">
        <p v-if="errors._" class="banner" data-tone="danger" role="alert"><Icon name="alert" />{{ errors._ }}</p>

        <section v-if="runtime && runtime.state !== 'idle'" class="last-run">
          <span class="badge" :data-tone="STATE_TONES[runtime.state]">{{ STATE_LABELS[runtime.state] }}</span>
          <span class="muted small" :title="fullTime(runtime.last_finished_at)">
            上次运行 {{ relativeTime(runtime.last_finished_at) }} · 新下载 {{ runtime.downloaded ?? 0 }} · 已归档 {{ runtime.archived ?? 0 }} ·
            用时 {{ formatDuration(runtime.duration_seconds) }}
          </span>
          <ul v-if="runtime.tasks?.some((t) => t.outcome !== 'success')" class="task-issues small">
            <li v-for="(task, i) in runtime.tasks.filter((t) => t.outcome !== 'success')" :key="i">
              <span class="badge" :data-tone="STATE_TONES[task.outcome]">{{ STATE_LABELS[task.outcome] }}</span>
              {{ task.rule_label }}<template v-if="task.tab"> · {{ TAB_LABELS[task.tab] }}</template>：{{ task.message }}
            </li>
          </ul>
        </section>

        <section class="form-section" aria-labelledby="sec-source">
          <h3 id="sec-source">来源</h3>
          <div class="field">
            <label class="field-label" for="sub-url">YouTube 频道或播放列表</label>
            <div class="input-group">
              <input
                id="sub-url"
                ref="sourceInput"
                v-model="draft.url"
                placeholder="@handle、频道 URL、UC ID 或播放列表 URL"
                autocomplete="off"
                spellcheck="false"
                :aria-invalid="Boolean(errors.url)"
                @keydown.enter.prevent="resolve"
              />
              <button class="btn" type="button" :disabled="resolving" @click="resolve">
                <Icon :name="resolving ? 'clock' : 'search'" />{{ resolving ? "解析中…" : "解析" }}
              </button>
            </div>
            <p v-if="errors.url" class="field-error">{{ errors.url }}</p>
            <p v-else-if="resolveError" class="field-error">{{ resolveError }}</p>
            <p v-else-if="resolveInfo" class="resolved small">
              <Icon name="check" :size="14" />
              {{ resolveInfo.kind === "playlist" ? "播放列表" : "频道" }}：<strong>{{ resolveInfo.title ?? "未获取到标题" }}</strong>
              <template v-if="resolveInfo.playlist_count != null"> · {{ resolveInfo.playlist_count }} 个视频</template>
              <template v-if="resolveInfo.kind === 'playlist' && resolveInfo.uploader"> · {{ resolveInfo.uploader }}</template>
              <template v-if="resolveInfo.channel_id && resolveInfo.kind === 'channel'"> · <span class="mono">{{ resolveInfo.channel_id }}</span></template>
            </p>
            <p v-else-if="draft.title" class="hint">已解析：{{ draft.title }}<template v-if="draft.channel_id"> · <span class="mono">{{ draft.channel_id }}</span></template></p>
            <p v-else class="hint">解析会联网读取名称并自动填写下面的字段，也可以直接手动填写。</p>
          </div>
          <p v-if="sameSource.length" class="banner" data-tone="info">
            <Icon name="info" />
            已有 {{ sameSource.length }} 个订阅使用同一来源（{{ sameSource.map((s) => s.name).join("、") }}）。可以共存：规则互相独立，已下载的视频不会重复下载。
          </p>
        </section>

        <section class="form-section" aria-labelledby="sec-basic">
          <h3 id="sec-basic">基本信息</h3>
          <div class="field-row">
            <div class="field">
              <label class="field-label" for="sub-name">名称</label>
              <input id="sub-name" v-model="draft.name" maxlength="200" :aria-invalid="Boolean(errors.name)" @input="touched.name = true" />
              <p v-if="errors.name" class="field-error">{{ errors.name }}</p>
            </div>
            <div class="field">
              <label class="field-label" for="sub-folder">文件夹</label>
              <input id="sub-folder" v-model="draft.folder" maxlength="200" :aria-invalid="Boolean(errors.folder)" @input="touched.folder = true" />
              <p v-if="errors.folder" class="field-error">{{ errors.folder }}</p>
              <p v-else class="hint mono">{{ downloadRoot }}/{{ draft.folder || "…" }}</p>
            </div>
          </div>
          <p v-if="sameFolder.length" class="hint warning-text">
            <Icon name="alert" :size="14" /> 文件夹也被 {{ sameFolder.map((s) => s.name).join("、") }} 使用，文件会放在一起。
          </p>
          <p v-if="!isNew && existing && draft.folder.trim() !== existing.folder" class="hint">修改文件夹只影响之后的下载，已有文件不会移动。</p>
          <div class="toggles">
            <label class="toggle">
              <span class="switch"><input v-model="draft.enabled" type="checkbox" role="switch" /><span /></span>
              <span><strong>启用</strong><span class="hint">停用后循环运行会跳过这个订阅。</span></span>
            </label>
            <label class="toggle">
              <span class="switch"><input v-model="draft.first_run" type="checkbox" role="switch" /><span /></span>
              <span>
                <strong>首次下载</strong>
                <span class="hint">下次运行检查最多 {{ general?.first_run_limit ?? 99999 }} 条历史内容，全部成功后自动关闭。关闭时每次只检查最新 {{ general?.normal_limit ?? 20 }} 条。</span>
              </span>
            </label>
            <label class="toggle">
              <span class="switch">
                <input
                  type="checkbox"
                  role="switch"
                  :checked="draft.members_only === 'download'"
                  @change="draft.members_only = ($event.target as HTMLInputElement).checked ? 'download' : 'skip'"
                /><span />
              </span>
              <span>
                <strong>下载会员限定内容</strong>
                <span class="hint">
                  需要内置浏览器登录的账号已加入该频道会员。关闭时会员视频直接跳过，不再请求视频页面。
                  开启后每次只检查最新内容；要补下载以前的会员视频，同时打开“首次下载”。
                </span>
                <span v-if="existing?.known_members" class="hint">
                  已记录 {{ existing.known_members }} 个会员视频（来自没有会员标记的列表）。
                </span>
              </span>
            </label>
          </div>
        </section>

        <section class="form-section" aria-labelledby="sec-scope">
          <h3 id="sec-scope">内容范围</h3>
          <template v-if="kind === 'channel'">
            <div class="chip-toggles" role="group" aria-label="频道内容类型">
              <button
                v-for="tab in ALL_TABS"
                :key="tab"
                type="button"
                class="chip-toggle"
                :aria-pressed="draft.tabs.includes(tab)"
                :title="availableTabs && !availableTabs.includes(tab) ? '解析结果显示该频道没有这个分页' : ''"
                @click="toggleTab(tab)"
              >
                <Icon v-if="draft.tabs.includes(tab)" name="check" :size="12" />{{ TAB_LABELS[tab] }}
                <span v-if="availableTabs && !availableTabs.includes(tab)" class="muted">（无）</span>
              </button>
            </div>
            <p v-if="errors.tabs" class="field-error">{{ errors.tabs }}</p>
            <p v-else class="hint">每个分页单独检查最新内容。</p>
          </template>
          <template v-else>
            <div class="field">
              <span class="field-label">最新内容在列表的</span>
              <div class="segmented" role="radiogroup" aria-label="最新内容位置">
                <button type="button" role="radio" :aria-checked="draft.playlist_newest === 'end'" @click="draft.playlist_newest = 'end'">末尾</button>
                <button type="button" role="radio" :aria-checked="draft.playlist_newest === 'start'" @click="draft.playlist_newest = 'start'">开头</button>
              </div>
              <p class="hint">
                自己整理的播放列表通常把新视频加在末尾；频道自动生成的“上传”列表最新的在开头。
                每次检查{{ draft.playlist_newest === "end" ? "末尾" : "开头" }}的 {{ general?.normal_limit ?? 20 }} 条。
              </p>
            </div>
          </template>
        </section>

        <section class="form-section" aria-labelledby="sec-rules">
          <div class="section-head">
            <div>
              <h3 id="sec-rules">下载规则</h3>
              <p class="hint">
                每条规则独立匹配标题，可以重叠。<strong>视频规则优先</strong>：同一个视频同时匹配视频和音频规则时只下载视频。
                所有规则共用下载记录，下载过的视频不会再次下载。
              </p>
            </div>
          </div>
          <p v-if="!hasVideo && !hasAudio" class="banner" data-tone="warning"><Icon name="alert" />没有启用的规则，这个订阅不会下载任何内容。</p>
          <div class="rules">
            <RuleCard
              v-for="(rule, index) in draft.rules"
              :key="rule.id"
              :rule="rule"
              :index="index"
              :total="draft.rules.length"
              :kind="kind"
              :subscription-tabs="draft.tabs"
              :folder="draft.folder"
              :download-root="downloadRoot"
              :errors="errors"
              :match-count="preview && !previewStale ? (previewMatchCounts.get(rule.id!) ?? 0) : null"
              @remove="removeRule(index)"
              @duplicate="duplicateRule(index)"
              @move="moveRule(index, $event)"
            />
          </div>
          <div class="add-rule">
            <button class="btn ghost small" type="button" :disabled="draft.rules.length >= 20" @click="addRule('video')">
              <Icon name="plus" />视频规则
            </button>
            <button class="btn ghost small" type="button" :disabled="draft.rules.length >= 20" @click="addRule('audio')">
              <Icon name="plus" />音频规则
            </button>
          </div>
        </section>

        <PreviewPanel
          class="form-section"
          :result="preview"
          :rules="draft.rules"
          :loading="previewLoading"
          :stale="previewStale"
          :error="previewError"
          @run="runPreview"
        />
      </div>

      <footer class="drawer-foot">
        <div class="foot-secondary">
          <template v-if="!isNew && existing">
            <button class="btn ghost danger-text" type="button" @click="remove"><Icon name="trash" />删除</button>
            <button class="btn ghost" type="button" @click="duplicate"><Icon name="copy" />复制</button>
          </template>
        </div>
        <div class="foot-primary">
          <button
            v-if="!notFound"
            class="btn"
            type="button"
            :disabled="saving || Boolean(state.status?.active) || !draft.enabled"
            :title="state.status?.active ? '已有任务在运行' : !draft.enabled ? '订阅已停用' : ''"
            @click="runNow"
          >
            <Icon name="play" />{{ dirty || isNew ? "保存并运行" : "立即运行" }}
          </button>
          <button v-if="!notFound" class="btn primary" type="submit" :disabled="saving || (!dirty && !isNew)">
            <Icon name="save" />{{ saving ? "保存中…" : "保存" }}
          </button>
        </div>
      </footer>
    </form>
  </dialog>
</template>
