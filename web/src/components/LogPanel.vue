<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { clockTime } from "../format";
import { clearLogs, state } from "../store";
import Icon from "./Icon.vue";

type Filter = "important" | "issues" | "all";
const filters: { value: Filter; label: string }[] = [
  { value: "important", label: "常规" },
  { value: "issues", label: "仅问题" },
  { value: "all", label: "全部输出" },
];

const filter = ref<Filter>("important");
const query = ref("");
const follow = ref(true);
const area = ref<HTMLElement | null>(null);

const visible = computed(() => {
  const q = query.value.trim().toLowerCase();
  return state.logs.filter((entry) => {
    if (filter.value === "important" && entry.level === "DETAIL") return false;
    if (filter.value === "issues" && entry.level !== "WARNING" && entry.level !== "ERROR") return false;
    return !q || entry.msg.toLowerCase().includes(q);
  });
});

const issueCounts = computed(() => {
  let warnings = 0;
  let errors = 0;
  for (const entry of state.logs) {
    if (entry.level === "WARNING") warnings += 1;
    else if (entry.level === "ERROR") errors += 1;
  }
  return { warnings, errors };
});

function scrollToEnd(): void {
  const el = area.value;
  if (el) el.scrollTop = el.scrollHeight;
}

function onScroll(): void {
  const el = area.value;
  if (!el) return;
  follow.value = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
}

function jumpToLatest(): void {
  follow.value = true;
  scrollToEnd();
}

watch(
  () => visible.value.length && visible.value[visible.value.length - 1]?.seq,
  async () => {
    if (!follow.value) return;
    await nextTick();
    scrollToEnd();
  },
);
watch(filter, async () => {
  follow.value = true;
  await nextTick();
  scrollToEnd();
});
onMounted(scrollToEnd);
</script>

<template>
  <section class="card log-card" aria-labelledby="log-title">
    <div class="card-head">
      <h2 id="log-title">实时日志</h2>
      <span class="muted small">
        {{ issueCounts.warnings }} 个警告 · {{ issueCounts.errors }} 个错误
      </span>
    </div>
    <div class="log-toolbar">
      <div class="segmented" role="radiogroup" aria-label="日志范围">
        <button
          v-for="item in filters"
          :key="item.value"
          type="button"
          role="radio"
          :aria-checked="filter === item.value"
          @click="filter = item.value"
        >
          {{ item.label }}
        </button>
      </div>
      <label class="search small-search">
        <Icon name="search" />
        <input v-model="query" type="search" placeholder="搜索日志" aria-label="搜索日志" />
      </label>
      <button class="btn ghost small" type="button" @click="clearLogs">
        <Icon name="trash" />清空
      </button>
    </div>
    <div ref="area" class="log-area" role="log" aria-live="off" tabindex="0" @scroll.passive="onScroll">
      <p v-if="!visible.length" class="log-empty">{{ state.logs.length ? "没有符合条件的日志" : "等待任务输出…" }}</p>
      <div v-for="entry in visible" :key="entry.seq" class="log-line" :data-level="entry.level">
        <time :datetime="entry.ts">{{ clockTime(entry.ts) }}</time>
        <span>{{ entry.msg }}</span>
      </div>
    </div>
    <button v-if="!follow" class="btn small jump" type="button" @click="jumpToLatest">
      <Icon name="down" />跳到最新
    </button>
  </section>
</template>
