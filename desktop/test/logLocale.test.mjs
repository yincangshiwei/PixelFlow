import {test} from 'node:test'
import assert from 'node:assert/strict'
import {translate} from '../locale.mts'
import en from '../locales/en.json' with {type:'json'}
import zh from '../locales/zh-CN.json' with {type:'json'}
import {diagnosticTemplates,nestedParameters} from '../engine-templates.mts'
import {elapsedSuffix,engineText,eventFields,importOrigin,nodeTitle,resultFields,stepSummary,workflowInput} from '../engine-text.mts'
import {eventName,historyLabel,historyPage,historyRow,readHistoryPage} from '../history-text.mts'

const text=pack=>(key,params,context)=>translate(pack,key,params,context)
const t=text(en)

test('BEN3 区分阶段停滞与单张总时限，保留等待秒数',()=>{
 for(const [seconds,detail] of [[735.719,'BEN3 长时间未进入下一计算阶段，请检查 CPU 占用'],[1800,'BEN3 已达到 CPU 单张推理时限']]){
  const source='抠图超时（>'+seconds+'s） · '+detail
  assert.equal(engineText(source,t),'Cutout timed out (>'+seconds+'s) · '+en.messages[detail])
  assert.equal(engineText(source,text(zh)),source)
 }
})
const input='C:\\样张 · 保存\\文件 {0} $&.png'
const event=(type,payload)=>({
 id:'abc:3',seq:3,batch:'abc',time:'2026-02-01T12:00:00Z',level:'ok',job:'批次 aabbccdd / 01234567',
 text:eventName(type,text(zh)),detail:JSON.stringify({type,payload}),node:null,item:'input1'
})

test('动态诊断模板均有双语译文，编号有序，匹配后仅替换参数',()=>{
 assert.equal(new Set(diagnosticTemplates).size,diagnosticTemplates.length)
 const errors=[]
 for(const [key,indices] of Object.entries(nestedParameters)){
  assert.ok(diagnosticTemplates.includes(key),key)
  for(const i of indices)assert.ok(key.includes('{'+i+'}'),key)
 }
 for(const key of diagnosticTemplates){
  assert.ok(Object.hasOwn(en.messages,key)&&Object.hasOwn(zh.messages,key),key)
  const slots=[...key.matchAll(/\{(\d+)\}/g)].map(match=>Number(match[1]))
  assert.deepEqual(slots,Array.from(slots.keys()),key)
  const args=slots.map(i=>'value'+i)
  const original=translate(zh,key,args)
  const target=translate(en,key,args)
  const actual=engineText(original,t)
  if(actual!==target)errors.push({key,actual,target})
  assert.equal(engineText(original,text(zh)),original)
 }
 assert.deepEqual(errors,[])
})

test('诊断中的路径、用户输入与外部错误原样保留，组合消息和系统建议分别翻译',()=>{
 const key='预留目标已变化，请重新规划 {0}'
 assert.equal(engineText('预留目标已变化，请重新规划 '+input,t),t(key,[input]))
 for(const raw of [input,'/opt/标题 · 保存','https://example.invalid/保存','未知第三方诊断 {0}','[Errno 5] 文件系统消息'])
   assert.equal(engineText(raw,t),raw)
 assert.equal(engineText('路径 '+input+'\r\n[Errno 5] unknown',t),t('路径 {0}',[input])+'\n[Errno 5] unknown')
 assert.equal(engineText('透明副本未写出 · 文件不存在: '+input,t),
   t('透明副本未写出')+' · '+t('文件不存在: {0}',[input]))
 const override=text({messages:{'图层「{0}」的 Excel 未匹配到 {1}，已略过该层文字':'{1} ⟶ {0}'}})
 assert.equal(engineText('图层「保存」的 Excel 未匹配到 {0}.png，已略过该层文字',override),'{0}.png ⟶ 保存')
 assert.equal(importOrigin(input,t),input)
 assert.equal(importOrigin('剪贴板网页 · https://example.invalid/保存',t),t('剪贴板网页')+' · https://example.invalid/保存')
 assert.equal(importOrigin('C:\\报告.pdf · 第 20 页',t),'C:\\报告.pdf · Page 20')
 assert.doesNotThrow(()=>engineText('#1 保存 · '.repeat(1000)+'已完成',t))
})

