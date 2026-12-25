// 浏览器入口。index.html 加载此模块，根组件 App 通过路由显示 HomeView。
import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import router from './router'

// 创建 Vue 应用实例，实际渲染在 mount 时开始。
const app = createApp(App)

// 先注册 Pinia 共享状态，再安装路由。首页及子组件由此取得同一个 dashboard 仓库。
app.use(createPinia())
app.use(router)

// 挂到 index.html 的唯一应用容器。
app.mount('#app')
