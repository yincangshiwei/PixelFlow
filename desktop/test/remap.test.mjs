import {test} from 'node:test'
import assert from 'node:assert/strict'
import {locations,remap} from '../renderer/domain/workflowRemap.ts'
import {orderedIds} from '../renderer/domain/scheduler.ts'
const flow=(...paths)=>({version:2,name:'跨系统路径',edges:[],nodes:paths.map((path,i)=>({
  id:String(i+1),kind:'path',params:{path},output:{path:'',enabled:false,name:''}
}))})
const paths=result=>result.flow.nodes.map(n=>n.params.path)
test('目录重映射区分同名前缀并保留源配置',()=>{
 const input=flow('/mnt/素材/产品','/mnt/素材二','/mnt/素材','/Mnt/素材/a')
 const next=remap(input,'/mnt/素材/','D:\\生产')
 assert.deepEqual(paths(next),['D:\\生产\\产品','/mnt/素材二','D:\\生产','/Mnt/素材/a'])
 assert.equal(next.changes.length,2)
 assert.equal(input.nodes[0].params.path,'/mnt/素材/产品')
 assert.throws(()=>remap(input,'/mnt','../tmp'))
 assert.throws(()=>remap(input,'/mnt','C:\\work\\..\\temp'))
})
test('分开处理 Windows 盘符、共享目录和 POSIX 根路径',()=>{
 const src=flow('D:\\','d:/Raw/中文','\\\\NAS\\库\\花','/a/b')
 assert.deepEqual(paths(remap(src,'d:\\','/Volumes/图')) ,['/Volumes/图','/Volumes/图/Raw/中文','\\\\NAS\\库\\花','/a/b'])
 assert.equal(paths(remap(src,'\\\\nas\\库','/images'))[2],'/images/花')
 assert.deepEqual(paths(remap(src,'/','D:\\')),['D:\\','d:/Raw/中文','\\\\NAS\\库\\花','D:\\a\\b'])
})
test('图层、字体和表格按同一目录重映射，文字内容不变',()=>{
 const obj=flow('/work')
 obj.nodes.push({kind:'img2doc',output:{path:'/work/dest'},params:{excel_path:'/work/data.xlsx',overlay_layers:[
  {fontFamily:'Arial',content:'/work/保留文字',excelFile:'/work/data.xlsx',asset:'/work/a.png'},
  {fontFamily:'/work/font.ttf'}
 ]}})
 const result=remap(obj,'/work','/tmp/工作')
 assert.deepEqual(locations(result.flow),['/tmp/工作','/tmp/工作/dest'])
 assert.equal(result.changes.length,6)
 assert.equal(result.flow.nodes[1].params.overlay_layers[0].content,'/work/保留文字')
})
test('只保留排序与图校验，多条端口依赖去重且拒绝断边、循环',()=>{
 const e={from:'a',to:'b'}
 assert.deepEqual(orderedIds(['c','b','a'],[e,e,{from:'b',to:'c'}]),['a','b','c'])
 assert.throws(()=>orderedIds(['a'],[e]))
 assert.throws(()=>orderedIds(['a','b'],[e,{from:'b',to:'a'}]))
})
