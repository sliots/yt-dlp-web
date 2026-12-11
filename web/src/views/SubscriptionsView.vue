<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { api } from "../api";
import Icon from "../components/Icon.vue";
import SubscriptionEditor from "../components/SubscriptionEditor.vue";
import { formatDuration, fullTime, relativeTime, STATE_LABELS, STATE_TONES, TAB_LABELS } from "../format";
import { navigate, route } from "../router";
import {
  applySubscriptions,
  confirmAction,
  startRun,
  state,
  toast,
  toastError,
} from "../store";
import { ruleLabel, sourceLabel } from "../subscriptionUtils";
import type { Subscription } from "../types";

type StatusFilter = "all" | "enabled" | "disabled" | "problems" | "first";
type SortKey = "manual" | "name" | "recent" | "status";

const filters = reactive({
  query: "",
  status: (route.query.status as StatusFilter) || "all",
  kind: "all" as "all" | "channel" | "playlist",
  sort: "manual" as SortKey,
});
watch(
  () => route.query.status,
  (value) => {
    if (value) filters.status = value as StatusFilter;
  },
);

const selected = ref<Set<string>>(new Set());
const lastClicked = ref<string | null>(null);
const busy = ref(false);

const STATUS_RANK: Record<string, number> = { error: 0, warning: 1, running: 2, queued: 3, stopped: 4, success: 5, skipped: 6, idle: 7 };

const visible = computed(() => {
  const q = filters.query.trim().toLowerCase();
  let items = state.subscriptions.filter((sub) => {
    if (filters.kind !== "all" && sub.kind !== filters.kind) return false;
    if (filters.status === "enabled" && !sub.enabled) return false;
    if (filters.status === "disabled" && sub.enabled) return false;
    if (filters.status === "first" && !sub.first_run) return false;
    if (filters.status === "problems" && !["error", "warning"].includes(sub.runtime.state)) return false;
    if (!q) return true;
    return [sub.name, sub.folder, sub.url, sub.title ?? "", sub.channel_id ?? ""].some((v) =>
      v.toLowerCase().includes(q),
    );
  });
  if (filters.sort === "name") items = [...items].sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
  if (filters.sort === "recent") {
    items = [...items].sort((a, b) =>
      (b.runtime.last_finished_at ?? "").localeCompare(a.runtime.last_finished_at ?? ""),
    );
  }
  if (filters.sort === "status") {
    items = [...items].sort((a, b) => (STATUS_RANK[a.runtime.state] ?? 9) - (STATUS_RANK[b.runtime.state] ?? 9));
  }
  return items;
});

const filtered = computed(
  () => Boolean(filters.query.trim()) || filters.status !== "all" || filters.kind !== "all",
);
const canReorder = computed(() => filters.sort === "manual" && !filtered.value);
const allVisibleSelected = computed(
  () => visible.value.length > 0 && visible.value.every((s) => selected.value.has(s.id)),
);
const counts = computed(() => ({
  total: state.subscriptions.length,
  enabled: state.subscriptions.filter((s) => s.enabled).length,
  problems: state.subscriptions.filter((s) => ["error", "warning"].includes(s.runtime.state)).length,
}));

watch(
  () => state.subscriptions.map((s) => s.id).join(),
  () => {
    const ids = new Set(state.subscriptions.map((s) => s.id));
    selected.value = new Set([...selected.value].filter((id) => ids.has(id)));
  },
);

function toggleSelect(sub: Subscription, event: MouseEvent | KeyboardEvent): void {
  const next = new Set(selected.value);
  if (event.shiftKey && lastClicked.value) {
    const ids = visible.value.map((s) => s.id);
    const [a, b] = [ids.indexOf(lastClicked.value), ids.indexOf(sub.id)].sort((x, y) => x - y);
    if (a >= 0) ids.slice(a, b + 1).forEach((id) => next.add(id));
  } else if (next.has(sub.id)) {
    next.delete(sub.id);
  } else {
    next.add(sub.id);
  }
  lastClicked.value = sub.id;
  selected.value = next;
}

function toggleAll(): void {
  selected.value = allVisibleSelected.value ? new Set() : new Set(visible.value.map((s) => s.id));
}

function clearFilters(): void {
  Object.assign(filters, { query: "", status: "all", kind: "all" });
}

