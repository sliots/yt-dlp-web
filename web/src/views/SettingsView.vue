<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { api, ApiError } from "../api";
import Icon from "../components/Icon.vue";
import { formatDuration } from "../format";
import { confirmAction, errorText, loadSettings, state, toast, toastError } from "../store";
import type { GeneralSettings, SettingsResponse } from "../types";

const form = reactive<GeneralSettings>({ ...(state.settings?.general as GeneralSettings) });
const baseline = ref(JSON.stringify(state.settings?.general ?? {}));
const errors = ref<Record<string, string>>({});
const saving = ref(false);
const cookieText = ref("");
const cookieFile = ref<HTMLInputElement | null>(null);
const cookieBusy = ref(false);
const updating = ref(false);

watch(
  () => state.settings?.general,
  (value) => {
    if (value && !dirty.value) {
      Object.assign(form, value);
      baseline.value = JSON.stringify(value);
    }
  },
);

const dirty = computed(() => JSON.stringify(form) !== baseline.value);
const paths = computed(() => state.settings?.paths);
const dateValue = computed({
  get: () => (/^\d{8}$/.test(form.dateafter) ? `${form.dateafter.slice(0, 4)}-${form.dateafter.slice(4, 6)}-${form.dateafter.slice(6)}` : ""),
  set: (value: string) => {
    form.dateafter = value ? value.replaceAll("-", "") : "20000101";
  },
});

const filenameExample = computed(() =>
  form.filename_format
    .replace(/%\(upload_date>([^)]+)\)s/g, (_, fmt: string) =>
      fmt.replace("%Y", "2026").replace("%m", "03").replace("%d", "14"),
    )
    .replace(/%\(upload_date\)s/g, "20260314")
    .replace(/%\(title\)[^a-z]*[sB]/g, "视频标题")
    .replace(/%\(id\)s/g, "dQw4w9WgXcQ")
    .replace(/%\(ext\)s/g, "m4a")
    .replace(/%\((uploader|channel)\)s/g, "频道名"),
);

function err(field: keyof GeneralSettings): string {
  return errors.value[field] ?? "";
}

function reset(): void {
  if (state.settings) Object.assign(form, state.settings.general);
  errors.value = {};
}

async function save(): Promise<void> {
  saving.value = true;
  errors.value = {};
  try {
    const result = await api<SettingsResponse>("/settings", { method: "PATCH", json: { ...form } });
    state.settings = result;
    Object.assign(form, result.general);
    baseline.value = JSON.stringify(result.general);
    toast("设置已保存，下一轮运行生效");
  } catch (error) {
    if (error instanceof ApiError) errors.value = error.fields;
    toastError(error);
  } finally {
    saving.value = false;
  }
}

async function uploadCookies(): Promise<void> {
  const file = cookieFile.value?.files?.[0];
  if (!file) {
    toast("请先选择 cookies.txt", "danger");
    return;
  }
  const data = new FormData();
  data.append("file", file);
  cookieBusy.value = true;
  try {
    state.settings = await api<SettingsResponse>("/cookies", { method: "POST", body: data });
    if (cookieFile.value) cookieFile.value.value = "";
    toast("Cookie 已更新");
  } catch (error) {
    toastError(error);
  } finally {
    cookieBusy.value = false;
  }
}

async function saveCookieText(): Promise<void> {
  if (!cookieText.value.trim()) return;
  cookieBusy.value = true;
  try {
    state.settings = await api<SettingsResponse>("/cookies/text", {
      method: "POST",
      json: { content: cookieText.value },
    });
    cookieText.value = "";
    toast("Cookie 已更新");
  } catch (error) {
    toastError(error);
  } finally {
    cookieBusy.value = false;
  }
}

async function updateYtdlp(): Promise<void> {
  updating.value = true;
  try {
    const result = await api<{ ok: boolean; reason?: string }>("/system/update-ytdlp", { method: "POST" });
    toast(result.reason || (result.ok ? "yt-dlp 已更新" : "更新失败"), result.ok ? "success" : "danger");
  } catch (error) {
    toastError(error);
  } finally {
    updating.value = false;
  }
}

