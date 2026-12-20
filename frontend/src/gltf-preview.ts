import {
  ACESFilmicToneMapping,
  Box3,
  Color,
  DirectionalLight,
  HemisphereLight,
  LoadingManager,
  PerspectiveCamera,
  Scene,
  Vector3,
  WebGLRenderer,
  type BufferGeometry,
  type Material,
  type Mesh,
  type Object3D,
  type Texture,
} from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'

type DependencyStatus = 'present' | 'embedded' | 'missing' | 'remote' | 'blocked'
type Dependency = { path: string; status: DependencyStatus }
type DependencyReport = { filename: string; dependencies: Dependency[]; missing_files: string[] }
type PreviewState = 'checking' | 'loading' | 'ready' | 'blocked' | 'error'

const status = document.querySelector<HTMLParagraphElement>('#gltf-preview-status')!
const title = document.querySelector<HTMLHeadingElement>('#gltf-preview-title')!
const dependencyList = document.querySelector<HTMLUListElement>('#gltf-preview-dependencies')!
const viewport = document.querySelector<HTMLDivElement>('#gltf-preview-viewport')!
const canvas = document.querySelector<HTMLCanvasElement>('#gltf-preview-canvas')!
const counts = document.querySelector<HTMLDListElement>('#gltf-preview-counts')!
const reset = document.querySelector<HTMLButtonElement>('#gltf-preview-reset')!
const abort = new AbortController()
let disposeViewer: (() => void) | undefined
let closed = false

function setState(state: PreviewState, message: string) {
  status.dataset.state = state
  status.textContent = message
}

function readReport(value: unknown): DependencyReport {
  if (!value || typeof value !== 'object') throw new Error('关联文件检查结果无效，请刷新后重试。')
  const body = value as Partial<DependencyReport>
  const statuses = new Set(['present', 'embedded', 'missing', 'remote', 'blocked'])
  if (typeof body.filename !== 'string' || !body.filename.toLowerCase().endsWith('.gltf')
    || /[/\\\u0000-\u001f\u007f]/.test(body.filename)
    || !Array.isArray(body.dependencies) || !Array.isArray(body.missing_files)
    || !body.missing_files.every((path) => typeof path === 'string')
    || !body.dependencies.every((item) => item && typeof item.path === 'string' && statuses.has(item.status))) {
    throw new Error('关联文件检查结果无效，请刷新后重试。')
  }
  return body as DependencyReport
}

function reportBlockers(report: DependencyReport): boolean {
  const blockers = report.dependencies.filter((item) => !['present', 'embedded'].includes(item.status))
  // Treat a contradictory report conservatively, too.
  for (const path of report.missing_files) {
    if (!blockers.some((item) => item.path === path)) blockers.push({ path, status: 'missing' })
  }
  if (!blockers.length) return false
  const labels: Record<DependencyStatus, string> = {
    present: '已就绪', embedded: '已内嵌', missing: '缺失', remote: '远程引用', blocked: '受阻',
  }
  dependencyList.replaceChildren(...blockers.map((item) => {
    const row = document.createElement('li')
    row.textContent = `${labels[item.status]}：${item.path}`
    return row
  }))
  dependencyList.hidden = false
  const count = (value: DependencyStatus) => blockers.filter((item) => item.status === value).length
  setState('blocked', `无法预览：缺失 ${count('missing')} 项，远程引用 ${count('remote')} 项，受阻 ${count('blocked')} 项。修复后刷新预览。`)
  return true
}

function sceneResources(root: Object3D) {
  const geometries = new Set<BufferGeometry>()
  const materials = new Set<Material>()
  const textures = new Set<Texture>()
  let meshes = 0
  root.traverse((object) => {
    const mesh = object as Mesh
    if (!mesh.isMesh) return
    meshes += 1
    geometries.add(mesh.geometry)
    for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
      materials.add(material)
      for (const value of Object.values(material)) {
        if (value && typeof value === 'object' && (value as Texture).isTexture) textures.add(value as Texture)
      }
    }
  })
  return { meshes, materials, textures, geometries }
}

