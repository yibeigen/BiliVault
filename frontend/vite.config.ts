import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发时把 /api 与 /kd-file 代理到本地 Worker（默认 8765）。
// 若 Worker 端口不同，设置环境变量 KD_WORKER_URL。
const workerUrl = process.env.KD_WORKER_URL || 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
  },
  server: {
    port: 5183,
    strictPort: false,
    proxy: {
      '/api': { target: workerUrl, changeOrigin: true },
      '/kd-file': { target: workerUrl, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
})
