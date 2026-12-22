import {test} from 'node:test'
import assert from 'node:assert/strict'
import {defaults} from '../renderer/domain/catalog.ts'
import {upscale} from '../renderer/domain/layout.ts'
import {imageSrLimit,imageSrResources} from '../renderer/domain/imageSr.ts'
import {createNode,parseFlow} from '../renderer/domain/workflow.ts'
import {translate} from '../locale.mts'
import en from '../locales/en.json' with {type:'json'}

test('旧版 DLSS 数据保留原引擎和参数，ImageSR 需要有效的独立设置',()=>{
 for(const version of [1,2]){
   const node=createNode('upscale',0,0)
   if(version===1)delete node.output
   const data={version,name:'放大',nodes:[node],edges:[]}
   const {engines}=node.params
   delete engines.imagesr
   delete engines.dlss5.warmup_frames
   engines.dlss5.protect_alpha=true
   const loaded=parseFlow(data)
   const params=loaded.nodes[0].params
   assert.equal(params.engine,'dlss5')
   assert.equal(params.engines.dlss5.protect_alpha,true)
   assert.equal(params.engines.dlss5.warmup_frames,0)
   assert.deepEqual(params.engines.imagesr,{factor:'2',creativity:2})
   assert.equal(engines.imagesr,undefined)
   node.params.engine='imagesr'
   assert.throws(()=>parseFlow(data),/结构无效/)
   for(const choice of [{factor:'3'},{factor:2},{creativity:9},{creativity:-1},{creativity:1.5},{unknown:true}]){
     engines.imagesr={factor:'4',creativity:8,...choice}
     assert.throws(()=>parseFlow(data))
   }
   for(const factor of ['1','2','4']){
     engines.imagesr={factor,creativity:0}
     assert.deepEqual(parseFlow(data).nodes[0].params.engines.imagesr,engines.imagesr)
   }
 }
})

test('ImageSR 保留请求尺寸，方图和竖图不受 DLSS 的长短边限制',()=>{
 const settings=defaults().upscale
 assert.equal(settings.engine,'dlss5')
 assert.equal(upscale({w:320,h:200},settings).w,640)
 assert.equal(upscale({w:3000,h:3000},settings).h,4320)
 settings.engine='imagesr'
 for(const factor of [1,2,4]){
   settings.engines.imagesr.factor=String(factor)
   for(const [w,h,over] of [[6000,6000,false],[7680,4320,false],[7684,128,false],[720,7684,false],[12000,12000,true]]){
     const result=upscale({w:w/factor,h:h/factor},settings)
     assert.deepEqual([result.w,result.h,result.overLimit],[w,h,over])
   }
 }
})

test('ImageSR 分别检查像素安全上限和目标格式的单边限制',()=>{
 const settings=defaults().upscale
 settings.engine='imagesr'
 settings.engines.imagesr.factor='1'
 const t=(key,args)=>translate(en,key,args)
 for(const [format,edge] of [['webp',16383],['jpg',65500]]){
   settings.output_format=format
   assert.equal(upscale({w:edge,h:100},settings).overLimit,false)
   const result=upscale({w:100,h:edge+1},settings)
   assert.equal(result.overLimit,true)
   assert.match(imageSrLimit(result.sr,format,t),new RegExp(edge+' pixels per side'))
 }
 settings.output_format='png'
 assert.equal(upscale({w:65501,h:100},settings).overLimit,false)
 assert.equal(upscale({w:89478485,h:1},settings).overLimit,false)
 const result=upscale({w:89478486,h:1},settings)
 assert.equal(result.overLimit,true)
 assert.match(imageSrLimit(result.sr,'png',t),/89478485 pixels/)
})

test('ImageSR 估算计入窄边补齐、内存预留和常规显存。缺读数或纯 CPU 不触发显存提示',()=>{
 const settings=defaults().upscale
 settings.engine='imagesr'
 const MiB=1024**2
 const {sr}=upscale({w:3000,h:3000},settings)
 assert.equal(sr.memory,40*3000**2+64*6000**2)
 assert.equal(sr.vram,3584*MiB+32*(6000**2-1024**2))
 const narrow=upscale({w:32,h:6000},settings).sr
 assert.equal(narrow.memory,40*32*6000+64*1024*12000)
 assert.equal(narrow.vram,3584*MiB+32*(1024*12000-1024**2))
 const snapshot={memory:{total:sr.memory+512*MiB,used:0},gpu:{total:sr.vram,used:0}}
 const enough=imageSrResources(sr,snapshot,true)
 assert.equal(enough.lowMemory,false)
 assert.equal(enough.lowVram,false)
 snapshot.memory.used=snapshot.gpu.used=1
 const low=imageSrResources(sr,snapshot,true)
 assert.equal(low.lowMemory,true)
 assert.equal(low.lowVram,true)
 assert.equal(imageSrResources(sr,snapshot,false).lowVram,false)
 for(const unavailable of [undefined,{memory:null,gpu:null},{memory:{used:3,total:1},gpu:{used:0,total:0}}]){
   assert.deepEqual(imageSrResources(sr,unavailable,true),{ram:undefined,vram:undefined,unknownLarge:false,lowMemory:false,lowVram:false})
   assert.equal(imageSrResources(upscale({w:50000,h:50},settings).sr,unavailable,false).unknownLarge,true)
 }
})