async function showModel(modelId: string, report: DependencyReport) {
  const rootUrl = new URL(`/api/asset-models/${modelId}/gltf/`, window.location.origin)
  const sceneUrl = new URL(encodeURIComponent(report.filename), rootUrl)
  const allowedPaths = new Set([report.filename, ...report.dependencies.filter((item) => item.status === 'present').map((item) => item.path)])
  const manager = new LoadingManager()
  const failedRequests: string[] = []
  manager.onError = (url) => { failedRequests.push(url) }
  manager.setURLModifier((resource) => {
    if (/^data:/i.test(resource) || resource.startsWith(`blob:${window.location.origin}/`)) return resource
    const url = new URL(resource, rootUrl)
    if (url.origin === rootUrl.origin && url.pathname.startsWith(rootUrl.pathname)) {
      const relativePath = decodeURIComponent(url.pathname.slice(rootUrl.pathname.length))
      if (allowedPaths.has(relativePath)) {
        // Canonicalize encoded separators and path segments to the declared local file.
        return new URL(relativePath.split('/').map(encodeURIComponent).join('/'), rootUrl).href
      }
    }
    throw new Error('模型包含未声明或不安全的资源引用，已阻止加载。')
  })

  let renderer: WebGLRenderer
  try {
    renderer = new WebGLRenderer({ canvas, antialias: true })
  } catch {
    throw new Error('当前浏览器无法启用 WebGL，无法显示三维预览。请使用支持 WebGL 的浏览器。')
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.toneMapping = ACESFilmicToneMapping
  const scene = new Scene()
  scene.background = new Color('#eef3f7')
  scene.add(new HemisphereLight(0xffffff, 0x64778a, 2.5))
  const keyLight = new DirectionalLight(0xffffff, 3)
  keyLight.position.set(4, 6, 5)
  scene.add(keyLight)
  const camera = new PerspectiveCamera(45, 1, 0.01, 1000)
  const controls = new OrbitControls(camera, canvas)
  controls.enableDamping = true
  const resize = () => {
    const width = Math.max(viewport.clientWidth, 1)
    const height = Math.max(viewport.clientHeight, 1)
    renderer.setSize(width, height, false)
    camera.aspect = width / height
    camera.updateProjectionMatrix()
  }
  const observer = new ResizeObserver(resize)
  observer.observe(viewport)
  canvas.hidden = false
  resize()
  let resources: ReturnType<typeof sceneResources> | undefined
  disposeViewer = () => {
    observer.disconnect()
    renderer.setAnimationLoop(null)
    controls.dispose()
    resources?.geometries.forEach((geometry) => geometry.dispose())
    resources?.textures.forEach((texture) => texture.dispose())
    resources?.materials.forEach((material) => material.dispose())
    renderer.dispose()
  }
  canvas.addEventListener('webglcontextlost', (event) => {
    event.preventDefault()
    renderer.setAnimationLoop(null)
    setState('error', 'WebGL 上下文已丢失，请刷新预览。')
  }, { once: true })
  setState('loading', '关联文件完整，正在加载三维模型…')
  const gltf = await new GLTFLoader(manager).loadAsync(sceneUrl.href)
  resources = sceneResources(gltf.scene)
  if (closed) {
    disposeViewer()
    return
  }
  if (failedRequests.length) throw new Error('部分模型关联文件加载失败，请重新检查文件后刷新预览。')
  scene.add(gltf.scene)
  const box = new Box3().setFromObject(gltf.scene)
  const center = box.isEmpty() ? new Vector3() : box.getCenter(new Vector3())
  const radius = box.isEmpty() ? 1 : Math.max(box.getSize(new Vector3()).length() / 2, 0.001)
  if (![center.x, center.y, center.z, radius].every(Number.isFinite)) throw new Error('模型几何范围无效，无法显示预览。')
  const fitCamera = () => {
    const verticalFov = camera.fov * Math.PI / 180
    const horizontalFov = 2 * Math.atan(Math.tan(verticalFov / 2) * camera.aspect)
    const distance = radius / Math.sin(Math.min(verticalFov, horizontalFov) / 2) * 1.2
    controls.target.copy(center)
    controls.minDistance = radius * 0.05
    controls.maxDistance = distance * 20
    camera.near = Math.max(distance / 1000, 0.00001)
    camera.far = distance * 100
    camera.position.copy(center).add(new Vector3(1, 0.7, 1).normalize().multiplyScalar(distance))
    camera.updateProjectionMatrix()
    controls.update()
  }
  fitCamera()
  reset.addEventListener('click', fitCamera)
  reset.disabled = false
  document.querySelector('#gltf-mesh-count')!.textContent = String(resources.meshes)
  document.querySelector('#gltf-material-count')!.textContent = String(resources.materials.size)
  document.querySelector('#gltf-texture-count')!.textContent = String(resources.textures.size)
  canvas.dataset.meshCount = String(resources.meshes)
  canvas.dataset.materialCount = String(resources.materials.size)
  canvas.dataset.textureCount = String(resources.textures.size)
  counts.hidden = false
  renderer.setAnimationLoop(() => {
    controls.update()
    renderer.render(scene, camera)
  })
  setState('ready', resources.meshes ? '三维模型已加载。' : '模型已加载，当前场景没有 Mesh。')
}

async function start() {
  const modelId = new URLSearchParams(window.location.search).get('model')
  if (!modelId || !/^[1-9]\d{0,18}$/.test(modelId)) {
    setState('error', '缺少有效的模型编号，请从资产详情打开预览。')
    return
  }
  try {
    const response = await fetch(`/api/asset-models/${modelId}/dependencies`, {
      credentials: 'same-origin', cache: 'no-store', signal: abort.signal,
    })
    if (!response.ok) {
      const messages: Record<number, string> = {
        401: '登录已失效，请重新登录后刷新预览。',
        403: '当前账号无权预览此模型。',
        404: '模型文件不存在，请刷新资产详情。',
        422: '模型不是有效的 .gltf 文件，无法预览。',
      }
      throw new Error(messages[response.status] || '无法检查模型关联文件，请稍后刷新重试。')
    }
    const report = readReport(await response.json())
    title.textContent = report.filename
    if (!reportBlockers(report) && !closed) await showModel(modelId, report)
  } catch (error) {
    if (closed) return
    disposeViewer?.()
    canvas.hidden = true
    setState('error', error instanceof Error ? error.message : '模型加载失败，请检查文件或网络后刷新重试。')
  }
}

window.addEventListener('pagehide', () => {
  closed = true
  abort.abort()
  disposeViewer?.()
}, { once: true })
void start()
