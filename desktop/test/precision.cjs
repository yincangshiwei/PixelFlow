// 真实引擎和独立 Electron 桌面。混批只重试超限原图，核对两次成片、预览和原文件。
const assert=require('node:assert/strict')
const fs=require('node:fs')
const path=require('node:path')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('precision')
const files=['A-达标.jpg','B-细节.png'].map(name=>path.join(home,name))
const output=path.join(home,'desktop','PixelFlow_output')
const names=()=>fs.readdirSync(output).sort()
const en=require('../locales/en.json').messages

async function exercise({p,q,label,button,click,wait,dialogs,size}){
 const advanced=q('[data-shortcut="compressPlus"]')
 const set=async(name,n)=>{
   await label(name).fill(String(n))
   await label(name).press('Enter')
 }
 async function shortcut(){
   await p.keyboard.press('Control+k')
   await q('.tool-search input').fill('A06')
   await q('.tool-open[data-tool="compressPlus"]').click()
   await wait(()=>document.activeElement.dataset.shortcut==='compressPlus')
   assert.equal(await advanced.evaluate(node=>node.open),true)
 }
 async function language(code){
   await q('.settings-trigger').click()
   await q('.language-settings select').selectOption(code)
   await wait(value=>document.documentElement.lang===value,code)
   await q('dialog[open] .dialog-inner > header button').click()
   await q('.language-settings').waitFor({state:'hidden'})
 }
 async function narrow(){
   await advanced.scrollIntoViewIfNeeded()
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
   for(const selector of ['#parameters','.compression','.precision','.precision-options']){
     const [width,content]=await q(selector).evaluate(el=>[el.clientWidth,el.scrollWidth])
     assert.ok(width>0&&content<=width+1,selector+' '+content+' / '+width)
   }
 }
 async function run(count){
   await click('开始处理 · '+count)
   await wait(n=>document.querySelector('.actions .run')&&
     document.querySelector('.actions .ok')?.textContent==='成功 '+n,count)
   assert.equal(await button('效果预览').getAttribute('aria-pressed'),'true')
 }

 await shortcut()
 assert.ok(!await label('图片压缩').isChecked())
 assert.match(await advanced.innerText(),/开启图片压缩.*按大小/)
 await click('启用按大小压缩')
 assert.ok(await label('图片压缩').isChecked())
 assert.equal(await p.getByLabel('压缩方式').inputValue(),'size')
 await set('目标大小',10)
 await set('最低质量',75)
 await label('已达标时保留原文件内容').check()
 assert.match(await advanced.innerText(),/全部元数据/)
 assert.ok(!await label('允许缩小超限图片').isChecked())
 await shortcut()
 assert.equal(await label('最低质量').inputValue(),'75')
 assert.ok(await label('已达标时保留原文件内容').isChecked())
 await dialogs(files)
 await click('添加文件')
 await q('.file-row').nth(1).waitFor()
 await run(2)
 assert.deepEqual(names(),['A-达标.jpg','B-细节.jpg'])
 assert.deepEqual(fs.readFileSync(path.join(output,'A-达标.jpg')),fs.readFileSync(files[0]))
 const first=fs.readFileSync(path.join(output,'B-细节.jpg'))
 assert.ok(first.length>10240)
 await click('压缩超限 1')
 await wait(()=>document.querySelectorAll('.file-row').length===1)
 assert.equal(await label('素材筛选').inputValue(),'overLimit')
 assert.match(await q('.file-row').innerText(),/B-细节/)
 await q('.result-info').getByText(/未允许缩小/).waitFor()
 await click('选中超限原图并调参')
 assert.equal(await button('原始素材').getAttribute('aria-pressed'),'true')
 assert.ok(await label('仅选中 1').isChecked())
 assert.ok(await q('.file-row .mark input').isChecked())
 assert.match(await q('.file-row').innerText(),/B-细节\.png/)
 await label('允许缩小超限图片').check()
 await set('最小宽度',120)
 await set('最小高度',80)
 await size(940,480)
 await wait(()=>innerWidth===940)
 await narrow()
 await language('en')
 await narrow()
 for(const [key,value] of [['最低质量','75'],['最小宽度','120'],['最小高度','80']]){
   assert.match(en[key],/[A-Za-z]/)
   assert.equal(await label(en[key]).inputValue(),value)
 }
 assert.ok(await label(en['允许缩小超限图片']).isChecked())
 assert.ok(await label(en['已达标时保留原文件内容']).isChecked())
 assert.doesNotMatch(await advanced.innerText(),/[\u4e00-\u9fff]/)
 await language('zh-CN')
 await size(1536,925)
 await click('单张试调')
 await wait(()=>document.querySelector('.preview-note')?.textContent.includes('已缩小至'))
 const text=await q('.preview-note').innerText()
 assert.match(text,/已满足目标/)
 const bytes=Number(text.match(/（(\d+) 字节）/)[1])
 const sizeMatch=text.match(/已缩小至 (\d+) × (\d+) px/)
 const [width,height]=sizeMatch.slice(1).map(Number)
 assert.ok(bytes<=10240&&width>=120&&width<450&&height>=80&&height<300)
 await run(1)
 await q('.result-info').getByText(/已缩小至/).waitFor()
 assert.equal(await button('选中超限原图并调参').count(),0)
 assert.equal(names().length,3)
 assert.deepEqual(fs.readFileSync(path.join(output,'B-细节.jpg')),first)
 const retry=names().filter(name=>!['A-达标.jpg','B-细节.jpg'].includes(name))
 assert.equal(retry.length,1)
 const file=path.join(output,retry[0])
 assert.equal(fs.statSync(file).size,bytes)
 const read=py('import sys,json;from PIL import Image;im=Image.open(sys.argv[1]);im.load();print(json.dumps([im.format,*im.size]))',file)
 assert.deepEqual(JSON.parse(read),['JPEG',width,height])
 console.log('✓ 精准压缩入口、原样保留、超限筛选与单项重试、中英文窄窗、预览和成片回读',text)
}

async function run(){
 py(String.raw`
import sys
from random import Random
from PIL import Image
Image.new("RGB",(240,80),"blue").save(sys.argv[1],quality=71)
Image.frombytes("RGB",(450,300),Random(320).randbytes(450*300*3)).save(sys.argv[2])
`,...files)
 const originals=files.map(file=>fs.readFileSync(file))
 await launch(exercise)
 files.forEach((file,index)=>assert.deepEqual(fs.readFileSync(file),originals[index]))
 done()
}
run().catch(error=>{console.error(error);process.exitCode=1})
