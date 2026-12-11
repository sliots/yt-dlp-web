<script setup lang="ts">
import { onMounted, ref } from "vue";
import { login, state } from "../store";
import Icon from "./Icon.vue";

const token = ref("");
const busy = ref(false);
const input = ref<HTMLInputElement | null>(null);

async function submit(): Promise<void> {
  if (!token.value.trim()) return;
  busy.value = true;
  try {
    await login(token.value);
  } finally {
    busy.value = false;
  }
}

onMounted(() => input.value?.focus());
</script>

<template>
  <main class="login">
    <form class="login-card card" @submit.prevent="submit">
      <div class="login-mark"><Icon name="lock" :size="22" /></div>
      <h1>yt-dlp-web</h1>
      <p class="muted">输入部署时设置的 <code>APP_TOKEN</code>。Token 只保存在当前浏览器。</p>
      <input class="visually-hidden" name="username" value="yt-dlp-web" autocomplete="username" tabindex="-1" aria-hidden="true" />
      <label class="field">
        <span class="field-label">APP_TOKEN</span>
        <input
          ref="input"
          v-model="token"
          type="password"
          autocomplete="current-password"
          required
          :aria-invalid="Boolean(state.authMessage)"
          aria-describedby="login-error"
        />
      </label>
      <p id="login-error" class="field-error" role="alert">{{ state.authMessage }}</p>
      <button class="btn primary block" type="submit" :disabled="busy">
        <Icon name="check" />{{ busy ? "验证中…" : "连接" }}
      </button>
    </form>
  </main>
</template>
