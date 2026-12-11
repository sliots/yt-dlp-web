<script setup lang="ts">
import AppHeader from "./components/AppHeader.vue";
import ConfirmDialog from "./components/ConfirmDialog.vue";
import LoginScreen from "./components/LoginScreen.vue";
import ToastHost from "./components/ToastHost.vue";
import { route } from "./router";
import { state } from "./store";
import DashboardView from "./views/DashboardView.vue";
import SettingsView from "./views/SettingsView.vue";
import BrowserView from "./views/BrowserView.vue";
import SubscriptionsView from "./views/SubscriptionsView.vue";
</script>

<template>
  <div v-if="!state.ready" class="splash" aria-busy="true">正在连接…</div>
  <LoginScreen v-else-if="!state.authed" />
  <template v-else>
    <AppHeader />
    <main class="page">
      <DashboardView v-if="route.view === 'dashboard'" />
      <SubscriptionsView v-else-if="route.view === 'subscriptions'" />
      <BrowserView v-else-if="route.view === 'browser' && state.status?.browser_available" />
      <SettingsView v-else-if="route.view === 'settings'" />
      <DashboardView v-else />
    </main>
  </template>
  <ConfirmDialog />
  <ToastHost />
</template>
