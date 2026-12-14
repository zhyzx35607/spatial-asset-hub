<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { RoomInventoryAsset } from '../types/roomAssets'
import { parseModelGeometry, type ModelGeometry, type ModelPoint } from '../utils/modelGeometry'

const props = defineProps<{
  assets: RoomInventoryAsset[]
}>()

const emit = defineEmits<{
  (event: 'close'): void
}>()

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '')
const PANEL_WIDTH = 320
const PANEL_HEIGHT = 260
const WORLD_PIXELS_PER_UNIT = 112

type Camera = { rotateX: number; rotateY: number; zoom: number }
type LoadedModel = { asset: RoomInventoryAsset; geometry: ModelGeometry }

const linked = ref(true)
const loading = ref(false)
const error = ref('')
const loadedModels = ref<LoadedModel[]>([])
const sharedCamera = ref<Camera>({ rotateX: -18, rotateY: 28, zoom: 1 })
const individualCameras = ref<Camera[]>([
  { rotateX: -18, rotateY: 28, zoom: 1 },
  { rotateX: -18, rotateY: 28, zoom: 1 },
])
let loadVersion = 0

const models = computed(() => loadedModels.value)
const sharedWorldExtent = computed(() => {
  const extent = Math.max(...models.value.map(({ geometry }) => Math.max(...geometry.dimensions)), 1)
  return extent
})
const selectedAssets = computed(() => props.assets.slice(0, 2))

function cameraFor(index: number): Camera {
  return linked.value ? sharedCamera.value : individualCameras.value[index] || sharedCamera.value
}

function toggleCameraLink() {
  if (linked.value) {
    const current = { ...sharedCamera.value }
    individualCameras.value = [{ ...current }, { ...current }]
    linked.value = false
    return
  }

  const current = { ...(individualCameras.value[0] || sharedCamera.value) }
  sharedCamera.value = current
  individualCameras.value = [{ ...current }, { ...current }]
  linked.value = true
}

function setCameraValue(key: keyof Camera, value: number, index?: number) {
  if (linked.value || index === undefined) {
    sharedCamera.value = { ...sharedCamera.value, [key]: value }
    if (index === undefined) {
      individualCameras.value = individualCameras.value.map((camera) => ({ ...camera, [key]: value }))
    }
    return
  }
  individualCameras.value[index] = { ...individualCameras.value[index], [key]: value }
}

function adjustRotation(axis: 'rotateX' | 'rotateY', amount: number, index?: number) {
  const camera = cameraFor(index ?? 0)
  setCameraValue(axis, camera[axis] + amount, index)
}

function adjustZoom(amount: number, index?: number) {
  const camera = cameraFor(index ?? 0)
  setCameraValue('zoom', Math.min(3, Math.max(0.35, camera.zoom + amount)), index)
}

function resetCamera(index?: number) {
  const reset: Camera = { rotateX: -18, rotateY: 28, zoom: 1 }
  if (linked.value || index === undefined) {
    sharedCamera.value = reset
    individualCameras.value = [reset, reset].map((camera) => ({ ...camera }))
  } else {
    individualCameras.value[index] = reset
  }
}

