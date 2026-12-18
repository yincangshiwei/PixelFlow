// 生成方便本地传阅的独立预览，解耦正式打包脚本。
const fs = require('node:fs')
const path = require('node:path')
const source = name => fs.readFileSync(path.join(__dirname, name))
const out = path.resolve(__dirname, '../../dist/installer-preview/PixelFlow.html')
let html = source('index.html').toString()
  .replace('<link rel="stylesheet" href="preview.css">', () => '<style>' + source('preview.css') + '</style>')
  .replace('<script defer src="preview.js"></script>', '')
  .replace('</body>', () => '<script>' + source('preview.js') + '</script></body>')
// 复用缩略图的数据，避免把默认背景图嵌入两次。
html = html.replace(/src="([a-z./]+\.jpg)"/g, (_, file) => 'src="data:image/jpeg;base64,' + source(file).toString('base64') + '"')
fs.mkdirSync(path.dirname(out), { recursive: true })
fs.writeFileSync(out, html)
console.log(out)
