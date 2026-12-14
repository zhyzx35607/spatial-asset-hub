<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { AssetModelPreview } from '../types/roomAssets'

const props = defineProps<{
  preview?: AssetModelPreview | null
  detailUrl: string
}>()

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')
const thumbnailFailed = ref(false)
const dimensionSummary = computed(() => {
  const dimensions = props.preview?.dimensions
  if (!Array.isArray(dimensions) || dimensions.length !== 3 || !dimensions.every((dimension) => Number.isFinite(dimension) && dimension >= 0)) return null
  const unitLabel = props.preview?.unit_label
  return `尺寸 ${dimensions.join(' × ')}${unitLabel?.trim() ? ` ${unitLabel}` : ''}`
})
watch(() => props.preview, () => { thumbnailFailed.value = false })
</script>

<template>
  <a v-if="preview" class="asset-model-preview" :href="detailUrl" target="_blank" rel="noopener" :title="`查看资产详情：${preview.filename}`">
    <img
      v-if="preview.thumbnail_url && !thumbnailFailed"
      :src="`${API_BASE}${preview.thumbnail_url}`"
      :alt="`${preview.filename} 三维模型缩略图`"
      width="48"
      height="40"
      loading="lazy"
      @error="thumbnailFailed = true"
    >
    <span class="model-info">
      <span class="model-filename">{{ preview.filename }}</span>
      <span class="model-format">{{ preview.format }}<template v-if="!preview.thumbnail_url || thumbnailFailed"> · 暂不支持预览</template></span>
      <span v-if="dimensionSummary" class="model-dimensions">{{ dimensionSummary }}</span>
    </span>
  </a>
</template>

<style scoped>
.asset-model-preview { display: flex; align-items: center; gap: 7px; width: fit-content; margin-top: 6px; color: var(--primary, #34775a); font-size: 12px; text-decoration: none; }
.asset-model-preview img { flex: none; object-fit: contain; border: 1px solid var(--border, #dce6e0); border-radius: 6px; background: #f8fafc; }
.model-info { display: grid; gap: 2px; min-width: 0; max-width: 15em; }
.model-filename { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.asset-model-preview:hover .model-filename { text-decoration: underline; }
.model-format { color: var(--muted, #60736b); font-size: 11px; white-space: nowrap; }
.model-dimensions { color: var(--muted, #60736b); font-size: 11px; line-height: 1.4; overflow-wrap: anywhere; }
</style>
