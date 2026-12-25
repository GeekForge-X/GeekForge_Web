// 首页路由。main.ts 安装此实例，App.vue 的 RouterView 在根路径显示 HomeView。
import { createRouter, createWebHistory } from 'vue-router'
import HomeView from '../HomeView.vue'

// 使用浏览器历史模式，部署基路径取自 Vite 的 BASE_URL。
const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [{ path: '/', component: HomeView }],
})

export default router
