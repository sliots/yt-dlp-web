<script setup lang="ts">
import { computed, ref } from "vue";
import { TAB_LABELS } from "../format";
import { ruleLabel } from "../subscriptionUtils";
import type { PreviewResult, Rule } from "../types";
import Icon from "./Icon.vue";

const props = defineProps<{
  result: PreviewResult | null;
  rules: Rule[];
  loading: boolean;
  stale: boolean;
  error: string;
}>();
const emit = defineEmits<{ run: [limit: number] }>();

const limit = ref(20);
const onlyMatches = ref(false);
const ruleById = computed(() => new Map(props.rules.map((rule, index) => [rule.id, { rule, index }])));

function winner(id: string | null) {
  if (!id) return null;
  const entry = ruleById.value.get(id);
  return entry ? { label: ruleLabel(entry.rule, entry.index), media: entry.rule.media } : null;
}

function others(ids: string[]): string {
  return ids
    .slice(1)
    .map((id) => {
      const entry = ruleById.value.get(id);
      return entry ? ruleLabel(entry.rule, entry.index) : "";
    })
    .filter(Boolean)
    .join("、");
}

const totals = computed(() => {
  let items = 0;
  let matched = 0;
  let fresh = 0;
  for (const target of props.result?.targets ?? []) {
    for (const item of target.items) {
      items += 1;
      if (item.winner_rule_id && !item.live && !item.skipped_members) {
        matched += 1;
        if (!item.archived) fresh += 1;
      }
    }
  }
  return { items, matched, fresh };
});
</script>

<template>
  <section class="preview" aria-labelledby="preview-title">
    <div class="section-head">
      <div>
        <h3 id="preview-title">规则预览</h3>
        <p class="hint">读取最新的标题，按当前（未保存的）规则检查每个视频会如何处理。不会下载文件。</p>
      </div>
      <div class="preview-controls">
        <select v-model.number="limit" aria-label="预览数量">
          <option :value="10">最近 10 条</option>
          <option :value="20">最近 20 条</option>
          <option :value="50">最近 50 条</option>
        </select>
        <button class="btn small" type="button" :disabled="loading" @click="emit('run', limit)">
          <Icon :name="loading ? 'clock' : 'eye'" />{{ loading ? "读取中…" : result ? "重新预览" : "预览" }}
        </button>
      </div>
    </div>

    <p v-if="error" class="banner" data-tone="danger" role="alert"><Icon name="alert" />{{ error }}</p>
    <p v-if="result && stale && !loading" class="banner" data-tone="info"><Icon name="info" />规则已修改，结果可能过期，请重新预览。</p>

    <template v-if="result">
      <div class="preview-summary small">
        <span>共 {{ totals.items }} 条</span>
        <span>匹配 {{ totals.matched }} 条</span>
        <span>其中未下载 {{ totals.fresh }} 条</span>
        <label class="check small"><input v-model="onlyMatches" type="checkbox" />只看匹配</label>
      </div>
      <div v-for="target in result.targets" :key="target.url" class="preview-target">
        <h4 v-if="target.tab || result.targets.length > 1">{{ target.tab ? TAB_LABELS[target.tab] : "播放列表" }}</h4>
        <p v-if="!target.ok" class="field-error">{{ target.error }}</p>
        <p v-else-if="!target.items.length" class="muted small">没有内容</p>
        <ul v-else class="preview-list">
          <template v-for="item in target.items" :key="item.id">
            <li v-if="!onlyMatches || item.winner_rule_id" class="preview-item">
              <a :href="item.url" target="_blank" rel="noopener noreferrer" class="preview-title">{{ item.title || item.id }}</a>
              <span class="preview-result">
                <span v-if="item.live" class="badge" data-tone="neutral">直播中/预定，跳过</span>
                <span v-else-if="item.skipped_members" class="badge" data-tone="neutral">会员限定，跳过</span>
                <template v-else-if="winner(item.winner_rule_id)">
                  <span class="chip" :data-media="winner(item.winner_rule_id)!.media">
                    <Icon :name="winner(item.winner_rule_id)!.media === 'video' ? 'video' : 'music'" :size="12" />
                    {{ winner(item.winner_rule_id)!.label }}
                  </span>
                  <span v-if="item.matched_rule_ids.length > 1" class="muted small" :title="`同时匹配：${others(item.matched_rule_ids)}`">
                    +{{ item.matched_rule_ids.length - 1 }}
                  </span>
                  <span v-if="item.members_only" class="badge" data-tone="accent">会员</span>
                  <span v-if="item.archived" class="badge" data-tone="neutral">已下载</span>
                </template>
                <span v-else class="badge" data-tone="neutral">不匹配</span>
              </span>
            </li>
          </template>
        </ul>
      </div>
    </template>
  </section>
</template>
