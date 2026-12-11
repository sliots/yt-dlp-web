<script setup lang="ts">
import { dismissToast, state } from "../store";
import Icon from "./Icon.vue";
</script>

<template>
  <div class="toasts" aria-live="polite" aria-atomic="false">
    <div v-for="item in state.toasts" :key="item.id" class="toast" :data-tone="item.tone" role="status">
      <Icon :name="item.tone === 'danger' ? 'alert' : item.tone === 'info' ? 'info' : 'check'" />
      <span>{{ item.text }}</span>
      <button class="icon-btn small" type="button" aria-label="关闭通知" @click="dismissToast(item.id)">
        <Icon name="x" :size="14" />
      </button>
    </div>
  </div>
</template>
