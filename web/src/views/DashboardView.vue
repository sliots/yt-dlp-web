<script setup lang="ts">
import { computed } from "vue";
import Icon from "../components/Icon.vue";
import LogPanel from "../components/LogPanel.vue";
import { formatCountdown, formatDuration, fullTime, MODE_LABELS, relativeTime } from "../format";
import { navigate } from "../router";
import { startRun, state, stopRun } from "../store";
import type { RunSummary } from "../types";

const status = computed(() => state.status);
const active = computed(() => Boolean(status.value?.active));
const firstRunCount = computed(
  () => state.subscriptions.filter((s) => s.enabled && s.first_run).length,
);
const enabledCount = computed(() => state.subscriptions.filter((s) => s.enabled).length);

const headline = computed(() => {
  const s = status.value;
  if (!s) return { title: "状态未知", detail: "" };
  if (s.state === "running" && s.progress) {
    return { title: `正在下载：${s.progress.subscription_name}`, detail: s.progress.task_label };
  }
  if (s.state === "running") return { title: "正在准备下载", detail: "" };
  if (s.state === "stopping") return { title: "正在停止", detail: "等待 yt-dlp 退出" };
  if (s.state === "waiting") {
    return {
      title: `下一轮 ${formatCountdown(s.next_run_seconds)}`,
      detail: s.next_run_at ? `将于 ${fullTime(s.next_run_at)} 开始` : "",
    };
  }
  return {
    title: "空闲",
    detail: enabledCount.value ? `${enabledCount.value} 个订阅已启用` : "还没有启用的订阅",
  };
});

const overall = computed(() => {
  const p = status.value?.progress;
  if (!p || !p.subscription_total) return null;
  const taskShare = p.task_total ? (p.task_index + p.percent / 100) / p.task_total : 0;
  return Math.min(100, ((p.subscription_index + taskShare) / p.subscription_total) * 100);
});

const summary = computed<RunSummary | null>(() => status.value?.current_run ?? status.value?.last_run ?? null);
const summaryIsCurrent = computed(() => Boolean(status.value?.current_run));
const OUTCOMES = {
  success: { label: "全部成功", tone: "success" },
  partial: { label: "部分有问题", tone: "warning" },
  failed: { label: "失败", tone: "danger" },
  stopped: { label: "已停止", tone: "neutral" },
} as const;
const outcome = computed(() => {
  const value = summary.value?.outcome;
  if (summaryIsCurrent.value || !value) return { label: "进行中", tone: "info" };
  return OUTCOMES[value];
});

const attention = computed(() =>
  state.subscriptions
    .filter((s) => s.runtime.state === "error" || s.runtime.state === "warning")
    .slice(0, 8),
);
const attentionTotal = computed(
  () => state.subscriptions.filter((s) => ["error", "warning"].includes(s.runtime.state)).length,
);
const cookieMissing = computed(
  () => state.settings?.general.cookies_source === "file" && !state.settings.cookies_file_exists,
);
</script>

