<script setup lang="ts">
import { computed } from "vue";
import { formatCountdown, MODE_LABELS } from "../format";
import { route } from "../router";
import { confirmAction, logout, state } from "../store";
import { setTheme, themePreference, type ThemePreference } from "../theme";
import Icon from "./Icon.vue";

const allLinks = [
  { view: "dashboard", href: "#/", label: "概览", icon: "home" },
  { view: "subscriptions", href: "#/subscriptions", label: "订阅", icon: "list" },
  { view: "browser", href: "#/browser", label: "浏览器", icon: "monitor" },
  { view: "settings", href: "#/settings", label: "设置", icon: "settings" },
] as const;
const links = computed(() =>
  allLinks.filter((link) => link.view !== "browser" || state.status?.browser_available),
);

const themes: { value: ThemePreference; label: string; icon: string }[] = [
  { value: "system", label: "跟随系统", icon: "monitor" },
  { value: "light", label: "浅色", icon: "sun" },
  { value: "dark", label: "深色", icon: "moon" },
];

const pill = computed(() => {
  const status = state.status;
  if (!status) return { tone: "neutral", text: "未知" };
  if (status.state === "running" && status.progress) {
    const p = status.progress;
    return { tone: "info", text: `下载中 ${p.subscription_index + 1}/${p.subscription_total}` };
  }
  if (status.state === "running") return { tone: "info", text: "运行中" };
  if (status.state === "stopping") return { tone: "warning", text: "正在停止" };
  if (status.state === "waiting") {
    return { tone: "neutral", text: `下一轮 ${formatCountdown(status.next_run_seconds)}` };
  }
  return { tone: "neutral", text: "空闲" };
});

const pillTitle = computed(() =>
  state.status?.mode ? MODE_LABELS[state.status.mode] : "当前没有任务",
);

const connectionLabel = computed(
  () => ({ online: "日志已连接", connecting: "正在连接日志", offline: "日志未连接" })[state.connection],
);

function cycleTheme(): void {
  const index = themes.findIndex((t) => t.value === themePreference.value);
  setTheme(themes[(index + 1) % themes.length].value);
}

const currentTheme = computed(() => themes.find((t) => t.value === themePreference.value) ?? themes[0]);

async function signOut(): Promise<void> {
  if (await confirmAction("退出登录", "将从当前浏览器清除 Token。", { confirmLabel: "退出", danger: false })) {
    logout();
  }
}
</script>

<template>
  <header class="topbar">
    <a class="brand" href="#/" aria-label="yt-dlp-web 概览">
      <span class="brand-mark"><Icon name="download" :size="18" /></span>
      <span class="brand-name">yt-dlp-web</span>
    </a>
    <nav class="nav" aria-label="主导航">
      <a
        v-for="link in links"
        :key="link.view"
        class="nav-link"
        :href="link.href"
        :aria-current="route.view === link.view ? 'page' : undefined"
      >
        <Icon :name="link.icon" /><span>{{ link.label }}</span>
      </a>
    </nav>
    <div class="topbar-end">
      <a class="pill" :data-tone="pill.tone" href="#/" :title="pillTitle">
        <span class="dot" :class="{ pulse: state.status?.state === 'running' }" />{{ pill.text }}
      </a>
      <span class="conn" :data-state="state.connection" :title="connectionLabel" role="img" :aria-label="connectionLabel" />
      <button class="icon-btn" type="button" :title="`主题：${currentTheme.label}`" :aria-label="`切换主题，当前${currentTheme.label}`" @click="cycleTheme">
        <Icon :name="currentTheme.icon" />
      </button>
      <button class="icon-btn" type="button" title="退出登录" aria-label="退出登录" @click="signOut">
        <Icon name="power" />
      </button>
    </div>
  </header>
</template>
