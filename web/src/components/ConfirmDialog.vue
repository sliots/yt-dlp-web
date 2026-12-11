<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import { confirmState, settleConfirm } from "../store";

const dialog = ref<HTMLDialogElement | null>(null);
const cancelButton = ref<HTMLButtonElement | null>(null);

watch(
  () => confirmState.open,
  async (open) => {
    const el = dialog.value;
    if (!el) return;
    if (open && !el.open) {
      el.showModal();
      await nextTick();
      cancelButton.value?.focus();
    } else if (!open && el.open) {
      el.close();
    }
  },
);
</script>

<template>
  <dialog ref="dialog" class="modal" aria-labelledby="confirm-title" @cancel.prevent="settleConfirm(false)">
    <div class="modal-card">
      <h2 id="confirm-title">{{ confirmState.title }}</h2>
      <p class="pre-line">{{ confirmState.message }}</p>
      <div class="modal-actions">
        <button ref="cancelButton" class="btn ghost" type="button" @click="settleConfirm(false)">取消</button>
        <button class="btn" :class="confirmState.danger ? 'danger' : 'primary'" type="button" @click="settleConfirm(true)">
          {{ confirmState.confirmLabel }}
        </button>
      </div>
    </div>
  </dialog>
</template>
