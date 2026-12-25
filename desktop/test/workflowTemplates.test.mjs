import {test} from 'node:test'
import assert from 'node:assert/strict'
import {createNode,validateFlow} from '../renderer/domain/workflow.ts'
import {newLayer} from '../renderer/domain/layers.ts'
import {locations} from '../renderer/domain/workflowRemap.ts'
import {descriptionLimit,templateDescription,packTemplate,unpackTemplate} from '../renderer/domain/workflowTemplate.ts'
import {officialTemplates} from '../renderer/workflow/official.ts'

test('官方模板分组清楚，按当前素材和本机桌面规划，不携带绝对路径',()=>{
 assert.deepEqual(new Set(officialTemplates.map(t=>t.group)),new Set(['压缩转换','商品图片','文档排版']))
 assert.equal(new Set(officialTemplates.map(t=>t.name)).size,officialTemplates.length)
 for(const template of officialTemplates){
  const flow=template.create('ben3')
  assert.equal(flow.name,template.name)
  assert.deepEqual(validateFlow(flow),[],template.name)
  assert.deepEqual(locations(flow),[],template.name)
  assert.equal(flow.nodes.filter(n=>n.kind==='source').length,1)
  assert.ok(!flow.nodes.some(n=>n.kind==='path'||n.kind==='folder'))
  for(const n of flow.nodes.filter(n=>n.output.enabled||n.kind==='output')){
   assert.equal(n.output.options.mode,'desktop',template.name)
   assert.equal(n.output.options.replace,false,template.name)
   assert.equal(n.output.path,'',template.name)
  }
 }
})

test('同一官方模板重新加载生成独立节点，抠图读取本次模型偏好',()=>{
 const template=officialTemplates.find(t=>t.name==='抠图与排版')
 const first=template.create('ben2')
 const matte=flow=>flow.nodes.find(n=>n.kind==='transparent_image')
 const doc=flow=>flow.nodes.find(n=>n.kind==='img2doc')
 assert.equal(matte(first).params.matting_model,'ben2')
 assert.equal(matte(first).params.matting_smart,true)
 matte(first).params.matting_smart=false
 doc(first).params.count_per_page=9
 const next=template.create('ben3')
 assert.equal(matte(next).params.matting_model,'ben3')
 assert.equal(matte(next).params.matting_smart,true)
 assert.equal(matte(first).params.matting_smart,false)
 assert.equal(matte(first).params.matting_model,'ben2')
 assert.equal(doc(next).params.count_per_page,4)
 assert.equal(doc(first).params.count_per_page,9)
 assert.ok(first.nodes.every(n=>!next.nodes.some(other=>other.id===n.id)))
 assert.deepEqual(validateFlow(next),[])
})

const draft=(...nodes)=>({version:2,name:'迁移测试',nodes,edges:[]})
const desktop='C:\\Users\\甲\\Desktop'

test('说明属于模板库，不改变工作流，兼容无说明旧条目和清空操作',()=>{
 const flow=officialTemplates[0].create('ben3')
 const entry=packTemplate(flow,'压缩',desktop,'   预览图\n适用于网页   ')
 assert.equal(entry.description,'预览图\n适用于网页')
 assert.deepEqual(unpackTemplate(entry,desktop,[]),flow)
 assert.equal(packTemplate(flow,'压缩',desktop).description,'')
 delete entry.description
 assert.equal(templateDescription(entry.description),'')
 assert.deepEqual(unpackTemplate(entry,desktop,[]),flow)
 assert.equal(templateDescription('\n  '),'')
 assert.equal(templateDescription('图'.repeat(descriptionLimit)).length,descriptionLimit)
 for(const invalid of [null,123,'abc\0def','图'.repeat(descriptionLimit+1)])
  assert.throws(()=>templateDescription(invalid),/说明/)
})

