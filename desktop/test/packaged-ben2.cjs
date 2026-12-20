// 由 packaged.cjs <exe> standard --ben3 或 --ben2 调用，在临时用户目录复用本机离线依赖。
const path=require('node:path')
const assert=require('node:assert/strict')
const fs=require('node:fs')
const {openTool}=require('./support.cjs')

const id=process.argv.includes('--ben3')?'ben3':'ben2'
const root=path.resolve(process.env.PF_BEN_ROOT||path.join(__dirname,'../..'))
const weights=path.join(root,'models/matting',id)
const libraries=path.join(root,'runtime/envs',id,'.venv/Lib/site-packages')
function prepare(py,profile,fixture,env){
 const tools=path.resolve(__dirname,'../../tools/acceptance')
 py(String.raw`
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from ben2 import prepare, sample
profile = Path(sys.argv[2])
prepare(profile/"workspace",sys.executable,Path(sys.argv[5]),Path(sys.argv[4]),sys.argv[6])
sample(profile).rename(Path(sys.argv[3])/"例.png")
`,tools,profile,fixture,weights,libraries,id)
 Object.assign(env,{PYTHONNOUSERSITE:'1',PYTHONDONTWRITEBYTECODE:'1',HF_HUB_OFFLINE:'1',
   TRANSFORMERS_OFFLINE:'1',HF_HOME:path.join(profile,'hf'),TORCH_HOME:path.join(profile,'torch')})
}

async function configure(app,page,reopen){
 page.setDefaultTimeout(120000)
 await openTool(page,'透明图处理')
 const label=name=>page.getByLabel(name,{exact:true})
 const button=name=>page.getByRole('button',{name,exact:true})
 const selectable=()=>label('抠图模型').locator('option').evaluateAll(items=>items.filter(el=>!el.disabled).map(el=>el.value))
 if(!reopen){
   assert.deepEqual(await selectable(),[])
   await app.evaluate(({dialog},expected)=>{
     dialog.showMessageBox=async(_win,options)=>({
       response:options.detail===expected&&options.buttons[1]==='允许'?1:0,
     })
   },weights)
   await button('抠图模型配置').click()
   await label('查看模型').selectOption(id)
   await label('本地路径').fill(weights)
   await button('保存路径').click()
   await page.waitForFunction(async ([path,id])=>{
     const state=await window.pixelHost.engine['runtime.get']({})
     return state.settings[id]===path&&!!state.models[id].weight
   },[weights,id],{polling:250,timeout:45000})
   await button('刷新状态').click()
   await page.locator('.runtime-panel').getByText('已就绪 · CUDA',{exact:true}).waitFor()
   if(await button('设为默认模型').count()){
     await button('设为默认模型').click()
     await button('设为默认模型').waitFor({state:'hidden'})
   }
   await label('查看模型').selectOption('rmbg2')
   assert.ok(await button('设为默认模型').isDisabled())
   await button('关闭').click()
 }
 assert.deepEqual(await selectable(),[id])
 const state=await page.evaluate(()=>window.pixelHost.engine['runtime.get']({}))
 assert.ok(state.models[id].ready&&state.models[id].cuda&&!state.models.rmbg2.ready)
 assert.equal(state.settings.model,id)
 assert.equal(state.settings[id],weights)
 if(!reopen){
   await label('画布与主体').uncheck()
   await label('裁剪透明边缘').uncheck()
   await label('AI 抠图').check()
   assert.equal(await label('抠图模型').inputValue(),id)
 }
 console.log('✓ 成包工作台验证 '+id+' 就绪、其他模型不可选',reopen?'重开':'首开')
}

function verify(py,profile,output){
 const log=path.join(profile,'workspace/logs/transparent_image/current.log')
 const events=fs.readFileSync(log,'utf8').trim().split(/\r?\n/).map(line=>JSON.parse(line))
 const saved=events.filter(e=>e.type==='succeeded')
 assert.equal(saved.length,1)
 assert.match(saved[0].payload.details.matting_device,/^cuda/)
 assert.equal(saved[0].payload.details.matting_model,id)
 assert.equal(saved[0].payload.path,output)
 py("from PIL import Image;import sys; im=Image.open(sys.argv[1]); assert im.size==(500,400); assert im.getchannel('A').getextrema()==(0,255)",output)
 console.log('✓ 已核对 '+id+' 成片、CUDA 实际设备、尺寸和完整 Alpha 范围')
}
module.exports={prepare,configure,verify}
