// 前端开发与构建配置。Vue 插件编译单文件组件，开发服务器转发同源 HTTP 和 WebSocket 请求。
import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发端口未显式配置，Vite 通常从 5173 开始。以启动日志为准。
export default defineConfig({
  plugins: [vue()],
  // 独立诊断页复用媒体接收逻辑，不挂载控制首页。
  build: {
    rollupOptions: {
      input: {
        index: fileURLToPath(new URL('./index.html', import.meta.url)),
        mediaTest: fileURLToPath(new URL('./media-test.html', import.meta.url)),
      },
    },
  },
  server: {
    // 仅开发服务器使用此代理。后端端口由 Uvicorn 启动参数指定，两个目标需同步修改。
    proxy: {
      // 保留 /api 路径，转发健康检查和配置请求。
      '/api': 'http://127.0.0.1:8000',
      // 允许协议升级，转发设备、系统和回显通道。
      '/ws': {
        target: 'ws://127.0.0.1:8000',
        ws: true,
      },
    },
  },
  resolve: {
    // 把组件中的 @ 路径解析到 src，与 tsconfig.app.json 的路径映射对应。
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
})
