<script setup lang="ts">
import { computed } from "vue";
import { TAB_LABELS } from "../format";
import { PRESETS, ruleLabel } from "../subscriptionUtils";
import type { ChannelTab, Rule, SourceKind } from "../types";
import Icon from "./Icon.vue";

const props = defineProps<{
  rule: Rule;
  index: number;
  total: number;
  kind: SourceKind;
  subscriptionTabs: ChannelTab[];
  folder: string;
  downloadRoot: string;
  errors: Record<string, string>;
  matchCount?: number | null;
}>();
const emit = defineEmits<{ remove: []; duplicate: []; move: [delta: number] }>();

const prefix = computed(() => `rules.${props.index}.`);
const err = (field: string) => props.errors[prefix.value + field] ?? "";
const fieldId = (field: string) => `rule-${props.rule.id}-${field}`;
const allTabs = computed(() => props.rule.tabs.length === 0);
const outputPath = computed(() =>
  [props.downloadRoot, props.folder || "…", props.rule.subfolder].filter(Boolean).join("/"),
);

function toggleTab(tab: ChannelTab): void {
  const current = props.rule.tabs.length ? [...props.rule.tabs] : [...props.subscriptionTabs];
  const next = current.includes(tab) ? current.filter((t) => t !== tab) : [...current, tab];
  props.rule.tabs = next.length === props.subscriptionTabs.length ? [] : next;
}

function isTabOn(tab: ChannelTab): boolean {
  return allTabs.value || props.rule.tabs.includes(tab);
}

function applyPreset(event: Event): void {
  const select = event.target as HTMLSelectElement;
  if (select.value === "__all") props.rule.include = "";
  else if (select.value) props.rule.include = select.value;
  select.value = "";
}
</script>

<template>
  <article class="rule-card" :class="{ off: !rule.enabled }" :data-media="rule.media" :aria-label="`规则 ${index + 1}`">
    <header class="rule-head">
      <span class="rule-index">{{ index + 1 }}</span>
      <input
        v-model.trim="rule.name"
        class="rule-name"
        :placeholder="ruleLabel(rule, index)"
        maxlength="100"
        :aria-label="`规则 ${index + 1} 名称`"
      />
      <div class="segmented small" role="radiogroup" :aria-label="`规则 ${index + 1} 下载格式`">
        <button type="button" role="radio" :aria-checked="rule.media === 'video'" @click="rule.media = 'video'">
          <Icon name="video" :size="14" />视频
        </button>
        <button type="button" role="radio" :aria-checked="rule.media === 'audio'" @click="rule.media = 'audio'">
          <Icon name="music" :size="14" />音频
        </button>
      </div>
      <label class="switch" title="启用规则">
        <input v-model="rule.enabled" type="checkbox" role="switch" :aria-label="`启用规则 ${index + 1}`" />
        <span />
      </label>
      <div class="rule-tools">
        <button class="icon-btn small" type="button" :disabled="index === 0" aria-label="上移规则" title="上移" @click="emit('move', -1)">
          <Icon name="up" :size="14" />
        </button>
        <button class="icon-btn small" type="button" :disabled="index === total - 1" aria-label="下移规则" title="下移" @click="emit('move', 1)">
          <Icon name="down" :size="14" />
        </button>
        <button class="icon-btn small" type="button" aria-label="复制规则" title="复制" @click="emit('duplicate')">
          <Icon name="copy" :size="14" />
        </button>
        <button class="icon-btn small" type="button" :disabled="total <= 1" aria-label="删除规则" title="删除" @click="emit('remove')">
          <Icon name="trash" :size="14" />
        </button>
      </div>
    </header>

    <div class="rule-body">
      <div class="field wide">
        <label class="field-label" :for="fieldId('include')">标题包含（正则，留空表示全部）</label>
        <div class="input-group">
          <input
            :id="fieldId('include')"
            v-model="rule.include"
            class="mono"
            placeholder="全部标题"
            spellcheck="false"
            autocomplete="off"
            :aria-invalid="Boolean(err('include'))"
          />
          <select aria-label="插入常用规则" @change="applyPreset">
            <option value="">常用…</option>
            <option value="__all">全部标题</option>
            <option v-for="preset in PRESETS" :key="preset.pattern" :value="preset.pattern">{{ preset.label }}</option>
          </select>
        </div>
        <p v-if="err('include')" class="field-error">{{ err("include") }}</p>
      </div>
      <div class="field">
        <label class="field-label" :for="fieldId('exclude')">标题排除（正则，可选）</label>
        <input
          :id="fieldId('exclude')"
          v-model="rule.exclude"
          class="mono"
          placeholder="不排除"
          spellcheck="false"
          autocomplete="off"
          :aria-invalid="Boolean(err('exclude'))"
        />
        <p v-if="err('exclude')" class="field-error">{{ err("exclude") }}</p>
      </div>
      <div v-if="kind === 'channel' && subscriptionTabs.length > 1" class="field wide">
        <span class="field-label">适用内容</span>
        <div class="chip-toggles" role="group" :aria-label="`规则 ${index + 1} 适用内容`">
          <button
            v-for="tab in subscriptionTabs"
            :key="tab"
            type="button"
            class="chip-toggle"
            :aria-pressed="isTabOn(tab)"
            :disabled="isTabOn(tab) && !allTabs && rule.tabs.length === 1"
            @click="toggleTab(tab)"
          >
            <Icon v-if="isTabOn(tab)" name="check" :size="12" />{{ TAB_LABELS[tab] }}
          </button>
        </div>
      </div>
      <div class="field">
        <label class="field-label" :for="fieldId('subfolder')">子文件夹（可选）</label>
        <input
          :id="fieldId('subfolder')"
          v-model.trim="rule.subfolder"
          placeholder="直接保存到订阅文件夹"
          maxlength="200"
          :aria-invalid="Boolean(err('subfolder'))"
        />
        <p v-if="err('subfolder')" class="field-error">{{ err("subfolder") }}</p>
        <p v-else class="hint mono">{{ outputPath }}</p>
      </div>
    </div>
    <p v-if="matchCount != null" class="rule-preview-count small">预览中将由此规则下载 {{ matchCount }} 条</p>
  </article>
</template>
