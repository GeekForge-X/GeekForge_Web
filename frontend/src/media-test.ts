// 仅挂载普通音视频诊断页，复用页面标识，不启动设备通信或输入采集。
import { createPinia } from 'pinia'
import { createApp } from 'vue'
import MediaTest from './MediaTest.vue'

createApp(MediaTest).use(createPinia()).mount('#app')
