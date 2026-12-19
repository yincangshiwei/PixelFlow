import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync } from 'node:fs'
import { readProduct } from './scripts/branding.mjs'
import { checkIdentity } from './scripts/identity.mjs'

// Include only public branding fields in the offline app, without running Python.
const root = new URL('../', import.meta.url)
export const product = readProduct(root,process.env.PF_EDITION,process.env.PF_EDITIONS_FILE)
if(product.VERSION!==JSON.parse(readFileSync(new URL('desktop/package.json',root),'utf8')).version)
  throw Error('请核对 config.py 的 APP_VERSION 和 desktop/package.json 的 version')
if(!product.COPYRIGHT_URL.startsWith('https://'))throw Error('请使用 HTTPS 版权链接')
const notes=readFileSync(new URL('resources/CHANGELOG.md',root),'utf8')
const license=checkIdentity(root,product,process.env.PF_EDITION)
export const releaseId=process.env.PF_RELEASE_ID||''

export default defineConfig(({command})=>({
  define: {
    ...(command==='build'?{'process.env.NODE_ENV':JSON.stringify('production')}:{}),
    __PF_PRODUCT__: JSON.stringify(product), __PF_RELEASE_NOTES__: JSON.stringify(notes),
    __PF_LICENSE__: JSON.stringify(license), __PF_RELEASE_ID__: JSON.stringify(releaseId)
  },
  plugins: [vue()],
  base: './',
  build: {
    target:'es2022', outDir:'dist/renderer', emptyOutDir:true,
    rollupOptions:{input:['index.html','auxiliary.html'],output:{manualChunks:{'log-messages':['./history-text.mts']}}}
  }
}))
