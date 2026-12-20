import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFavorites,flatten,folderList,keyOf,locate,moveFavorite,without,dissolve,visibleFavorites,restoreHiddenFavorites} from '../renderer/domain/favorites.ts'

const defaults=['basic_process','transparent_image']
const allowed=[...defaults,'format','compress','trim','matting','dpi','workflow']
const read=saved=>readFavorites(saved,allowed,defaults)
const group=(id,name,...tools)=>({id:'folder-'+id,name,tools})
const layout=()=>['basic_process',group(1,'导出','format','compress','dpi'),'transparent_image',group(2,'主体','trim','matting')]

test('单图筛选保留可用的混合组成员，保存排序时还原不可见项和仅批量分组',()=>{
 const visible=id=>allowed.includes(id)
 const initial=[group(1,'排版','img2doc','stitch'),'format',group(2,'常用','compress','sequence','dpi'),'phone',group(3,'空组')]
 const filtered=visibleFavorites(initial,visible)
 assert.deepEqual(filtered,['format',group(2,'常用','compress','dpi'),group(3,'空组')])
 assert.deepEqual(restoreHiddenFavorites(initial,filtered,visible),initial)
 const reordered=moveFavorite(filtered,'dpi','folder-2',0)
 const saved=restoreHiddenFavorites(initial,reordered,visible)
 assert.deepEqual(saved,[initial[0],'format',group(2,'常用','dpi','sequence','compress'),'phone',initial[4]])
 assert.deepEqual(visibleFavorites(saved,visible),reordered)
 assert.deepEqual(initial[2].tools,['compress','sequence','dpi'])
 const reset=restoreHiddenFavorites(saved,defaults,visible)
 assert.deepEqual(visibleFavorites(reset,visible),defaults)
 assert.deepEqual(folderList(reset),[initial[0],group(2,'常用','sequence')])
 assert.deepEqual(flatten(reset).filter(id=>!visible(id)),['img2doc','stitch','sequence','phone'])
})

test('调整常用工具后重新载入，保留顺序、分组和空组并过滤已移除的工具',()=>{
 const moved=moveFavorite(layout(),'matting','folder-1',1)
 const saved=JSON.parse(JSON.stringify(moved))
 assert.deepEqual(read(saved),moved)
 assert.deepEqual(readFavorites(saved,allowed.filter(id=>id!=='trim'),defaults),[
  'basic_process',group(1,'导出','format','matting','compress','dpi'),'transparent_image',group(2,'主体')
 ])
})

test('迁移旧列表时保留顺序与主动清空的状态，过滤失效入口和固定的工作流',()=>{
 assert.deepEqual(read(null),defaults)
 assert.notEqual(read(null),defaults)
 assert.deepEqual(read([]),[])
 assert.deepEqual(read(['compress',null,'workflow','missing',42,'format','compress',{}]),['compress','format'])
})

test('跨分组和顶层只保留第一次出现的工具，禁止嵌套，支持空分组',()=>{
 const items=read(['format',group(1,' 导出 ','format','compress','compress',group(9,'内层','trim'),'workflow',null),
  'compress',group(2,'主体','missing','compress','matting'),'matting',group(3,'空组')])
 assert.deepEqual(items,['format',group(1,'导出','compress'),group(2,'主体','matting'),group(3,'空组')])
 assert.deepEqual(flatten(items),['format','compress','matting'])
 assert.deepEqual(read(items),items)
})

test('损坏的组、重复名称或重复 ID 仅解散对应分组，保留其中有效工具的位置',()=>{
 const good=group(1,'常用','format')
 const saved=[good,group(1,'重复 ID','compress'),group(2,' 常用 ','dpi'),group(3,' ','trim'),
  group(4,'长'.repeat(31),'matting'),group('x','错误编号','basic_process'),{id:'folder-5',name:'缺失列表',tools:'format'}]
 assert.deepEqual(read(saved),[good,'compress','dpi','trim','matting','basic_process'])
})

test('组内前移和后移按最终位置计算，顶层可将整组与单工具交错排序',()=>{
 const src=layout()
 const back=moveFavorite(src,'format','folder-1',2)
 assert.deepEqual(back[1].tools,['compress','dpi','format'])
 assert.deepEqual(moveFavorite(back,'format','folder-1',0),src)
 const first=moveFavorite(src,'folder-2','',0)
 assert.deepEqual(first,[src[3],src[0],src[1],src[2]])
 const last=moveFavorite(first,'basic_process','',3)
 assert.deepEqual(last.map(keyOf),['folder-2','folder-1','transparent_image','basic_process'])
 assert.deepEqual(src,layout())
})

test('跨组移动、移出和移入顶层工具都只占一个位置，原配置保持不变',()=>{
 const src=layout()
 const moved=moveFavorite(src,'compress','folder-2',1)
 assert.deepEqual(folderList(moved),[group(1,'导出','format','dpi'),group(2,'主体','trim','compress','matting')])
 assert.deepEqual(locate(moved,'compress'),{parent:'folder-2',index:1,entry:'compress'})
 const top=moveFavorite(moved,'compress','',2)
 assert.deepEqual(top,[src[0],moved[1],'compress',src[2],src[3]])
 assert.deepEqual(moveFavorite(top,'compress','folder-1',1),src)
 assert.deepEqual(src,layout())
})

test('解散分组保留原地顺序，取消最后一个固定项仍保留空分组',()=>{
 const src=layout()
 const result=dissolve(src,'folder-1')
 assert.deepEqual(result,[src[0],'format','compress','dpi',src[2],src[3]])
 assert.deepEqual(flatten(result),flatten(src))
 assert.deepEqual(without(without(result,'trim'),'matting').at(-1),group(2,'主体'))
 assert.deepEqual(dissolve(src,'missing'),src)
 assert.deepEqual(src,layout())
})

test('忽略嵌套分组、自嵌套、无效目标和非法索引',()=>{
 const src=layout()
 for(const [key,parent,index] of [
  ['folder-1','folder-2',0],['folder-1','folder-1',1],['missing','',0],['format','missing',0],
  ['format','compress',1],['trim','',-1],['trim','',1.5],['trim','',NaN],['format','folder-1',0]
 ])assert.equal(moveFavorite(src,key,parent,index),src)
 assert.deepEqual(src,layout())
})