test('桌面本身和子目录跟随当前系统，忽略未启用的旧输出位置，保留原画布',()=>{
 const input=createNode('path',0,0),basic=createNode('basic_process',260,0),doc=createNode('img2doc',520,0)
 input.params.path='c:/Users/甲/desktop/当前素材'
 basic.output.options.mode='custom'
 basic.output.path=desktop
 doc.output.path='D:\\旧输出'
 const flow=draft(input,basic,doc),before=structuredClone(flow)
 const entry=packTemplate(flow,'冲印',desktop)
 assert.deepEqual(flow,before)
 assert.equal(entry.group,'冲印')
 assert.deepEqual(entry.folders,[])
 assert.deepEqual(locations(entry.flow),[])
 const restored=unpackTemplate(entry,'/Users/b/Desktop',[])
 assert.equal(restored.nodes[0].params.path,'/Users/b/Desktop/当前素材')
 assert.equal(restored.nodes[1].output.path,'/Users/b/Desktop')
 assert.equal(restored.nodes[2].output.path,'')
 assert.equal(unpackTemplate(entry,'Z:\\新桌面',[]).nodes[0].params.path,'Z:\\新桌面\\当前素材')
 assert.deepEqual(locations(entry.flow),[])
})

test('同一外部目录的字体、图层、排序和元数据表只需选一次，保留字体名与原文',()=>{
 const overlay=createNode('image_overlay',0,0),doc=createNode('img2doc',260,0),meta=createNode('metadata_edit',520,0)
 overlay.params.elements=[
  {...newLayer('text'),source:'excel',excelFile:'X:\\资料\\价格.xlsx',fontFamily:'x:/资料/标题.ttf',content:'X:\\资料\\不替换'},
  {...newLayer('image'),asset:'x:\\资料\\徽标.png'}
 ]
 Object.assign(doc.params,{sort_mode:'excel_sort',excel_path:'X:/资料/顺序.xlsx',overlay_layers:[
  {...newLayer('text',true),fontFamily:'Microsoft YaHei',source:'excel',excelFile:'X:\\资料\\标题.xlsx'},
  {...newLayer('image',true),asset:'\\\\NAS\\素材\\页脚.png'}
 ]})
 Object.assign(meta.params.fields.title,{enabled:true,source:'excel',excel_file:'x:/资料/标签.xlsx'})
 const entry=packTemplate(draft(overlay,doc,meta),'商品图',desktop)
 assert.equal(entry.folders.length,2)
 assert.deepEqual(locations(entry.flow),[])
 assert.throws(()=>unpackTemplate(entry,desktop,['/仅提供一个目录']))
 const [a,b,c]=unpackTemplate(entry,desktop,['/mnt/资料库','E:\\图层']).nodes
 const [text,image]=a.params.elements
 assert.equal(text.fontFamily,'/mnt/资料库/标题.ttf')
 assert.equal(text.content,'X:\\资料\\不替换')
 assert.equal(text.excelFile,'/mnt/资料库/价格.xlsx')
 assert.equal(image.asset,'/mnt/资料库/徽标.png')
 assert.equal(b.params.excel_path,'/mnt/资料库/顺序.xlsx')
 assert.equal(b.params.overlay_layers[0].fontFamily,'Microsoft YaHei')
 assert.equal(b.params.overlay_layers[0].excelFile,'/mnt/资料库/标题.xlsx')
 assert.equal(b.params.overlay_layers[1].asset,'E:\\图层\\页脚.png')
 assert.equal(c.params.fields.title.excel_file,'/mnt/资料库/标签.xlsx')
})

test('同名前缀目录单独映射，缺失位置、相对目录和失效模板不能直接载入',()=>{
 const input=createNode('path',0,0),basic=createNode('basic_process',260,0)
 input.params.path=desktop+'-旧版\\素材'
 basic.output.options.mode='custom'
 basic.output.path='/srv/out'
 const entry=packTemplate(draft(input,basic),'图库',desktop)
 assert.equal(entry.folders.length,2)
 assert.throws(()=>unpackTemplate(entry,desktop,[]))
 assert.throws(()=>unpackTemplate(entry,desktop,['/data','相对目录']))
 const [src,out]=unpackTemplate(entry,desktop,['/data','\\\\存储\\成片']).nodes
 assert.equal(src.params.path,'/data')
 assert.equal(out.output.path,'\\\\存储\\成片')
 entry.flow.nodes[0].params.path=input.params.path
 assert.throws(()=>unpackTemplate(entry,desktop,['/data','/out']))
 input.params.path='相对目录'
 assert.throws(()=>packTemplate(draft(input),'图库',desktop))
})