async function bulk(action: "enable" | "disable" | "first_run_on" | "first_run_off" | "delete"): Promise<void> {
  const ids = [...selected.value];
  if (!ids.length) return;
  if (action === "delete") {
    const ok = await confirmAction(
      `删除 ${ids.length} 个订阅`,
      "只删除订阅配置，已下载的文件和下载记录都会保留。",
      { confirmLabel: "删除" },
    );
    if (!ok) return;
  }
  busy.value = true;
  try {
    applySubscriptions(await api("/subscriptions/bulk", { method: "POST", json: { action, ids } }));
    if (action === "delete") selected.value = new Set();
    toast({ enable: "已启用", disable: "已停用", first_run_on: "已标记首次下载", first_run_off: "已取消首次下载", delete: "已删除" }[action]);
  } catch (error) {
    toastError(error);
  } finally {
    busy.value = false;
  }
}

async function runSelected(ids: string[]): Promise<void> {
  const runnable = state.subscriptions.filter((s) => ids.includes(s.id) && s.enabled).map((s) => s.id);
  if (!runnable.length) {
    toast("所选订阅都已停用", "danger");
    return;
  }
  await startRun("selected", runnable);
}

async function toggleEnabled(sub: Subscription): Promise<void> {
  try {
    applySubscriptions(
      await api("/subscriptions/bulk", {
        method: "POST",
        json: { action: sub.enabled ? "disable" : "enable", ids: [sub.id] },
      }),
    );
  } catch (error) {
    toastError(error);
  }
}

// ------------------------------------------------------------- reordering

const dragging = ref<string | null>(null);
const dragOrder = ref<string[] | null>(null);
const listEl = ref<HTMLElement | null>(null);

const displayed = computed(() => {
  if (!dragOrder.value) return visible.value;
  const byId = new Map(state.subscriptions.map((s) => [s.id, s]));
  return dragOrder.value.map((id) => byId.get(id)).filter((s): s is Subscription => Boolean(s));
});

async function saveOrder(ids: string[]): Promise<void> {
  const previous = state.subscriptions;
  const byId = new Map(previous.map((s) => [s.id, s]));
  state.subscriptions = ids.map((id) => byId.get(id)!).filter(Boolean);
  try {
    applySubscriptions(await api("/subscriptions/order", { method: "PUT", json: { ids } }));
  } catch (error) {
    state.subscriptions = previous;
    toastError(error);
  }
}

