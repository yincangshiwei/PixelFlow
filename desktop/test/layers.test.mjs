import {test} from 'node:test'
import assert from 'node:assert/strict'
import {newLayer,positionLayer} from '../renderer/domain/layers.ts'
import {createNode,parseFlow} from '../renderer/domain/workflow.ts'

test('v1 和 v2 的图层补全新增选项，未知参数仍被拒绝',()=>{
 for(const version of [1,2])for(const kind of ['image_overlay','img2doc']){
  const node=createNode(kind,20,60)
  if(version===1)delete node.output
  const field=kind==='image_overlay'?'elements':'overlay_layers'
  const {naturalText,limitHeight,...old}=newLayer('text',kind==='img2doc')
  node.params[field].push(old)
  const original={version,name:'旧版图层',nodes:[node],edges:[]}
  const saved=parseFlow(original)
  assert.equal(saved.version,2)
  assert.deepEqual(saved.nodes[0].params[field][0],{...old,naturalText:false,limitHeight:false})
  assert.deepEqual(parseFlow(saved),saved)
  assert.equal('naturalText' in old,false)
  old.unexpected='unknown'
  assert.throws(()=>parseFlow(original),/结构无效/)
 }
})

test('锚定等比图片的旧高度上限、自由文字原字号与换行缩字',()=>{
 const icon={...newLayer('image'),limitHeight:true,width:76,height:32,margin:2,anchor:'middle_right'}
 const box=positionLayer(icon,240,128,false,{w:20,h:80})
 assert.deepEqual([box.width,box.height,box.left,box.top],[8,32,230,48])
 const text={...newLayer('text'),size:36,layoutMode:'free',naturalText:true,boxWidth:10,
             boxHeight:40,autoWrap:true,x:20,y:16}
 assert.equal(positionLayer(text,400,240,false,undefined,6).font,36)
 text.naturalText=false
 assert.ok(positionLayer(text,400,240,false,undefined,6).font<36)
 text.autoShrink=false
 assert.equal(positionLayer(text,400,240,false,undefined,6).font,36)
})