async function restart(): Promise<void> {
  const ok = await confirmAction("重启服务", "正在进行的下载会被中断。循环等待时间会保留。", { confirmLabel: "重启" });
  if (!ok) return;
  try {
    await api("/system/restart", { method: "POST" });
    toast("服务正在重启…", "info");
    setTimeout(() => location.reload(), 4000);
  } catch (error) {
    toast(errorText(error), "danger");
  }
}

void loadSettings().catch(() => undefined);
</script>

<template>
  <form class="settings" novalidate @submit.prevent="save">
    <div class="page-head">
      <div>
        <h1>设置</h1>
        <p class="muted">修改从下一轮运行开始生效。下载目录、配置目录和 Cookie 路径由容器环境变量决定。</p>
      </div>
    </div>

    <div class="settings-grid">
      <section class="card settings-card" aria-labelledby="set-download">
        <h2 id="set-download"><Icon name="download" />下载</h2>
        <div class="field-row">
          <div class="field">
            <label class="field-label" for="normal-limit">每次检查最新</label>
            <div class="input-suffix"><input id="normal-limit" v-model.number="form.normal_limit" type="number" min="1" max="99999" :aria-invalid="Boolean(err('normal_limit'))" /><span>条</span></div>
            <p v-if="err('normal_limit')" class="field-error">{{ err("normal_limit") }}</p>
          </div>
          <div class="field">
            <label class="field-label" for="first-limit">首次下载最多检查</label>
            <div class="input-suffix"><input id="first-limit" v-model.number="form.first_run_limit" type="number" min="1" max="99999" :aria-invalid="Boolean(err('first_run_limit'))" /><span>条</span></div>
            <p v-if="err('first_run_limit')" class="field-error">{{ err("first_run_limit") }}</p>
          </div>
        </div>
        <div class="field">
          <label class="field-label" for="dateafter">只下载此日期之后上传的内容</label>
          <input id="dateafter" v-model="dateValue" type="date" :aria-invalid="Boolean(err('dateafter'))" />
          <p v-if="err('dateafter')" class="field-error">{{ err("dateafter") }}</p>
        </div>
        <div class="field">
          <label class="field-label" for="filename">文件名格式</label>
          <input id="filename" v-model="form.filename_format" class="mono" spellcheck="false" :aria-invalid="Boolean(err('filename_format'))" />
          <p v-if="err('filename_format')" class="field-error">{{ err("filename_format") }}</p>
          <p v-else class="hint">示例：<span class="mono">{{ filenameExample }}</span>。标题超长时自动截断，失败时用短标题重试。</p>
        </div>
        <div class="field-row">
          <div class="field">
            <label class="field-label" for="normal-timeout">单个任务超时</label>
            <div class="input-suffix"><input id="normal-timeout" v-model.number="form.normal_timeout" type="number" min="1" :aria-invalid="Boolean(err('normal_timeout'))" /><span>分钟</span></div>
          </div>
          <div class="field">
            <label class="field-label" for="first-timeout">首次下载任务超时</label>
            <div class="input-suffix"><input id="first-timeout" v-model.number="form.first_run_timeout" type="number" min="1" :aria-invalid="Boolean(err('first_run_timeout'))" /><span>分钟</span></div>
          </div>
        </div>
      </section>

      <section class="card settings-card" aria-labelledby="set-schedule">
        <h2 id="set-schedule"><Icon name="clock" />调度</h2>
        <div class="field">
          <label class="field-label" for="wait">循环间隔</label>
          <div class="input-suffix"><input id="wait" v-model.number="form.wait_time_minutes" type="number" min="1" :aria-invalid="Boolean(err('wait_time_minutes'))" /><span>分钟</span></div>
          <p class="hint">{{ err("wait_time_minutes") || `一轮结束后等待 ${formatDuration(form.wait_time_minutes * 60)} 再开始下一轮。` }}</p>
        </div>
        <label class="toggle">
          <span class="switch"><input v-model="form.autostart_loop" type="checkbox" role="switch" /><span /></span>
          <span><strong>服务启动后自动开始循环</strong><span class="hint">重启后会继续之前的等待倒计时。</span></span>
        </label>
        <div class="field-row">
          <div class="field">
            <label class="field-label" for="sleep-time">任务之间休眠</label>
            <input id="sleep-time" v-model="form.sleep_time" placeholder="5s" :aria-invalid="Boolean(err('sleep_time'))" />
            <p class="hint" :class="{ 'field-error': err('sleep_time') }">{{ err("sleep_time") || "例如 5s、1m、0.5h" }}</p>
          </div>
          <div class="field">
            <label class="field-label" for="sleep-requests">请求之间休眠</label>
            <div class="input-suffix"><input id="sleep-requests" v-model.number="form.sleep_requests" type="number" min="0" max="120" step="0.5" :aria-invalid="Boolean(err('sleep_requests'))" /><span>秒</span></div>
          </div>
        </div>
      </section>

      <section class="card settings-card" aria-labelledby="set-network">
        <h2 id="set-network"><Icon name="external" />网络</h2>
        <div class="field">
          <label class="field-label" for="proxy">代理</label>
          <input id="proxy" v-model="form.proxy_url" placeholder="不使用代理，例如 http://192.168.1.2:7890" spellcheck="false" :aria-invalid="Boolean(err('proxy_url'))" />
          <p v-if="err('proxy_url')" class="field-error">{{ err("proxy_url") }}</p>
        </div>
        <div class="field">
          <label class="field-label" for="player-client">YouTube 客户端（高级）</label>
          <input id="player-client" v-model.trim="form.youtube_player_client" class="mono" placeholder="留空使用 yt-dlp 默认" spellcheck="false" :aria-invalid="Boolean(err('youtube_player_client'))" />
          <p class="hint" :class="{ 'field-error': err('youtube_player_client') }">
            {{ err("youtube_player_client") || "传给 --extractor-args youtube:player_client。默认值随 yt-dlp 更新，一般不用改；例如 tv,web_safari。" }}
          </p>
        </div>
        <label class="toggle">
          <span class="switch"><input v-model="form.po_token_enabled" type="checkbox" role="switch" /><span /></span>
          <span><strong>使用 PO Token 服务</strong><span class="hint">通过 bgutil provider 生成 PO Token，减少 403 和机器人验证。</span></span>
        </label>
        <div v-if="form.po_token_enabled" class="field">
          <label class="field-label" for="po-url">PO Token 服务地址</label>
          <input id="po-url" v-model="form.po_token_base_url" type="url" spellcheck="false" :aria-invalid="Boolean(err('po_token_base_url'))" />
          <p v-if="err('po_token_base_url')" class="field-error">{{ err("po_token_base_url") }}</p>
        </div>
      </section>

      <section class="card settings-card" aria-labelledby="set-cookies">
        <h2 id="set-cookies"><Icon name="lock" />Cookie</h2>
        <div class="segmented" role="radiogroup" aria-label="Cookie 来源">
          <button type="button" role="radio" :aria-checked="form.cookies_source === 'file'" @click="form.cookies_source = 'file'">cookies.txt</button>
          <button type="button" role="radio" :aria-checked="form.cookies_source === 'browser'" @click="form.cookies_source = 'browser'">浏览器配置</button>
          <button type="button" role="radio" :aria-checked="form.cookies_source === 'none'" @click="form.cookies_source = 'none'">不使用</button>
        </div>
        <template v-if="form.cookies_source === 'file'">
          <p class="cookie-status small" :data-ok="state.settings?.cookies_file_exists">
            <Icon :name="state.settings?.cookies_file_exists ? 'check' : 'alert'" :size="14" />
            {{ state.settings?.cookies_file_exists ? "已有 Cookie 文件" : "还没有 Cookie 文件，下载会失败" }}
            <span class="mono muted">{{ paths?.cookies_file }}</span>
          </p>
          <div class="field">
            <label class="field-label" for="cookie-file">上传 Netscape 格式 cookies.txt</label>
            <div class="input-group">
              <input id="cookie-file" ref="cookieFile" type="file" accept=".txt,text/plain" />
              <button class="btn" type="button" :disabled="cookieBusy" @click="uploadCookies"><Icon name="upload" />上传</button>
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="cookie-text">或粘贴内容</label>
            <textarea id="cookie-text" v-model="cookieText" rows="4" class="mono" spellcheck="false" placeholder="# Netscape HTTP Cookie File" />
            <button class="btn small" type="button" :disabled="cookieBusy || !cookieText.trim()" @click="saveCookieText"><Icon name="save" />保存粘贴的 Cookie</button>
          </div>
        </template>
        <template v-else-if="form.cookies_source === 'browser'">
          <div class="field-row">
            <div class="field">
              <label class="field-label" for="browser">浏览器</label>
              <select id="browser" v-model="form.cookies_browser">
                <option v-for="b in ['firefox', 'chrome', 'chromium', 'brave', 'edge', 'opera', 'vivaldi', 'safari']" :key="b" :value="b">{{ b }}</option>
              </select>
            </div>
            <div class="field">
              <label class="field-label" for="container">容器（可选）</label>
              <input id="container" v-model="form.cookies_browser_container" />
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="profile">配置目录</label>
            <input id="profile" v-model="form.cookies_browser_profile" class="mono" placeholder="/firefox-profile" spellcheck="false" />
            <p class="hint">容器内的路径。WSL 部署默认把 Firefox 配置只读挂载到 /firefox-profile。</p>
          </div>
        </template>
        <p v-else class="hint">不发送 Cookie。会员内容和需要登录的视频无法下载。</p>
      </section>

      <section class="card settings-card" aria-labelledby="set-system">
        <h2 id="set-system"><Icon name="settings" />系统</h2>
        <dl class="paths">
          <div><dt>下载目录</dt><dd class="mono">{{ paths?.download_root }}</dd></div>
          <div><dt>配置目录</dt><dd class="mono">{{ paths?.config_dir }}</dd></div>
          <div><dt>下载记录</dt><dd class="mono">{{ paths?.archive_file }}</dd></div>
        </dl>
        <div class="field">
          <label class="field-label" for="log-history">页面保留日志</label>
          <div class="input-suffix"><input id="log-history" v-model.number="form.log_max_history" type="number" min="10" max="9999" /><span>条</span></div>
          <p class="hint">刷新页面时从服务器加载的最近日志条数，重启服务后生效。</p>
        </div>
        <div class="system-actions">
          <button
            class="btn"
            type="button"
            :disabled="updating || !state.settings?.self_update_enabled || Boolean(state.status?.active)"
            :title="state.settings?.self_update_enabled ? '' : '镜像内的 yt-dlp 由镜像版本固定，请更新容器镜像'"
            @click="updateYtdlp"
          >
            <Icon name="refresh" />{{ updating ? "更新中…" : "更新 yt-dlp" }}
          </button>
          <button class="btn danger" type="button" @click="restart"><Icon name="power" />重启服务</button>
        </div>
        <p v-if="!state.settings?.self_update_enabled" class="hint">网页更新 yt-dlp 已关闭（ENABLE_SELF_UPDATE），请更新容器镜像。</p>
      </section>
    </div>

    <div class="save-bar" :class="{ visible: dirty }" role="region" aria-label="保存设置" :aria-hidden="!dirty">
      <span>有未保存的更改</span>
      <button class="btn ghost" type="button" :tabindex="dirty ? 0 : -1" @click="reset">放弃</button>
      <button class="btn primary" type="submit" :disabled="saving" :tabindex="dirty ? 0 : -1"><Icon name="save" />{{ saving ? "保存中…" : "保存" }}</button>
    </div>
  </form>
</template>