function startDrag(sub: Subscription, event: PointerEvent): void {
  if (!canReorder.value || event.button !== 0) return;
  event.preventDefault();
  dragging.value = sub.id;
  dragOrder.value = state.subscriptions.map((s) => s.id);
  const move = (e: PointerEvent) => {
    const rows = [...(listEl.value?.querySelectorAll<HTMLElement>("[data-row-id]") ?? [])];
    const order = dragOrder.value;
    if (!order) return;
    let target = rows.length - 1;
    for (let i = 0; i < rows.length; i += 1) {
      const rect = rows[i].getBoundingClientRect();
      if (e.clientY < rect.top + rect.height / 2) {
        target = i;
        break;
      }
    }
    const from = order.indexOf(sub.id);
    if (from === target) return;
    const next = order.filter((id) => id !== sub.id);
    next.splice(target, 0, sub.id);
    dragOrder.value = next;
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", up);
    const order = dragOrder.value;
    const changed = order && order.join() !== state.subscriptions.map((s) => s.id).join();
    dragging.value = null;
    dragOrder.value = null;
    if (order && changed) void saveOrder(order);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", up);
}

function keyMove(sub: Subscription, event: KeyboardEvent): void {
  if (!canReorder.value || !["ArrowUp", "ArrowDown"].includes(event.key)) return;
  event.preventDefault();
  const ids = state.subscriptions.map((s) => s.id);
  const from = ids.indexOf(sub.id);
  const to = event.key === "ArrowUp" ? from - 1 : from + 1;
  if (to < 0 || to >= ids.length) return;
  ids.splice(from, 1);
  ids.splice(to, 0, sub.id);
  void saveOrder(ids).then(() => {
    const handle = listEl.value?.querySelector<HTMLElement>(`[data-row-id="${sub.id}"] .drag-handle`);
    handle?.focus();
  });
}

function openEditor(sub: Subscription): void {
  navigate(`subscriptions/${sub.id}`);
}

function stateOf(sub: Subscription) {
  const value = state.status?.progress?.subscription_id === sub.id ? "running" : sub.runtime.state;
  return { label: STATE_LABELS[value] ?? value, tone: STATE_TONES[value] ?? "neutral", value };
}
</script>

<template>
  <div class="subscriptions">
    <div class="page-head">
      <div>
        <h1>订阅</h1>
        <p class="muted">
          {{ counts.total }} 个订阅，{{ counts.enabled }} 个启用<template v-if="counts.problems">，
            <button class="link" type="button" @click="filters.status = 'problems'">{{ counts.problems }} 个需要处理</button></template>。列表顺序就是执行顺序。
        </p>
      </div>
      <a class="btn primary" href="#/subscriptions/new"><Icon name="plus" />添加订阅</a>
    </div>

    <div class="toolbar">
      <label class="search">
        <Icon name="search" />
        <input v-model="filters.query" type="search" placeholder="搜索名称、文件夹、Handle 或 ID" aria-label="搜索订阅" />
      </label>
      <select v-model="filters.status" aria-label="按状态筛选">
        <option value="all">全部状态</option>
        <option value="enabled">已启用</option>
        <option value="disabled">已停用</option>
        <option value="problems">有问题</option>
        <option value="first">待首次下载</option>
      </select>
      <select v-model="filters.kind" aria-label="按来源筛选">
        <option value="all">频道和播放列表</option>
        <option value="channel">频道</option>
        <option value="playlist">播放列表</option>
      </select>
      <select v-model="filters.sort" aria-label="排序">
        <option value="manual">执行顺序</option>
        <option value="name">名称</option>
        <option value="recent">最近运行</option>
        <option value="status">运行状态</option>
      </select>
    </div>

    <div v-if="selected.size" class="selection-bar" role="region" aria-label="批量操作">
      <strong>已选 {{ selected.size }} 个</strong>
      <div class="selection-actions">
        <button class="btn small primary" type="button" :disabled="busy || Boolean(state.status?.active)" @click="runSelected([...selected])">
          <Icon name="play" />运行
        </button>
        <button class="btn small" type="button" :disabled="busy" @click="bulk('enable')">启用</button>
        <button class="btn small" type="button" :disabled="busy" @click="bulk('disable')">停用</button>
        <button class="btn small" type="button" :disabled="busy" @click="bulk('first_run_on')">标记首次下载</button>
        <button class="btn small" type="button" :disabled="busy" @click="bulk('first_run_off')">取消首次下载</button>
        <button class="btn small danger" type="button" :disabled="busy" @click="bulk('delete')"><Icon name="trash" />删除</button>
      </div>
      <button class="btn small ghost" type="button" @click="selected = new Set()">取消选择</button>
    </div>

    <div class="list-head">
      <label class="check">
        <input type="checkbox" :checked="allVisibleSelected" :indeterminate="selected.size > 0 && !allVisibleSelected" :disabled="!visible.length" @change="toggleAll" />
        <span>{{ filtered ? `选择筛选结果（${visible.length}）` : "全选" }}</span>
      </label>
      <span v-if="!canReorder && state.subscriptions.length > 1" class="muted small">
        {{ filters.sort !== "manual" ? "切换到“执行顺序”后可拖动排序" : "清除筛选后可拖动排序" }}
        <button v-if="filtered" class="link" type="button" @click="clearFilters">清除筛选</button>
      </span>
      <span v-else-if="state.subscriptions.length > 1" class="muted small">拖动 <Icon name="grip" :size="12" /> 或聚焦后按 ↑ ↓ 调整顺序</span>
    </div>

    <div v-if="!state.subscriptionsLoaded" class="empty card">正在加载…</div>
    <div v-else-if="!state.subscriptions.length" class="empty-state card">
      <Icon name="list" :size="28" />
      <h2>还没有订阅</h2>
      <p class="muted">添加一个 YouTube 频道或播放列表，再为它配置一条或多条下载规则。</p>
      <a class="btn primary" href="#/subscriptions/new"><Icon name="plus" />添加订阅</a>
    </div>
    <div v-else-if="!visible.length" class="empty card">
      没有符合条件的订阅。<button class="link" type="button" @click="clearFilters">清除筛选</button>
    </div>

    <ul v-else ref="listEl" class="sub-list" aria-label="订阅列表">
      <li
        v-for="(sub, index) in displayed"
        :key="sub.id"
        class="sub-row"
        :data-row-id="sub.id"
        :class="{ disabled: !sub.enabled, selected: selected.has(sub.id), dragging: dragging === sub.id }"
      >
        <div class="row-lead">
          <button
            v-if="canReorder"
            class="drag-handle"
            type="button"
            :aria-label="`调整 ${sub.name} 的顺序，当前第 ${index + 1} 位`"
            @pointerdown="startDrag(sub, $event)"
            @keydown="keyMove(sub, $event)"
          >
            <Icon name="grip" />
          </button>
          <span v-else class="row-index muted">{{ state.subscriptions.indexOf(sub) + 1 }}</span>
          <input
            type="checkbox"
            :checked="selected.has(sub.id)"
            :aria-label="`选择 ${sub.name}`"
            @click="toggleSelect(sub, $event)"
          />
        </div>
        <button class="row-main" type="button" @click="openEditor(sub)">
          <span class="row-title">
            <Icon :name="sub.kind === 'playlist' ? 'playlist' : 'channel'" />
            <strong>{{ sub.name }}</strong>
            <span v-if="!sub.enabled" class="badge" data-tone="neutral">已停用</span>
            <span v-if="sub.first_run" class="badge" data-tone="accent" title="下次运行检查全部历史内容">首次下载</span>
            <span v-if="sub.members_only === 'download'" class="badge" data-tone="info" title="会下载会员限定视频">含会员</span>
          </span>
          <span class="row-meta muted small">
            <span>{{ sourceLabel(sub) }}</span>
            <span><Icon name="folder" :size="12" /> {{ sub.folder }}</span>
            <span v-if="sub.kind === 'channel'">{{ sub.tabs.map((t) => TAB_LABELS[t]).join(" / ") }}</span>
            <span v-else>播放列表</span>
          </span>
          <span class="rule-chips">
            <span
              v-for="(rule, ruleIndex) in sub.rules"
              :key="rule.id"
              class="chip"
              :data-media="rule.media"
              :class="{ off: !rule.enabled }"
              :title="[rule.include && `包含：${rule.include}`, rule.exclude && `排除：${rule.exclude}`].filter(Boolean).join('\n') || '不过滤标题'"
            >
              <Icon :name="rule.media === 'video' ? 'video' : 'music'" :size="12" />{{ ruleLabel(rule, ruleIndex) }}
            </span>
          </span>
        </button>
        <div class="row-status">
          <span class="badge" :data-tone="stateOf(sub).tone">
            <span v-if="stateOf(sub).value === 'running'" class="dot pulse" />{{ stateOf(sub).label }}
          </span>
          <span class="muted small" :title="fullTime(sub.runtime.last_finished_at)">
            {{ relativeTime(sub.runtime.last_finished_at) }}
            <template v-if="sub.runtime.downloaded"> · 新 {{ sub.runtime.downloaded }}</template>
            <template v-if="sub.runtime.duration_seconds"> · {{ formatDuration(sub.runtime.duration_seconds) }}</template>
          </span>
          <span v-if="sub.runtime.message && ['error', 'warning'].includes(sub.runtime.state)" class="row-message small clamp">
            {{ sub.runtime.message }}
          </span>
        </div>
        <div class="row-actions">
          <label class="switch" :title="sub.enabled ? '停用' : '启用'">
            <input type="checkbox" role="switch" :checked="sub.enabled" :aria-label="`启用 ${sub.name}`" @change="toggleEnabled(sub)" />
            <span />
          </label>
          <button
            class="icon-btn"
            type="button"
            :disabled="!sub.enabled || Boolean(state.status?.active)"
            :title="state.status?.active ? '已有任务在运行' : '立即运行'"
            :aria-label="`立即运行 ${sub.name}`"
            @click="runSelected([sub.id])"
          >
            <Icon name="play" />
          </button>
        </div>
      </li>
    </ul>

    <SubscriptionEditor v-if="route.editing" :key="route.editing" :id="route.editing" />
  </div>
</template>
