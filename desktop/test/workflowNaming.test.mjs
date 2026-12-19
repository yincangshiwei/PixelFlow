import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {translate,validatePack} from '../locale.mts'
import {createNode,parseFlow,renameLock,usesBatchNames,validateFlow,collectFlowErrors,formatFlowError,connectionError} from '../renderer/domain/workflow.ts'

const english=JSON.parse(readFileSync(new URL('../locales/en.json',import.meta.url),'utf8'))
const en=(source,params)=>translate(english,source,params)
function localized(messages){
 const pack=validatePack({schemaVersion:1,locale:'fr',name:'Français',messages},'fr.json')
 return (source,params)=>translate(pack,source,params)
}

test('同一条工作流错误可以切换语言和重排节点、端口、原因',()=>{
 const graph={version:2,name:'A',nodes:[createNode('basic_process',0,0)],edges:[]}
 const [issue]=collectFlowErrors(graph)
 assert.equal(formatFlowError(issue,en),'Node 1 (Basic processing) · Missing input “Images / folders”')
 const fr=localized({'第 {0} 个节点「{1}」{2}':'{2} ({1} n° {0})','基础处理':'Traitement',
  '缺少输入「{0}」':'Entrée manquante « {0} »','图片 / 目录':'Images / dossiers'})
 assert.equal(formatFlowError(issue,fr),'Entrée manquante « Images / dossiers » (Traitement n° 1)')
 assert.equal(formatFlowError(issue),'第 1 个节点「基础处理」缺少输入「图片 / 目录」')
})

test('解析和规划保留原始参数键，并翻译结构标签和错误原因',()=>{
 const doc=createNode('img2doc',0,0)
 const graph={version:2,name:'A',nodes:[doc],edges:[]}
 doc.params.uniform_ratio_mode='invalid'
 const [issue]=collectFlowErrors(graph)
 assert.equal(formatFlowError(issue,en),'Unsupported option for parameter “uniform_ratio_mode”.')
 assert.throws(()=>parseFlow(graph),/参数「uniform_ratio_mode」选项不受支持/)
 const fr=localized({'参数「{0}」选项不受支持':'Option incorrecte pour {0}',uniform_ratio_mode:'nom traduit'})
 assert.throws(()=>parseFlow(graph,fr),/Option incorrecte pour uniform_ratio_mode/)
 delete doc.params.uniform_ratio_mode
 assert.throws(()=>parseFlow(graph,en),/Invalid structure for parameter “Node settings”/)
 assert.throws(()=>parseFlow({},en),/Invalid structure for Workflow/)
 assert.throws(()=>parseFlow({...graph,nodes:Array(129)},en),/At most 128 nodes/)
})

test('连线时和读入时都只翻译一次端口类型错误',()=>{
 const {flow}=sample()
 const edge={...flow.edges.pop(),input:'path'}
 const fr=localized({'输出目录':'dossier','类型不匹配，此端口需要{0}':'Type requis {0}','Type requis dossier':'incorrect'})
 assert.equal(connectionError(flow,edge,fr),'Type requis dossier')
 assert.equal(connectionError(flow,edge),'类型不匹配，此端口需要输出目录')
 flow.edges.push(edge)
 assert.equal(formatFlowError(collectFlowErrors(flow)[0],fr),'Type requis dossier')
 assert.throws(()=>parseFlow(flow,en),/Type mismatch. This port requires Output folder/)
})

function sample(){
 const source=createNode('source',0,0),basic=createNode('basic_process',250,0)
 const flow={version:2,name:'商品图',nodes:[source,basic],
  edges:[{from:source.id,to:basic.id,port:'result',input:'images'}]}
 return {flow,basic}
}

test('独立输出的批量重命名优先，关闭后恢复节点文件名校验',()=>{
 const {flow,basic}=sample()
 basic.output.name=''
 assert.ok(validateFlow(flow).some(e=>e.includes('输出名称')))
 Object.assign(basic.params,{enable_rename:true,prefix:'SKU',start_index:27,digits:4})
 assert.equal(usesBatchNames(flow,basic),true)
 assert.deepEqual(validateFlow(flow),[])
 assert.deepEqual(parseFlow(flow).nodes[1].params,basic.params)
 basic.params.prefix='../bad'
 assert.ok(validateFlow(flow).some(e=>e.includes('前缀')))
 basic.params.enable_rename=false
 assert.equal(usesBatchNames(flow,basic),false)
 assert.ok(validateFlow(flow).some(e=>e.includes('输出名称')))
})

test('覆盖和仅传递模式停用重命名，保留原有参数供切回后使用',()=>{
 const {flow,basic}=sample()
 Object.assign(basic.params,{enable_rename:true,prefix:'../bad'})
 basic.output.options.mode='overwrite'
 assert.match(renameLock(flow,basic),/覆盖/)
 assert.equal(usesBatchNames(flow,basic),false)
 assert.deepEqual(validateFlow(flow),[])
 basic.output.enabled=false
 assert.match(renameLock(flow,basic),/仅传递/)
 assert.equal(usesBatchNames(flow,basic),false)
 basic.output.enabled=true
 basic.output.options.mode='desktop'
 basic.output.options.routing='replace'
 assert.equal(usesBatchNames(flow,basic),false)
 basic.output.options.routing='auto'
 assert.equal(usesBatchNames(flow,basic),true)
 assert.equal(basic.params.prefix,'../bad')
})
