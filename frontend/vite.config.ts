import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  base: process.env.GITHUB_ACTIONS ? '/spatial-asset-hub/' : '/',
  define: { __STATIC_SANDBOX__: JSON.stringify(Boolean(process.env.GITHUB_ACTIONS)) },
  plugins: [vue()],
  // Keep built bundle URLs clear of the backend's /assets/{asset_id} route.
  build: {
    assetsDir: 'static',
    rollupOptions: {
      input: {
        main: fileURLToPath(new URL('./index.html', import.meta.url)),
        gltfPreview: fileURLToPath(new URL('./gltf-preview.html', import.meta.url)),
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/auth': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/assets': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    include: ['tests/**/*.spec.ts'],
    pool: 'threads',
    poolOptions: {
      threads: {
        minThreads: 1,
        maxThreads: 1,
      },
    },
  },
})