test('处理结果只翻译已知诊断字段，保留元数据值、图层名、图片名与参数正文',()=>{
 const data={output_format:'原格式',color_conversion:'无 ICC，按 sRGB 处理',mode_converted:'RGBA→RGB (白底合并)',
   matting_smart_note:'手选候选 2',matting_keep_path:input,exif_orientation:'已按 EXIF 方向转正',
   overlays:[{name:'保存',content:'处理失败',warning:'缺少 A，使用 B 代替，图层「图，层」内容超出文本框'}],
   fields_written:['描述=作者=已完成','标题=保存','标记=(清空)'],fields_dropped:['版权'],
   name:'已完成',warnings:['透明图片改用 PNG 嵌入以保留边缘']}
 const original=structuredClone(data)
 const out=resultFields(data,t)
 assert.equal(out.output_format,t('原格式'))
 assert.equal(out.color_conversion,t('无 ICC，按 sRGB 处理'))
 assert.equal(out.matting_smart_note,t('手选候选 {0}',[2]))
 assert.equal(out.matting_keep_path,input)
 assert.equal(out.exif_orientation,t('已按 EXIF 方向转正'))
 assert.doesNotMatch(out.mode_converted,/\p{Script=Han}/u)
 assert.equal(out.overlays[0].content,'处理失败')
 assert.equal(out.overlays[0].name,'保存')
 assert.equal(out.overlays[0].warning,t('缺少 {0}，使用 {1} 代替',['A','B'])+' · '+t('图层「{0}」内容超出文本框',['图，层']))
 assert.deepEqual(out.fields_written,['Description=作者=已完成','Title=保存','Tags=(cleared)'])
 assert.deepEqual(out.fields_dropped,['Copyright'])
 assert.equal(out.name,'已完成')
 assert.deepEqual(out.warnings,[t(data.warnings[0])])
 assert.deepEqual(data,original)
})

test('工作流运行、阻塞、来源、文档页数和主结果支持回放翻译',()=>{
 const label='#3 基础处理'
 const title=nodeTitle(label,t)
 assert.equal(title,'#3 '+t('基础处理'))
 assert.equal(workflowInput(label+' · 主结果',t),t('{0} · 主结果',[title]))
 const folder='原目录 · '+input+' · 匹配 5 张（.png） · 跳过 2 项'
 assert.equal(workflowInput(folder,t),t('{0} · {1} · 匹配 {2} 张（{3}） · 跳过 {4} 项',[t('原目录'),input,5,'.png',2]))
 assert.equal(engineText(folder+'，没有可处理的图片',t),t('{0}，没有可处理的图片',[workflowInput(folder,t)]))
 assert.equal(engineText(label+' 执行失败',t),t('{0} 执行失败',[title]))
 assert.equal(engineText(label+' · 处理已取消',t),title+' · '+t('处理已取消'))
 const detail='7 张图片 → 2 份 PDF · 4 页 · 覆盖同名'
 assert.equal(stepSummary(detail,t),t('{0} 张图片 → {1} 份 {2} · {3} 页',[7,2,'PDF',4])+' · '+t('覆盖同名'))
 assert.equal(stepSummary('1 张图片 → 1 份 PDF · 1 页',t),'1 image → 1 PDF document · 1 page')
 assert.equal(stepSummary('1 个文件',t),'1 file')
 assert.equal(stepSummary('3 张图片 → 1 份 DOCX · 2 页',t),'3 images → 1 DOCX document · 2 pages')
 assert.doesNotMatch(workflowInput('原目录 · C:\\source · 匹配 1 张（PNG） · 跳过 1 项',t),/1 images|1 items/)
 const p={node_label:label,source:folder,detail,options:{prefix:'保存'},name:'输出',reason:'已取消预览'}
 const translated=eventFields(p,t)
 assert.deepEqual(translated,{...p,node_label:title,source:workflowInput(folder,t),detail:stepSummary(detail,t),reason:t(p.reason)})
 assert.equal(historyLabel('流程 abcdef12 · 第 2 轮',t,true),t('流程 {0} · {1}',['abcdef12','第 2 轮']))
 assert.equal(historyLabel('流程 abcdef12 · 第 2 轮',t),t('流程 {0} · 第 {1} 轮',['abcdef12',2]))
})

