import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const devPort = Number(process.env.VITE_DEV_PORT || 5174)
const apiBase = process.env.VITE_API_TARGET || process.env.VITE_API_BASE || 'http://127.0.0.1:8000'
const hillstromBase = process.env.VITE_HILLSTROM_API_BASE || 'http://127.0.0.1:8100'

// 顺序即优先级：Hillstrom 专用规则优先于通用 /api 转发
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: devPort,
    strictPort: true,
    proxy: {
      '/api/v1/hillstrom': { target: hillstromBase, changeOrigin: true },
      '/api/v1/olist': { target: apiBase, changeOrigin: true },
      '/api/v1/platform': { target: apiBase, changeOrigin: true },
      '/api': { target: apiBase, changeOrigin: true },
    },
  },
  preview: {
    host: '127.0.0.1',
    port: 4174,
    strictPort: true,
  },
})
