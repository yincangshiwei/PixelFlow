// 由 tools/acceptance/dlss.py --desktop 创建校验过的临时运行时。
const assert=require('node:assert/strict')
const {openTool}=require('./support.cjs')
const fs=require('node:fs'),path=require('node:path')
const root=process.env.PF_VERIFIED_DLSS_TEST_ROOT
if(!root||!path.isAbsolute(root))throw Error('请通过 dlss.py --desktop 启动')
const runtime=path.join(root,'sample')
const source=path.join(root,'输入.png')

function prepare(_py,_profile,fixture){
 fs.copyFileSync(source,path.join(fixture,'例.png'),fs.constants.COPYFILE_EXCL)
}

async function configure(app,page,reopen){
 const button=name=>page.getByRole('button',{name,exact:true})
 const state=()=>page.evaluate(()=>window.pixelHost.engine['runtime.get']({}))
 page.setDefaultTimeout(120000)
 await openTool(page,'高清放大')
 if(!reopen){
   await app.evaluate(({dialog},expected)=>{
     dialog.showMessageBox=async(_win,options)=>({
       response:options.detail===expected&&options.buttons[1]==='允许'?1:0,
     })
   },runtime)
   await button('高清放大引擎').click()
   await page.getByLabel('运行时目录',{exact:true}).fill(runtime)
   await button('保存目录').click()
   await page.waitForFunction(async path=>{
     const s=await window.pixelHost.engine['runtime.get']({})
     return s.settings.enginePath===path&&s.job?.status==='completed'
   },runtime,{polling:250,timeout:45000})
   await button('校验文件哈希').click()
   await page.locator('.runtime-panel').getByText('已就绪 · DLSS 5',{exact:true}).waitFor()
   const bundle=(await state()).report.dlss
   assert.ok(bundle.ready&&bundle.usable&&bundle.verified&&bundle.files.length===5)
   assert.ok(bundle.files.every(f=>f.match===true))
   await button('关闭').click()
 }
 const config=(await state()).settings
 assert.equal(config.enginePath,runtime)
 assert.equal(config.skipGpu,false)
 assert.equal(config.placeholder,false)
 console.log('✓ 运行时路径、正式后端与硬件检查开关',reopen?'重开':'首开')
}

function verify(py,profile,output){
 const log=path.join(profile,'workspace/logs/upscale/current.log')
 const saved=fs.readFileSync(log,'utf8').trim().split(/\r?\n/).map(line=>JSON.parse(line)).filter(e=>e.type==='succeeded')
 assert.equal(saved.length,1)
 const {details,path:file}=saved[0].payload
 assert.equal(file,output)
 assert.equal(details.backend,'native(feature-18)')
 assert.ok(details.feature_18_verified&&details.alpha_preserved)
 py(String.raw`
from PIL import Image, ImageChops
import sys
with Image.open(sys.argv[1]) as im,Image.open(sys.argv[2]) as dest:
    assert dest.size==(1280,960)
    alpha=im.getchannel('A').resize(dest.size,Image.Resampling.LANCZOS)
    assert ImageChops.difference(dest.getchannel('A'),alpha).getbbox() is None
`,source,output)
 console.log('✓ 窗口实际输出 1280 × 960，原生 feature-18 已验证，Alpha 逐像素一致')
}
module.exports={prepare,configure,verify}