test('运行时进度、诊断报告、模型失败和放大趟数支持嵌套翻译',()=>{
 const messages=[
  '  目标目录: C:\\workspace\\uv',
  '✓ VC++ 运行库正常  ·  msvcp140=14.40  ·  注册表=14.40',
  '环境就绪（7 项依赖）  ·  torch 2.7 [cpu]  ·  CUDA不可用',
  '安装 PyTorch CUDA 版 (cu128) · https://example.invalid/whl/cu128',
  '原因: 匹配: RTX 50 系 (Blackwell) · sm_120 · 驱动 CUDA≤13.4 · 推荐 cu132。Blackwell 使用 PyTorch 2.7 或更新版本的 cu128 及以上构建。cu126/cu124 不含 sm_120 内核。',
  '已就绪 · ImageSR W4A8 · CPU（系统内存）',
  '当前 assets: 无',
  '未知命令: (空)',
  'nvidia-smi 返回错误: 未知',
  '目录: C:\\model  (布局: 未识别)',
  '已安装 2.8，但 CUDA 运算失败。请核对显卡驱动和 CUDA_VISIBLE_DEVICES。请先排查驱动或选择 CPU，未重复下载。',
  '当前 VC++ 检测为正常（已安装）。若仍失败，可尝试：1) 再修复一次 VC++ 并重启；2) 暂时排除杀毒对 runtime/envs 的拦截；3) 「强制重建环境」重装 torch。',
  '抠图失败 (BEN3): BEN3 返回的遮罩数量与输入不符',
  '上次环境维护意外中断，已恢复备份，请重新检测',
  'HF 镜像 · 连接失败（OSError，错误码 7），准备重试',
  '无法识别显卡架构（RTX，nvidia-smi 未报告 compute_cap）。DLSS5 需要 RTX 40 系及以上。 若确认显卡符合要求，可在配置页开启「跳过显卡架构校验」。',
 ]
 const source=messages.join('\n')
 const result=engineText(source,t)
 assert.doesNotMatch(result,/\p{Script=Han}/u)
 assert.ok(result.includes('cu132')&&result.includes('error code 7'))
 assert.equal(engineText(source,text(zh)),source)
 const summary=resultFields({
  gpu:'NVIDIA GeForce RTX · Blackwell (50系) · 驱动 616.56',
  passes:['1× DLAA（仅增强不放大）','2× Quality'],
  pass_detail:'第1趟 1× DLAA（仅增强不放大）: 80×50 → 80×50 | 第2趟 2× Quality: 80×50 → 160×100',
 },t)
 assert.doesNotMatch(JSON.stringify(summary),/\p{Script=Han}/u)
 assert.match(summary.pass_detail,/Pass 2 2× Quality: 80×50 → 160×100/)
 assert.ok(engineText('运行时目录不存在：'+input,t).endsWith(input))
})

test('历史记录的标题、详情和搜索使用相同译文，回退原文且保留行标识和游标',()=>{
 const p={name:'已完成',path:input,details:{output_format:'原格式'},warnings:['无 ICC，按 sRGB 处理']}
 const raw=event('succeeded',p)
 const localized=historyRow(raw,t)
 assert.equal(localized.job,'Batch aabbccdd / 01234567')
 assert.equal(localized.text,[t('已完成'),'已完成',t(p.warnings[0])].join(' · '))
 assert.equal(localized.original,raw.detail)
 const details=JSON.parse(localized.detail).payload
 assert.equal(details.name,'已完成')
 assert.equal(details.path,input)
 assert.equal(details.details.output_format,t('原格式'))
 assert.equal(historyRow(raw,text(zh)).detail,raw.detail)
 for(const term of ['ORIGINAL FORMAT','原格式','Batch aabbccdd','assuming srgb',input,'Succeeded']){
   const page=historyPage({rows:[raw],cursor:'abc:32'},term,t)
   assert.deepEqual(page,{rows:[localized],cursor:'abc:32'},term)
 }
 assert.deepEqual(historyPage({rows:[raw],cursor:'abc:32'},'absent',t),{rows:[],cursor:'abc:32'})
 assert.equal(historyRow(raw,text({messages:{'原格式':'Originale'}})).detail.includes('Originale'),true)
})

