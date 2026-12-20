import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync } from 'node:fs'
import { readProduct } from './scripts/branding.mjs'
import { checkIdentity } from './scripts/identity.mjs'
import { syncDesktopVersion } from './scripts/sync-version.mjs'

// Include only public branding fields in the offline app, without running Python.
const root = new URL('../', import.meta.url)
export const product = readProduct(root,process.env.PF_EDITION,process.env.PF_EDITIONS_FILE)
if(!product.COPYRIGHT_URL.startsWith('https://'))throw Error('请使用 HTTPS 版权链接')
const notes=readFileSync(new URL('resources/CHANGELOG.md',root),'utf8')
const license=checkIdentity(root,product,process.env.PF_EDITION)
export const releaseId=process.env.PF_RELEASE_ID||''

export default defineConfig(({command})=>{
  // 仅构建时写入。成包验收也会导入此配置，读取产品信息不应改动源码。
  if(command==='build')syncDesktopVersion(root,product.VERSION)
  return {
    define: {
      ...(command==='build'?{'process.env.NODE_ENV':JSON.stringify('production')}:{}),
      __PF_PRODUCT__: JSON.stringify(product), __PF_RELEASE_NOTES__: JSON.stringify(notes),
      __PF_LICENSE__: JSON.stringify(license), __PF_RELEASE_ID__: JSON.stringify(releaseId)
    },
    plugins: [vue()],
    base: './',
    build: {
      target:'es2022', outDir:'dist/renderer', emptyOutDir:true,
      rollupOptions:{input:['index.html','auxiliary.html'],output:{manualChunks:{
        'log-messages':['./history-text.mts'],
        // 每版都会增长的更新日志和许可文本与工作台逻辑分别构建。
        'product':['./renderer/workspace/product.ts']
      }}}
    }
  }
})
