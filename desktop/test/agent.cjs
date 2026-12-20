// 同一份模板和计划穿过三种入口。只连接夹具专用的本机端口，所有素材及凭据随夹具回收。
const assert=require('node:assert/strict')
const path=require('node:path')
const fs=require('node:fs')
const {execFileSync,spawn}=require('node:child_process')
const {createInterface}=require('node:readline')
const {suite}=require('./support.cjs')
const {home,py,window:launch,done}=suite('agent')
// 从夹具内启动，检查客户端不依赖源码工作目录。默认检测与显式指定的 Skill 都限制在本套件目录。
const clientOptions={cwd:home,windowsHide:true,env:{...process.env,HOME:home,USERPROFILE:home,
 CODEX_HOME:path.join(home,'.codex'),CLAUDE_CONFIG_DIR:path.join(home,'.claude')}}
const readToken=file=>JSON.parse(fs.readFileSync(file,'utf8')).token
let firstSettings,lastToken
const name='客户图册',description='每页四张，按输入顺序排版',group='电商'
const inputs=[0,1,2,3,4].map(n=>path.join(home,n+'.png'))
const output_dir=path.join(home,'交付')
py(`from PIL import Image
import sys
for i,p in enumerate(sys.argv[1:]):
    Image.new("RGB",(92,63),(42,i*50,80)).save(p)`,...inputs)