test('处理耗时以秒展示，保留毫秒精度和原始记录，按两种格式都能检索历史',()=>{
 const samples=[[0,'0'],[1,'0.001'],[30,'0.03'],[999,'0.999'],[1000,'1'],[1250,'1.25'],[60501,'60.501']]
 for(const [elapsed_ms,seconds] of samples){
   const payload=Object.freeze({elapsed_ms,path:'C:\\100 ms\\原图.png'})
   assert.equal(elapsedSuffix(payload),' · '+seconds+' s')
   assert.deepEqual(eventFields(payload,t),{elapsed_s:Number(seconds),path:payload.path})
 }
 for(const elapsed_ms of [undefined,null,-1,NaN,'1000'])assert.equal(elapsedSuffix({elapsed_ms}),'')
 for(const translate of [text(zh),t])for(const type of ['succeeded','failed','finished']){
   const raw=event(type,{elapsed_ms:1234})
   const row=historyRow(raw,translate)
   assert.equal(row.text,eventName(type,translate)+' · 1.234 s')
   assert.deepEqual(JSON.parse(row.detail).payload,{elapsed_s:1.234})
   assert.equal(row.original,raw.detail)
   for(const term of ['1.234 s','elapsed_ms']){
     assert.deepEqual(historyPage({rows:[raw],cursor:null},term,translate).rows,[row])
   }
 }
})

test('维护、损坏行和异常记录保留排查信息，凭据不会进入复制或导出文本',()=>{
 const job='配置-abcdef12 · 验证模型环境 · BEN3'
 const message='已完成并复检'
 const base=event('failed',{})
 const runtime=historyRow({...base,job,text:message,detail:JSON.stringify({message})},t)
 assert.equal(runtime.job,t('配置-{0} · {1}',['abcdef12',t('验证模型环境')+' · BEN3']))
 assert.equal(runtime.text,t(message))
 assert.equal(JSON.parse(runtime.detail).message,t(message))
 const bad=historyRow({...base,text:'无法解析日志记录',detail:'字节位置 245'},t)
 assert.equal(bad.text,t('无法解析日志记录'))
 assert.equal(bad.detail,t('字节位置 {0}',[245]))
 const failed=historyRow(event('failed',{reason:'文件不存在: https://example.invalid/test?token=private-value'}),t)
 assert.doesNotMatch(failed.text+failed.detail+failed.original,/private-value/)
 assert.match(failed.text,/token=\*\*\*/)
 assert.equal(eventName('constructor',t),'constructor')
})

test('按匹配结果分页，跨空页和同一磁盘页断点返回时与导出逐条一致',async()=>{
 const pages=new Map()
 const matched=[0,2,0,56,95,0,49,4]
 for(const [page,count] of matched.entries()){
   const rows=Array.from({length:100},(_,i)=>({
     ...event('succeeded',{details:{output_format:i<count?'原格式':'png'}}),id:page+'/'+i
   }))
   pages.set(page?String(page):'',{rows,cursor:page+1===matched.length?null:String(page+1)})
 }
 const read=async cursor=>pages.get(cursor)
 const term=t('原格式')
 const first=await readHistoryPage(read,{cursor:'',skip:0},term,t)
 assert.equal(first.rows.length,100)
 assert.deepEqual(first.next,{cursor:'4',skip:42})
 const second=await readHistoryPage(read,first.next,term,t)
 const third=await readHistoryPage(read,second.next,term,t)
 assert.equal(second.rows.length,100)
 assert.equal(third.rows.length,6)
 assert.equal(third.next,null)
 const displayed=[...first.rows,...second.rows,...third.rows].map(r=>r.id)
 const exported=[...pages.values()].flatMap(page=>historyPage(page,term,t).rows.map(r=>r.id))
 assert.equal(new Set(displayed).size,206)
 assert.deepEqual(displayed,exported)
 assert.deepEqual(await readHistoryPage(read,first.next,'原格式',t),second)
 const full=Array.from({length:100},()=>event('succeeded',{details:{output_format:'原格式'}}))
 const exact=await readHistoryPage(async cursor=>cursor?{rows:[event('started',{})],cursor:null}:
   {rows:full,cursor:'rest'},{cursor:'',skip:0},term,t)
 assert.equal(exact.rows.length,100)
 assert.equal(exact.next,null)
 assert.equal(await readHistoryPage(async()=>undefined,first.next,term,t),undefined)
 await assert.rejects(readHistoryPage(async cursor=>({cursor,rows:[]}),first.next,term,t),/pagination/i)
})
