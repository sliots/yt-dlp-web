<script setup lang="ts">
import type RFBType from "@novnc/novnc";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, getToken } from "../api";
import Icon from "../components/Icon.vue";
import { loadSettings, state, toast, toastError } from "../store";
import type { SettingsResponse } from "../types";

type Phase = "connecting" | "connected" | "disconnected" | "error";

const screen = ref<HTMLElement | null>(null);
const shell = ref<HTMLElement | null>(null);
const phase = ref<Phase>("connecting");
const message = ref("");
const fit = ref(true);
const pasteOpen = ref(false);
const pasteText = ref("");
let rfb: RFBType | null = null;
let RFB: typeof RFBType | null = null;

const profile = computed(() => state.status?.browser_profile || "/firefox/profile");
const usingBrowserCookies = computed(() => {
  const g = state.settings?.general;
  return g?.cookies_source === "browser" && g.cookies_browser === "firefox" && g.cookies_browser_profile === profile.value;
});

const H264_ENCODING = 50;

// Browsers can claim WebCodecs H.264 support yet render blank (green) frames.
// Tight/JPEG is plenty for a login window, so never offer H.264 to the server.
function disableH264(rfbClass: typeof RFBType): void {
  const messages = (rfbClass as unknown as { messages: { clientEncodings: (sock: unknown, encs: number[]) => void } })
    .messages;
  const original = messages.clientEncodings.bind(messages);
  messages.clientEncodings = (sock, encs) => original(sock, encs.filter((enc) => enc !== H264_ENCODING));
}

function url(): string {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${location.host}/ws/browser?token=${encodeURIComponent(getToken())}`;
}

async function connect(): Promise<void> {
  disconnect();
  if (!screen.value) return;
  phase.value = "connecting";
  message.value = "";
  try {
    if (!RFB) {
      RFB = (await import("@novnc/novnc")).default;
      disableH264(RFB);
    }
  } catch (error) {
    phase.value = "error";
    message.value = `无法加载远程桌面组件：${String(error)}`;
    return;
  }
  const client = new RFB(screen.value, url(), { wsProtocols: ["binary"], shared: true });
  client.scaleViewport = fit.value;
  client.clipViewport = !fit.value;
  client.resizeSession = false;
  client.showDotCursor = true;
  client.background = "transparent";
  client.addEventListener("connect", () => {
    phase.value = "connected";
    client.focus();
  });
  client.addEventListener("disconnect", (event) => {
    if (rfb !== client) return;
    const clean = (event as CustomEvent<{ clean: boolean }>).detail?.clean;
    phase.value = clean ? "disconnected" : "error";
    message.value = clean ? "连接已断开" : "无法连接浏览器容器，确认 firefox 服务正在运行";
    rfb = null;
  });
  client.addEventListener("securityfailure", (event) => {
    phase.value = "error";
    message.value = `认证失败：${(event as CustomEvent<{ reason?: string }>).detail?.reason ?? ""}`;
  });
  rfb = client;
}

function disconnect(): void {
  const client = rfb;
  rfb = null;
  client?.disconnect();
}

watch(fit, (value) => {
  if (!rfb) return;
  rfb.scaleViewport = value;
  rfb.clipViewport = !value;
});

function sendPaste(): void {
  if (!rfb || !pasteText.value) return;
  rfb.clipboardPasteFrom(pasteText.value);
  pasteText.value = "";
  pasteOpen.value = false;
  toast("已放入远程剪贴板，在浏览器里按 Ctrl+V 粘贴", "info");
  rfb.focus();
}

async function toggleFullscreen(): Promise<void> {
  if (document.fullscreenElement) await document.exitFullscreen();
  else await shell.value?.requestFullscreen();
}

async function useBrowserCookies(): Promise<void> {
  try {
    state.settings = await api<SettingsResponse>("/settings", {
      method: "PATCH",
      json: { cookies_source: "browser", cookies_browser: "firefox", cookies_browser_profile: profile.value },
    });
    toast("下载将使用这个浏览器的 Cookie");
  } catch (error) {
    toastError(error);
  }
}

onMounted(() => {
  void connect();
  if (!state.settings) void loadSettings().catch(() => undefined);
});
onBeforeUnmount(disconnect);

const phaseLabel = computed(
  () => ({ connecting: "连接中", connected: "已连接", disconnected: "已断开", error: "连接失败" })[phase.value],
);
const phaseTone = computed(
  () => ({ connecting: "info", connected: "success", disconnected: "neutral", error: "danger" })[phase.value],
);
</script>

<template>
  <div class="browser-view">
    <div class="page-head">
      <div>
        <h1>浏览器</h1>
        <p class="muted">
          Firefox 容器的画面，只能通过这里访问。在里面登录 YouTube，下载会读取这个浏览器的 Cookie。
        </p>
      </div>
    </div>

    <div v-if="state.settings && !usingBrowserCookies" class="banner" data-tone="warning">
      <Icon name="alert" />
      <span>当前下载没有使用这个浏览器的 Cookie。</span>
      <button class="btn small" type="button" @click="useBrowserCookies">改用此浏览器</button>
    </div>

    <section ref="shell" class="card browser-shell" aria-label="远程浏览器">
      <div class="browser-toolbar">
        <span class="badge" :data-tone="phaseTone" role="status">{{ phaseLabel }}</span>
        <span v-if="message && phase !== 'connected'" class="muted small">{{ message }}</span>
        <div class="browser-actions">
          <div class="segmented small" role="radiogroup" aria-label="显示方式">
            <button type="button" role="radio" :aria-checked="fit" @click="fit = true">适应窗口</button>
            <button type="button" role="radio" :aria-checked="!fit" @click="fit = false">原始大小</button>
          </div>
          <button class="btn small" type="button" :disabled="phase !== 'connected'" @click="pasteOpen = !pasteOpen">
            <Icon name="copy" />粘贴文本
          </button>
          <button class="btn small" type="button" @click="toggleFullscreen"><Icon name="monitor" />全屏</button>
          <button class="btn small" type="button" @click="connect"><Icon name="refresh" />重新连接</button>
        </div>
      </div>
      <form v-if="pasteOpen" class="paste-row" @submit.prevent="sendPaste">
        <input v-model="pasteText" type="password" autocomplete="off" placeholder="要粘贴到浏览器里的文本（例如密码）" aria-label="要粘贴的文本" />
        <button class="btn small primary" type="submit" :disabled="!pasteText">发送到剪贴板</button>
      </form>
      <div ref="screen" class="browser-screen" />
    </section>
    <p class="hint">
      点击画面后键盘输入会发送到远程浏览器。中文输入请用“粘贴文本”。登录状态保存在 firefox 容器的数据卷里，每轮下载开始时读取最新 Cookie。
    </p>
  </div>
</template>