const originals=inputs.map(f=>fs.readFileSync(f))
function client(state){
 const token=readToken(state.config)
 function cli(...args){
  return JSON.parse(execFileSync(state.command,[...state.args,...args],{...clientOptions,encoding:'utf8',timeout:30000}))
 }
 async function request(action,args={},headers={}){
  const response=await fetch(state.endpoint+action,{method:'POST',body:JSON.stringify(args),
   headers:{'Content-Type':'application/json',Authorization:'Bearer '+token,...headers}})
  const body=await response.json()
  assert.equal(body.ok,response.ok)
  if(!response.ok)throw Error(body.error)
  return body.result
 }
 return {cli,request}
}
async function mcp(state,action,args,skillFile){
 const {command,args:argv}=JSON.parse(state.mcpConfig).mcpServers.pixelflow
 if(skillFile)argv.splice(-1,0,'--skill-file',skillFile)
 const proc=spawn(command,argv,{...clientOptions,stdio:['pipe','pipe','inherit']})
 const lines=createInterface({input:proc.stdout})[Symbol.asyncIterator]()
 const timeout=setTimeout(()=>proc.kill(),30000)
 const send=message=>proc.stdin.write(JSON.stringify({jsonrpc:'2.0',...message})+'\n')
 async function rpc(id,method,params){
  send({id,method,params})
  const reply=JSON.parse((await lines.next()).value)
  assert.equal(reply.id,id)
  assert.ok(!reply.error,reply.error?.message)
  return reply.result
 }
 try{
  const info=await rpc(1,'initialize',{protocolVersion:'2025-11-25',capabilities:{},clientInfo:{name:'test',version:'1'}})
  assert.equal(info.serverInfo.version,state.version)
  if(skillFile)assert.match(info.instructions,/1\.1\.0/)
  send({method:'notifications/initialized'})
  const tools=(await rpc(2,'tools/list',{})).tools
  assert.equal(tools.length,8)
  assert.ok(!tools.some(tool=>/batch|single|file_manage/.test(tool.name)))
  const reply=await rpc(3,'tools/call',{name:'pixelflow_'+action,arguments:args})
  assert.ok(!reply.isError,reply.content[0].text)
  return reply.structuredContent
 }finally{proc.stdin.end();clearTimeout(timeout)}
}
function assertDisabled(state){
 assert.equal(state.enabled,false)
 assert.equal(state.endpoint,'')
 assert.equal(fs.existsSync(state.config),false)
}
async function checkSkill(state,cli){
 const file=path.join(home,'测试 skills','pixelflow','SKILL.md')
 fs.mkdirSync(path.dirname(file),{recursive:true})
 const old='---\nname: pixelflow\ndescription: test\nmetadata:\n  version: "1.0.0"\n---\n'
 fs.writeFileSync(file,old)
 const check=result=>{
  assert.equal(result.version,'1.0.0')
  assert.equal(result.skill_version,'1.1.0')
  assert.equal(result.skill_check.status,'outdated')
  assert.equal(result.skill_check.installed[0].version,'1.0.0')
 }
 check(cli('--skill-file',file,'info'))
 check(cli('--skill-file',file,'call','capabilities').result)
 check(await mcp(state,'capabilities',{},file))
 assert.equal(fs.readFileSync(file,'utf8'),old)
 console.log('✓ CLI 和 MCP 都提示旧版 Skill，检查时保留原文件')
}
async function test({p,q,dialogs,click}){
 assertDisabled(await p.evaluate(()=>window.pixelHost.agentSettings()))
 const state=await p.evaluate(()=>window.pixelHost.agentSettings(true))
 assert.ok(state.enabled&&state.stable)
 assert.ok(path.isAbsolute(state.command))
 const prefix=path.join(home,'appData')+path.sep
 for(const file of [state.command,...state.args.filter(path.isAbsolute),state.config]){
  assert.ok(file.startsWith(prefix),file)
 }
 firstSettings=state
 const firstToken=readToken(state.config)
 assert.ok(firstToken)
 const {cli,request}=client(state)
 assert.equal(cli('info').compatible,true)
 await checkSkill(state,cli)
 await assert.rejects(request('capabilities',{},{Authorization:'Bearer invalid'}),/denied/)
 await assert.rejects(request('list_templates',{},{Origin:'https://example.com'}),/denied/)
 await assert.rejects(request('batch.start'),/Unknown/)
 await assert.rejects(request('run_workflow',{plan_id:'test',confirm_overwrite:true}),/Unexpected/)
 const features=await request('capabilities')
 assert.equal(features.version,state.version)
 assert.equal(features.skill_version,state.skillVersion)
 assert.equal(features.skill_status,undefined)
 await assert.rejects(request('capabilities',{skill_version:23}),/参数无效/)
 for(const [skill_version,status] of [['1.0.0','outdated'],[state.skillVersion,'current'],['1.10.0','newer'],['?','unknown']]){
  assert.equal((await request('capabilities',{skill_version})).skill_status,status)
 }
 assert.equal(features.nodes.length,11)
 assert.equal(features.nodes.find(n=>n.kind==='rename').params.template,'{name}_{n}')
 assert.deepEqual(features.ranges.target_size_kb,[1,100000])
 assert.deepEqual(features.basic_process.rotate_degrees,[0,90,180,270])
 assert.equal(features.basic_process.max_extra_sizes,7)
 assert.equal(features.basic_process.multi_size_overwrite_original,false)
 assert.equal(features.example.version,2)
 const catalog=cli('call','list_templates').result
 assert.equal(catalog.templates.filter(t=>t.official).length,6)
 const {flow}=await request('get_template',{name:'图片排版 PDF',official:true})
 const save={name,flow,description,group}
 await dialogs(0)
 await assert.rejects(request('save_template',save),/取消/)
 await dialogs(1)
 const entry=await mcp(state,'save_template',save)
 assert.deepEqual([entry.name,entry.description,entry.group],[name,description,group])
 await dialogs(1)
 await assert.rejects(request('save_template',save),/已存在/)
 await dialogs(1)
 const updated=await request('save_template',{name,flow,overwrite:true})
 assert.deepEqual(updated,{...entry,overwritten:true})
 const loaded=cli('call','get_template','--json',JSON.stringify({name})).result
 assert.equal(loaded.description,description)
 const planArgs={flow:loaded.flow,inputs,output_dir}
 await assert.rejects(request('plan_workflow',{...planArgs,inputs:[]}),/inputs/)
 const invalid=structuredClone(planArgs)
 invalid.flow.nodes[1].output.options.replace=true
 await assert.rejects(request('plan_workflow',invalid),/另存/)
 await assert.rejects(request('plan_workflow',{...planArgs,flow:{...flow,edges:[]}}),/输入|连接/)
 await dialogs(0)
 await assert.rejects(request('plan_workflow',planArgs),/取消/)
 await dialogs(1,1)
 const plan=await request('plan_workflow',planArgs)
 assert.equal(plan.input_count,5)
 assert.equal(plan.outputs.length,1)
 assert.ok(plan.outputs[0].startsWith(output_dir+path.sep))
 assert.ok(!fs.existsSync(plan.outputs[0]))
 const other=await request('plan_workflow',{...planArgs,inputs:inputs.slice(0,1)})
 assert.equal(other.input_count,1)
 assert.equal(await q('.file-row').count(),0)
 await dialogs(1)
 const {run_id}=await mcp(state,'run_workflow',{plan_id:plan.plan_id})
 let job
 for(let i=0;i<150;i++){
  job=await request('job_status',{run_id})
  if(job.status!=='running')break
  await new Promise(resolve=>setTimeout(resolve,100))
 }
 assert.equal(job.status,'completed',JSON.stringify(job))
 assert.deepEqual(job.committed,plan.outputs)
 assert.deepEqual(cli('call','job_status','--json',JSON.stringify({run_id})).result.committed,plan.outputs)
 py(`from pypdf import PdfReader
import sys
assert [len(p.images) for p in PdfReader(sys.argv[1]).pages]==[4,1]`,...plan.outputs)
 inputs.forEach((file,i)=>assert.deepEqual(fs.readFileSync(file),originals[i]))
 await assert.rejects(request('run_workflow',{plan_id:plan.plan_id}),/过期/)
 await assert.rejects(request('job_status',{run_id:'other'}),/未找到/)
 await dialogs(0)
 await assert.rejects(request('run_workflow',{plan_id:other.plan_id}),/取消/)
 console.log('✓ MCP / CLI / HTTP 共用个人模板和隔离计划，实际回读 PDF、拒绝覆盖和重复执行')
 const compressed=features.example
 Object.assign(compressed.nodes[1].params,{compress_mode:'size',target_size_kb:1})
 const noisy=path.join(home,'细节图.png')
 py('from PIL import Image;import sys;Image.effect_noise((512,512),96).convert("RGB").save(sys.argv[1])',noisy)
 await dialogs(1,1)
 const small=await request('plan_workflow',{flow:compressed,inputs:[noisy],output_dir})
 const submitted=await request('run_workflow',{plan_id:small.plan_id})
 let result
 for(let i=0;i<100;i++){
  result=await request('job_status',{run_id:submitted.run_id})
  if(result.status!=='running')break
  await new Promise(resolve=>setTimeout(resolve,100))
 }
 assert.equal(result.status,'completed')
 assert.ok(result.warning_count>0)
 assert.ok(result.warnings.some(w=>w.message.includes('仍超过目标')))
 assert.ok(fs.statSync(result.committed[0]).size>1024)
 console.log('✓ 达不到 1 KB 时保留成品并报告逐图警告')
 const variants=structuredClone(compressed)
 const params=variants.nodes[1].params
 params.target_size_kb=100
 Object.assign(params.geometry,{enable_rotate:true,rotate:90,enable_crop:true,crop_w:4,crop_h:3,
   enable_resize:true,resize_w:240})
 params.sizes=[{...features.basic_process.extra_size,resize_w:120}]
 params.precision.min_quality=65
 await dialogs(1,1)
 const sizes=await request('plan_workflow',{flow:variants,inputs:[noisy],output_dir})
 assert.equal(sizes.outputs.length,2)
 const variantJob=await request('run_workflow',{plan_id:sizes.plan_id})
 let finished
 for(let i=0;i<100;i++){
  finished=await request('job_status',{run_id:variantJob.run_id})
  if(finished.status!=='running')break
  await new Promise(resolve=>setTimeout(resolve,100))
 }
 assert.equal(finished.status,'completed',JSON.stringify(finished))
 assert.deepEqual([...finished.committed].sort(),[...sizes.outputs].sort())
 py(`from PIL import Image
import sys, os
assert sorted(Image.open(p).size for p in sys.argv[1:]) == [(120,90),(240,180)]
assert all(os.path.getsize(p) <= 102400 for p in sys.argv[1:])`,...finished.committed)
 console.log('✓ Agent 工作流从能力样例设置转向、比例、精准压缩与双规格，预检和实际成片一致')
 const rename=structuredClone(features.nodes.find(n=>n.kind==='rename'))
 rename.params.template='{prefix}_{n}'
 rename.params.group='prefix'
 assert.ok(features.rename.template_fields.includes('{prefix}'))
 assert.equal(features.rename.prefix_part_base,1)
 assert.equal(rename.params.prefix_separator,'')
 assert.equal(rename.params.prefix_part,1)
 assert.equal(features.rename.copy_only,true)
 assert.ok(features.rename.template_fields.includes('{excel}'))
 const renameFlow={version:2,name:'表格交付',nodes:[features.nodes.find(n=>n.kind==='source'),rename],
   edges:[{from:'source',port:'result',to:'rename',input:'images'}]}
 await dialogs(1,1)
 const renamePlan=await request('plan_workflow',{flow:renameFlow,inputs:inputs.slice(0,2),output_dir})
 const renamed=await request('run_workflow',{plan_id:renamePlan.plan_id})
 for(let i=0;i<100;i++){
  finished=await request('job_status',{run_id:renamed.run_id})
  if(finished.status!=='running')break
  await new Promise(resolve=>setTimeout(resolve,100))
 }
 assert.equal(finished.status,'completed',JSON.stringify(finished))
 assert.deepEqual(renamePlan.outputs.map(f=>path.basename(f)),['0_001.png','1_001.png'])
 assert.deepEqual(renamePlan.outputs.map(f=>fs.readFileSync(f)),originals.slice(0,2))
 console.log('✓ Agent 通过高级重命名节点另存，副本与源文件逐字节一致')
 if(process.env.PF_AGENT_TEST_EXE){
  const command=path.resolve(process.env.PF_AGENT_TEST_EXE),args=['--agent','--config',state.config]
  const frozen={...state,command,args,mcpConfig:JSON.stringify({mcpServers:{pixelflow:{command,args:[...args,'mcp']}}})}
  assert.equal(client(frozen).cli('call','capabilities').result.version,state.version)
  await checkSkill(frozen,client(frozen).cli)
  assert.ok((await mcp(frozen,'list_templates',{})).groups.includes(group))
  console.log('✓ 冻结版 CLI 和 MCP 客户端')
 }
 // 缺少外部客户端时，用户仍可在桌面停止独立工作流。
 const many=path.join(home,'待取消')
 fs.mkdirSync(many)
 for(let i=0;i<160;i++)fs.copyFileSync(noisy,path.join(many,i+'.png'))
 await p.evaluate(()=>window.pixelHost.engine['runtime.update']({patch:{batchAcceleration:'off'}}))
 await click('工作流')
 const white=(await request('get_template',{name:'白底商品图',official:true})).flow
 await dialogs(1,1)
 const cancel=await request('plan_workflow',{flow:white,inputs:[many],output_dir})
 await request('run_workflow',{plan_id:cancel.plan_id})
 assertDisabled(await p.evaluate(()=>window.pixelHost.agentSettings(false)))
 await click('运行历史')
 await click('取消运行')
 await p.getByRole('dialog').getByText('已取消',{exact:true}).waitFor()
 const reopened=await p.evaluate(()=>window.pixelHost.agentSettings(true))
 lastToken=readToken(state.config)
 assert.ok(lastToken&&lastToken!==firstToken)
 await assert.rejects(client(reopened).request('capabilities',{},{Authorization:'Bearer '+firstToken}),/denied/)
 console.log('✓ 接入停用后能从运行历史取消，工作台继续可用')
}
async function restart({p,click}){
 const state=await p.evaluate(()=>window.pixelHost.agentSettings())
 assert.ok(state.enabled)
 assert.equal(state.mcpConfig,firstSettings.mcpConfig)
 const token=readToken(firstSettings.config)
 assert.ok(token&&token!==lastToken)
 // 模拟已安装的客户端，沿用首次开启时复制的启动参数与配置路径。
 const {cli}=client(firstSettings)
 assert.equal(cli('info').compatible,true)
 assert.ok(cli('call','list_templates').result.groups.includes(group))
 assert.ok((await mcp(firstSettings,'list_templates',{})).groups.includes(group))
 const {request}=client(state)
 assert.ok((await request('list_templates')).groups.includes(group))
 await click('工作流')
 await click('模板库')
 await click('我的模板')
 await p.getByRole('dialog').getByText(description,{exact:true}).waitFor()
 await p.evaluate(()=>window.pixelHost.agentSettings(false))
 assert.equal(fs.existsSync(state.config),false)
 await assert.rejects(request('capabilities'))
 console.log('✓ 重启后桌面模板库可见 Agent 模板及说明，关闭后连接配置已清除')
}
async function restartDisabled({p}){
 assertDisabled(await p.evaluate(()=>window.pixelHost.agentSettings()))
 assert.equal(fs.existsSync(firstSettings.config),false)
 console.log('✓ 手动关闭后，重启仍保持关闭')
}
launch(test).then(()=>launch(restart)).then(()=>launch(restartDisabled)).then(done).catch(error=>{console.error(error);process.exitCode=1})