<template>
  <div class="dashboard">
    <div v-if="cookieMissing" class="banner" data-tone="warning" role="alert">
      <Icon name="alert" />
      <span>Cookie 文件不存在，下载可能失败。</span>
      <a class="btn small" href="#/settings">去设置</a>
    </div>

    <section class="card hero" :data-state="status?.state ?? 'idle'" aria-labelledby="run-title">
      <div class="hero-main">
        <p class="eyebrow">{{ status?.mode ? MODE_LABELS[status.mode] : "运行状态" }}</p>
        <h1 id="run-title">{{ headline.title }}</h1>
        <p class="muted hero-detail">{{ headline.detail }}</p>
        <div v-if="status?.progress" class="progress-block">
          <div class="progress-meta">
            <span>订阅 {{ status.progress.subscription_index + 1 }}/{{ status.progress.subscription_total }}</span>
            <span>任务 {{ status.progress.task_index + 1 }}/{{ status.progress.task_total }}</span>
            <span>当前 {{ Math.round(status.progress.percent) }}%</span>
          </div>
          <div
            class="progress"
            role="progressbar"
            aria-label="本轮进度"
            :aria-valuenow="Math.round(overall ?? 0)"
            aria-valuemin="0"
            aria-valuemax="100"
          >
            <div class="progress-fill" :style="{ width: `${overall ?? 0}%` }" />
          </div>
        </div>
      </div>
      <div class="hero-actions">
        <template v-if="!active">
          <button class="btn primary" type="button" :disabled="!enabledCount" @click="startRun('once')">
            <Icon name="play" />运行一次
          </button>
          <button class="btn" type="button" @click="startRun('loop')">
            <Icon name="repeat" />开始循环
          </button>
          <button
            class="btn"
            type="button"
            :disabled="!firstRunCount"
            :title="firstRunCount ? '只运行标记为首次下载的订阅' : '没有待首次下载的订阅'"
            @click="startRun('first')"
          >
            <Icon name="star" />首次下载<span v-if="firstRunCount" class="count">{{ firstRunCount }}</span>
          </button>
        </template>
        <button
          v-else
          class="btn danger"
          type="button"
          :disabled="status?.state === 'stopping'"
          @click="stopRun"
        >
          <Icon name="stop" />{{ status?.state === "waiting" ? "停止循环" : "停止" }}
        </button>
      </div>
    </section>

    <div class="dashboard-grid">
      <section class="card" aria-labelledby="summary-title">
        <div class="card-head">
          <h2 id="summary-title">{{ summaryIsCurrent ? "本轮" : "上一轮" }}</h2>
          <span v-if="summary" class="badge" :data-tone="outcome.tone">{{ outcome.label }}</span>
        </div>
        <template v-if="summary">
          <p class="muted small">
            {{ MODE_LABELS[summary.mode] }} · {{ relativeTime(summary.started_at) }}开始 · 用时
            {{ formatDuration(summary.duration_seconds) }}
          </p>
          <dl class="stats">
            <div><dt>订阅</dt><dd>{{ summary.processed }}<small>/{{ summary.total }}</small></dd></div>
            <div data-tone="success"><dt>成功</dt><dd>{{ summary.succeeded }}</dd></div>
            <div data-tone="warning"><dt>警告</dt><dd>{{ summary.warned }}</dd></div>
            <div data-tone="danger"><dt>失败</dt><dd>{{ summary.failed }}</dd></div>
            <div data-tone="accent"><dt>新下载</dt><dd>{{ summary.downloaded }}</dd></div>
            <div><dt>已归档</dt><dd>{{ summary.archived }}</dd></div>
            <div title="标题不匹配、会员限定或直播中"><dt>已跳过</dt><dd>{{ summary.filtered }}</dd></div>
            <div><dt>会员限定</dt><dd>{{ summary.member_only }}</dd></div>
          </dl>
        </template>
        <p v-else class="empty">还没有运行记录。</p>
      </section>

      <section class="card" aria-labelledby="attention-title">
        <div class="card-head">
          <h2 id="attention-title">需要处理</h2>
          <a v-if="attentionTotal" class="link small" href="#/subscriptions?status=problems">查看全部 {{ attentionTotal }}</a>
        </div>
        <ul v-if="attention.length" class="attention">
          <li v-for="sub in attention" :key="sub.id">
            <button type="button" class="attention-item" @click="navigate(`subscriptions/${sub.id}`)">
              <span class="badge" :data-tone="sub.runtime.state === 'error' ? 'danger' : 'warning'">
                {{ sub.runtime.state === "error" ? "失败" : "警告" }}
              </span>
              <span class="attention-text">
                <strong>{{ sub.name }}</strong>
                <span class="muted small clamp">{{ sub.runtime.message || "查看订阅详情" }}</span>
              </span>
              <Icon name="right" />
            </button>
          </li>
        </ul>
        <p v-else class="empty">
          <Icon name="check" /> 最近一次运行没有失败或警告的订阅。
        </p>
      </section>
    </div>

    <LogPanel />
  </div>
</template>
