// npm run lint 使用此配置检查 Vue 和 TypeScript 文件，格式规则交由 Prettier 处理。
import { globalIgnores } from 'eslint/config'
import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import pluginVue from 'eslint-plugin-vue'
import skipFormatting from 'eslint-config-prettier/flat'

export default defineConfigWithVueTs(
  {
    name: 'app/files-to-lint',
    files: ['**/*.{vue,ts,mts}'],
  },

  // 排除生成的构建目录和覆盖率报告。
  globalIgnores(['**/dist/**', '**/dist-ssr/**', '**/coverage/**']),

  // 组合 Vue 必要规则与 TypeScript 推荐规则。
  ...pluginVue.configs['flat/essential'],
  vueTsConfigs.recommended,

  skipFormatting,
)
