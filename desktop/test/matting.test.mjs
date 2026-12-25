import {test} from 'node:test'
import assert from 'node:assert/strict'
import {defaults} from '../renderer/domain/catalog.ts'
import {mattingSummary,setMattingModel,smartMattingNote} from '../renderer/domain/matting.ts'
import {createNode,parseFlow} from '../renderer/domain/workflow.ts'
import {packTemplate,unpackTemplate} from '../renderer/domain/workflowTemplate.ts'

const draft=node=>({version:2,name:'相框',nodes:[node],edges:[]})

test('新草稿和节点默认开启智能增强，保留原有 AI 开关和旧工作流效果',()=>{
 const p=defaults().transparent_image
 assert.equal(p.ben3_hypothesis,'auto')
 assert.equal(p.enable_matting,false)
 assert.equal(p.matting_smart,true)
 assert.equal(p.matting_protect_interior,false)
 const node=createNode('transparent_image',0,0)
 assert.equal(node.params.enable_matting,true)
 assert.equal(node.params.matting_smart,true)
 assert.deepEqual(parseFlow(draft(node)).nodes[0].params,node.params)
 const before={...node.params,matting_smart:false}
 node.params.matting_smart=false
 assert.deepEqual(parseFlow(draft(node)).nodes[0].params,before)
 delete node.params.ben3_hypothesis
 delete node.params.matting_smart
 delete node.params.matting_protect_interior
 assert.deepEqual(parseFlow(draft(node)).nodes[0].params,before)
 delete node.output
 delete node.params.jpg_background
 assert.deepEqual(parseFlow({...draft(node),version:1}).nodes[0].params,before)
 assert.ok(!Object.hasOwn(node.params,'ben3_hypothesis'))
})

test('工作流模板保留候选编号和内部保护，拒绝越界、类型错误及未知字段',()=>{
 const node=createNode('transparent_image',0,0)
 node.params.matting_smart=true
 node.params.matting_protect_interior=true
 for(const value of ['auto','0','1','2']){
   node.params.ben3_hypothesis=value
   const entry=packTemplate(draft(node),'商品图','/desktop')
   assert.deepEqual(unpackTemplate(entry,'/desktop',[]).nodes[0].params,node.params)
 }
 for(const value of [0,true,null,'','3','AUTO']){
   node.params.ben3_hypothesis=value
   assert.throws(()=>parseFlow(draft(node)),/ben3_hypothesis/)
 }
 node.params.ben3_hypothesis='auto'
 node.params.matting_smart='false'
 assert.throws(()=>parseFlow(draft(node)),/matting_smart/)
 node.params.matting_smart=false
 node.params.matting_protect_interior='false'
 assert.throws(()=>parseFlow(draft(node)),/matting_protect_interior/)
 node.params.matting_protect_interior=false
 node.params.unknown=true
 assert.throws(()=>parseFlow(draft(node)),/结构无效/)
})

test('切换模型保留共用开关，任务摘要仅列出已生效的选项',()=>{
 const p=defaults().transparent_image
 Object.assign(p,{ben3_hypothesis:'0',matting_protect_interior:true})
 assert.equal(mattingSummary(p),'')
 p.enable_matting=true
 assert.equal(mattingSummary(p),'BEN3 候选 0 智能增强 保留内部')
 p.matting_smart=false
 assert.equal(mattingSummary(p),'BEN3 候选 0 保留内部')
 setMattingModel(p,'ben2')
 assert.equal(p.matting_smart,false)
 p.matting_smart=true
 assert.equal(p.ben3_hypothesis,'auto')
 p.matting_refine=true
 assert.equal(mattingSummary(p),'BEN2 精炼 智能增强 保留内部')
 setMattingModel(p,'rmbg2')
 assert.equal(p.matting_refine,false)
 p.matting_protect_interior=false
 assert.equal(mattingSummary(p),'RMBG2 智能增强')
 setMattingModel(p,'ben3')
 p.matting_smart=false
 assert.equal(mattingSummary(p),'BEN3')
})

test('旧相框模板不自动开启智能增强，逐图说明只来自当前有效结果',()=>{
 const node=createNode('transparent_image',0,0)
 Object.assign(node.params,{ben3_hypothesis:'2',matting_protect_interior:true})
 delete node.params.matting_smart
 const entry=packTemplate(draft(node),'旧模板','/desktop')
 const options=unpackTemplate(entry,'/desktop',[]).nodes[0].params
 assert.deepEqual(options,{...node.params,matting_smart:false})
 assert.equal(smartMattingNote({matting_smart_note:'  主体贴边，请复核  '}),'主体贴边，请复核')
 assert.equal(smartMattingNote({matting_smart_note:true}),'')
 assert.equal(smartMattingNote(),'')
})

test('抠图摘要按当前显示语言格式化，原始参数和默认摘要保持不变',()=>{
 const p=defaults().transparent_image
 Object.assign(p,{enable_matting:true,ben3_hypothesis:'2',matting_smart:true,matting_protect_interior:true})
 const before=structuredClone(p)
 const messages={'候选 {0}':'Mask {0}','智能增强':'Smart enhancement','保留内部':'Preserve interior'}
 const english=(source,params=[])=> (messages[source]??source).replace(/\{(\d+)\}/g,(_,index)=>String(params[Number(index)]))
 assert.equal(mattingSummary(p,english),'BEN3 Mask 2 Smart enhancement Preserve interior')
 assert.equal(mattingSummary(p),'BEN3 候选 2 智能增强 保留内部')
 assert.deepEqual(p,before)
})
