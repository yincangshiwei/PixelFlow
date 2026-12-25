const assert=require('node:assert/strict')
const {suite}=require('./support.cjs')
const {window:launch,done}=suite('device-info')
const hardware={
 cpu_name:'Intel(R) Pentium(R) Gold G6400 CPU @ 4.00GHz',cpu_physical_cores:2,cpu_logical_cores:4,
 memory_total_mib:8192,os_name:'Windows',os_version:'10.0.22631',
 gpus:[{name:'Intel(R) UHD Graphics 610',driver_version:'31.0.101.2125',vram_mib:null}]
}
const cpu='Intel Pentium G6400，2 核 4 线程',full=cpu+' · UHD 610'

async function run({app,p,q,size,wait}){
 const device=q('.app-status > .row .device-info'),trigger=device.locator('button#deviceInfo')
 const panel=q('.device-panel'),closed=()=>panel.waitFor({state:'hidden'})
 assert.equal(await trigger.getAttribute('aria-label'),'设备信息')
 const actual=await p.evaluate(async()=>(await window.pixelHost.engine['runtime.visibility']({hidden:document.hidden})).hardware)
 // 夹具窗口不可见，直接派发悬停事件。点击和键盘仍走 Chromium 输入。
 await device.dispatchEvent('mouseenter')
 await panel.waitFor()
 if(actual?.cpu_name)assert.ok((await panel.innerText()).includes(actual.cpu_name))
 await device.dispatchEvent('mouseleave')
 await closed()

 // 在隔离实例中固定硬件，拦截复制，不读写系统剪贴板。
 await app.evaluate(({ipcMain},hardware)=>{
  ipcMain.removeHandler('engine:runtime.visibility')
  ipcMain.handle('engine:runtime.visibility',()=>({session:null,hardware}))
  ipcMain.removeHandler('text:copy')
  ipcMain.handle('text:copy',(_,text)=>{global.deviceCopy=text})
 },hardware)
 await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')))
 await wait(text=>document.querySelector('#deviceInfo').innerText.trim()===text,full)
 const labels=new Set()
 for(const [w,h] of [[780,455],[1024,695],[1140,760],[1280,760],[1536,925]]){
  await size(w,h)
  await wait(([w,h])=>{
   const scale=Math.min(1,w/1000,h/640)
   return Math.abs(innerWidth*scale-w)<2&&Math.abs(innerHeight*scale-h)<2
  },[w,h])
  await trigger.click()
  await panel.waitFor()
  const label=(await trigger.innerText()).trim()
  assert.ok(['','设备信息',cpu,full].includes(label),label)
  labels.add(label)
  assert.ok(await panel.evaluate(el=>{
   const bar=document.querySelector('.app-status')
   const copyright=bar.querySelector('a').parentElement.getBoundingClientRect()
   const right=bar.querySelector(':scope > .row').getBoundingClientRect()
   const box=el.getBoundingClientRect()
   return Math.abs(copyright.left+copyright.width/2-innerWidth/2)<2&&copyright.right<=right.left+1&&
    right.right<=innerWidth+1&&bar.scrollWidth<=bar.clientWidth+1&&document.documentElement.scrollWidth<=innerWidth+1&&
    box.left>=0&&box.right<=innerWidth+1&&box.top>=0&&box.bottom<=innerHeight+1&&el.scrollWidth<=el.clientWidth+1
  }),`状态栏或设备面板布局异常 ${w}×${h}，${label}`)
  await trigger.click()
  await closed()
 }
 assert.ok(labels.has(full)&&labels.size>1)
 console.log('✓ 五种窗口宽度下状态栏版权居中，设备信息自适应，面板未越界',Array.from(labels))

 await trigger.press('Enter')
 await panel.waitFor()
 await p.keyboard.press('Escape')
 await closed()
 await trigger.click()
 await device.dispatchEvent('mouseleave')
 await panel.locator('button.copy-device').click()
 await q('.toast').filter({hasText:'已复制'}).waitFor()
 const copy=await app.evaluate(()=>global.deviceCopy)
 for(const value of [hardware.cpu_name,'2 核 4 线程',hardware.gpus[0].name,hardware.gpus[0].driver_version])assert.ok(copy.includes(value),value)
 await q('.logs h2').first().click()
 await closed()
 console.log('✓ 真实设备悬停、键盘打开和关闭、点击固定、复制完整型号以及点击外部关闭')

 await p.keyboard.press('Control+k')
 await q('.tool-library input[type=search]').fill('设备信息')
 await p.keyboard.press('Enter')
 await panel.waitFor()
 await p.keyboard.press('Escape')
 await q('.settings-trigger').click()
 await q('.language-settings select').selectOption('en')
 await wait(()=>document.documentElement.lang==='en')
 await p.keyboard.press('Escape')
 await trigger.click()
 assert.match(await panel.innerText(),/2 cores, 4 threads/)
 assert.equal(await trigger.getAttribute('aria-label'),'Device info')
 await panel.locator('button.icon').click()
 await closed()
 console.log('✓ 设备信息搜索、语言切换和关闭按钮')
}
launch(run).then(done).catch(error=>{console.error(error);process.exitCode=1})