function resolveDownloadUrl(path: string) {
  if (/^https?:\/\//i.test(path)) return path
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
}

async function loadModels() {
  const version = ++loadVersion
  loading.value = true
  error.value = ''
  loadedModels.value = []
  if (selectedAssets.value.length !== 2) {
    loading.value = false
    error.value = '请选择恰好两台带有原始模型的设备进行比较。'
    return
  }
  try {
    const results = await Promise.all(selectedAssets.value.map(async (asset) => {
      const preview = asset.model_preview
      if (!preview?.download_url) throw new Error(`资产“${asset.name}”没有可下载的原始模型。`)
      const response = await fetch(resolveDownloadUrl(preview.download_url))
      if (!response.ok) throw new Error(`无法加载资产“${asset.name}”的原始模型（HTTP ${response.status}）。`)
      const geometry = parseModelGeometry(preview.filename, await response.arrayBuffer())
      return { asset, geometry }
    }))
    if (version === loadVersion) loadedModels.value = results
  } catch (err) {
    if (version === loadVersion) error.value = (err as Error).message || '无法加载或解析模型。'
  } finally {
    if (version === loadVersion) loading.value = false
  }
}

function transformPoint(point: ModelPoint, geometry: ModelGeometry, camera: Camera): ModelPoint {
  const center: ModelPoint = [
    (geometry.bounds.min[0] + geometry.bounds.max[0]) / 2,
    (geometry.bounds.min[1] + geometry.bounds.max[1]) / 2,
    (geometry.bounds.min[2] + geometry.bounds.max[2]) / 2,
  ]
  let [x, y, z] = [point[0] - center[0], point[1] - center[1], point[2] - center[2]]
  const yaw = camera.rotateY * Math.PI / 180
  const pitch = camera.rotateX * Math.PI / 180
  const yawX = x * Math.cos(yaw) - z * Math.sin(yaw)
  const yawZ = x * Math.sin(yaw) + z * Math.cos(yaw)
  x = yawX
  z = yawZ
  const pitchY = y * Math.cos(pitch) - z * Math.sin(pitch)
  const pitchZ = y * Math.sin(pitch) + z * Math.cos(pitch)
  y = pitchY
  z = pitchZ
  return [x, y, z]
}

function pointString(point: ModelPoint, geometry: ModelGeometry, camera: Camera) {
  const [x, y, z] = transformPoint(point, geometry, camera)
  const scale = WORLD_PIXELS_PER_UNIT / sharedWorldExtent.value * camera.zoom
  const projectedX = PANEL_WIDTH / 2 + (x - z * 0.48) * scale
  const projectedY = PANEL_HEIGHT / 2 - (y + x * 0.18 + z * 0.18) * scale
  return `${projectedX.toFixed(2)},${projectedY.toFixed(2)}`
}

function trianglePoints(triangle: [ModelPoint, ModelPoint, ModelPoint], geometry: ModelGeometry, camera: Camera) {
  return triangle.map((point) => pointString(point, geometry, camera)).join(' ')
}

function modelColor(index: number) {
  return index === 0 ? '#4b8d73' : '#cc8550'
}

function dimensionsLabel(dimensions: ModelPoint) {
  return `${dimensions[0].toFixed(3)} × ${dimensions[1].toFixed(3)} × ${dimensions[2].toFixed(3)}`
}

watch(() => props.assets.map((asset) => asset.asset_id).join(','), loadModels, { immediate: true })
onBeforeUnmount(() => { loadVersion += 1 })
</script>

<template>
  <div class="comparison-backdrop" data-testid="linked-model-comparison" @keydown.esc="emit('close')">
    <section class="comparison-dialog" role="dialog" aria-modal="true" aria-labelledby="comparison-title">
      <header class="comparison-heading">
        <div>
          <p class="eyebrow">三维模型工具</p>
          <h3 id="comparison-title">联动模型对比</h3>
          <p class="comparison-description">共享世界尺度显示两个原始模型；未提供单位时不推断单位。重新联动时以左侧模型当前视角为准。</p>
        </div>
        <button data-testid="close-model-comparison" type="button" class="comparison-close" aria-label="关闭模型对比" @click="emit('close')">×</button>
      </header>

      <div class="comparison-toolbar" aria-label="模型对比控制">
        <button data-testid="toggle-model-link" type="button" class="comparison-control" :aria-pressed="linked" @click="toggleCameraLink">
          {{ linked ? '已联动视角' : '独立视角' }}
        </button>
        <button data-testid="model-rotate-left" type="button" class="comparison-control" @click="adjustRotation('rotateY', -12)">↺ 左转</button>
        <button data-testid="model-rotate-right" type="button" class="comparison-control" @click="adjustRotation('rotateY', 12)">↻ 右转</button>
        <button data-testid="model-zoom-out" type="button" class="comparison-control" @click="adjustZoom(-0.15)">− 缩小</button>
        <button data-testid="model-zoom-in" type="button" class="comparison-control" @click="adjustZoom(0.15)">＋ 放大</button>
        <button data-testid="model-reset-camera" type="button" class="comparison-control" @click="resetCamera()">重置视角</button>
      </div>

      <p v-if="loading" class="comparison-state" role="status">正在下载并解析原始模型…</p>
      <p v-else-if="error" class="comparison-state comparison-error" role="alert">{{ error }}</p>
      <div v-else class="comparison-model-grid">
        <article v-for="(model, index) in models" :key="model.asset.asset_id" class="comparison-model-card">
          <header class="model-card-heading">
            <div>
              <strong>{{ model.asset.name }}</strong>
              <span>{{ model.asset.asset_id }} · {{ model.asset.model_preview?.filename }}</span>
            </div>
            <span class="model-triangle-count">{{ model.geometry.triangles.length }} 三角形</span>
          </header>
          <svg class="model-canvas" :viewBox="`0 0 ${PANEL_WIDTH} ${PANEL_HEIGHT}`" role="img" :aria-label="`${model.asset.name} 三维模型`">
            <line x1="28" :y1="PANEL_HEIGHT - 22" :x2="PANEL_WIDTH - 28" :y2="PANEL_HEIGHT - 22" stroke="#d7e3dc" stroke-width="1" />
            <polygon
              v-for="(triangle, triangleIndex) in model.geometry.triangles"
              :key="triangleIndex"
              :points="trianglePoints(triangle, model.geometry, cameraFor(index))"
              :fill="modelColor(index)"
              :fill-opacity="0.68"
              stroke="#315946"
              stroke-opacity="0.32"
              stroke-width="0.55"
            />
          </svg>
          <div class="model-card-meta">
            <span>尺寸（单位未知）：{{ dimensionsLabel(model.geometry.dimensions) }}</span>
            <span>解析三角形：{{ model.geometry.triangles.length }}</span>
          </div>
          <div v-if="!linked" class="independent-controls">
            <button type="button" class="comparison-control" :data-testid="`model-${index}-rotate-left`" @click="adjustRotation('rotateY', -12, index)">左转</button>
            <button type="button" class="comparison-control" :data-testid="`model-${index}-rotate-right`" @click="adjustRotation('rotateY', 12, index)">右转</button>
            <button type="button" class="comparison-control" :data-testid="`model-${index}-zoom-in`" @click="adjustZoom(0.15, index)">放大</button>
            <button type="button" class="comparison-control" :data-testid="`model-${index}-reset`" @click="resetCamera(index)">重置</button>
          </div>
        </article>
      </div>

      <footer class="comparison-footer">
        <span>同一比例尺：{{ sharedWorldExtent.toFixed(3) }} 世界单位范围</span>
        <span>模型尺寸单位：未知</span>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.comparison-backdrop { position: fixed; z-index: 1100; inset: 0; display: grid; place-items: center; padding: 18px; background: rgb(23 38 31 / 46%); }
.comparison-dialog { display: grid; gap: 15px; width: min(900px, 100%); max-height: min(92vh, 820px); overflow: auto; padding: 22px; border: 1px solid #dce7e0; border-radius: 15px; background: #fff; box-shadow: 0 24px 70px rgb(22 40 30 / 26%); }
.comparison-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.comparison-heading h3 { margin: 0; color: #253e32; font-size: 20px; }
.comparison-description { margin: 6px 0 0; color: #687a71; font-size: 12px; }
.comparison-close { width: 34px; height: 34px; border: 1px solid #e0e8e3; border-radius: 8px; background: white; color: #687b71; font-size: 22px; cursor: pointer; }
.comparison-toolbar, .independent-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.comparison-control { min-height: 32px; padding: 0 10px; border: 1px solid #d5e2da; border-radius: 7px; background: #f6faf7; color: #347257; font: inherit; font-size: 11px; cursor: pointer; }
.comparison-control[aria-pressed="true"] { border-color: #3b7960; background: #eaf4ee; font-weight: 650; }
.comparison-state { margin: 0; padding: 28px 16px; border: 1px dashed #dce6e0; border-radius: 9px; color: #687a71; text-align: center; font-size: 13px; }
.comparison-error { border-color: #efc8c4; background: #fff8f7; color: #a84238; }
.comparison-model-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.comparison-model-card { min-width: 0; padding: 12px; border: 1px solid #e0e9e4; border-radius: 10px; background: #fbfdfc; }
.model-card-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.model-card-heading div { display: grid; gap: 3px; min-width: 0; }
.model-card-heading strong { overflow: hidden; color: #2b4639; font-size: 13px; text-overflow: ellipsis; white-space: nowrap; }
.model-card-heading span { overflow: hidden; color: #788981; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.model-triangle-count { flex: none; color: #557164 !important; font-size: 10px !important; white-space: nowrap; }
.model-canvas { display: block; width: 100%; height: auto; min-height: 220px; margin: 8px 0; border: 1px solid #e3ebe6; border-radius: 8px; background: linear-gradient(#f8fbf9, #f1f7f3); }
.model-card-meta { display: grid; gap: 3px; margin-bottom: 8px; color: #687a71; font-size: 10px; }
.comparison-footer { display: flex; justify-content: space-between; gap: 10px; color: #819089; font-size: 10px; }
@media (max-width: 680px) { .comparison-dialog { padding: 16px; } .comparison-model-grid { grid-template-columns: 1fr; } .comparison-footer { flex-direction: column; } }
</style>
