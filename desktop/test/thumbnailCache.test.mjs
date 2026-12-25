import test from 'node:test'
import assert from 'node:assert/strict'
import {createThumbnailCache,thumbnailKey} from '../renderer/preview/thumbnails.ts'

function thumb(edge=440,expires=Date.now()+300000){
 return {data:{pixel_width:edge,pixel_height:edge,expires_at:expires},image:{}}
}

test('100 张图的宫格和列表往返复用各自已解码的缩略图',async()=>{
 const cache=createThumbnailCache()
 const rows=Array.from({length:100},(_,i)=>({id:String(i),name:i+'.jpg',dir:'H:/catalog',version:'a'}))
 let reads=0
 const read=(item,edge)=>cache.load(thumbnailKey(item,edge),async()=>{reads++;return thumb(edge)})
 const shown=[]
 for(const edge of [440,112]){
   for(const item of rows)shown.push({item,edge,value:await read(item,edge)})
 }
 for(const {item,edge,value} of shown.reverse())assert.equal((await read(item,edge)).image,value.image)
 assert.equal(reads,200)
})

test('原图版本、位置、尺寸与成片批次分别标识，刷新成片保留原图',async()=>{
 const cache=createThumbnailCache()
 const item={id:'a',name:'1.jpg',dir:'H:/a',version:'1'}
 const row={path:'H:/b/1.jpg',result:{session_id:'s',job_id:'j',output_version:'1'}}
 const source=thumbnailKey(item,440)
 const result=thumbnailKey(item,440,row)
 await cache.load(source,async()=>thumb())
 await cache.load(result,async()=>thumb())
 assert.equal(cache.find(thumbnailKey({...item,version:'2'},440)),undefined)
 assert.equal(cache.find(thumbnailKey({...item,dir:'H:/c'},440)),undefined)
 assert.equal(cache.find(thumbnailKey(item,112)),undefined)
 for(const key of ['session_id','job_id','output_version']){
   assert.equal(cache.find(thumbnailKey(item,440,{...row,result:{...row.result,[key]:'new'}})),undefined)
 }
 cache.clear('result')
 assert.ok(cache.find(source))
 assert.equal(cache.find(result),undefined)
 cache.clear('source')
 assert.equal(cache.find(source),undefined)
})

test('按最近查看顺序和像素数淘汰，不复用即将过期的图片',async()=>{
 const cache=createThumbnailCache(2,100)
 const small=async()=>thumb(5)
 await cache.load('a',small)
 await cache.load('b',small)
 assert.ok(cache.find('a'))
 await cache.load('c',small)
 assert.equal(cache.find('b'),undefined)
 assert.ok(cache.find('a'))
 await cache.load('large',async()=>thumb(10))
 assert.equal(cache.find('a'),undefined)
 assert.equal(cache.find('c'),undefined)
 assert.ok(cache.find('large'))
 await cache.load('old',async()=>thumb(4,Date.now()+3000))
 assert.equal(cache.find('old'),undefined)
})

test('合并在途读取，刷新后迟到的响应不能覆盖新图，错误可重试',async()=>{
 const cache=createThumbnailCache()
 const old=Promise.withResolvers(),current=Promise.withResolvers()
 const unexpected=()=>assert.fail('重复读取')
 const first=cache.load('result:1',()=>old.promise)
 assert.equal(cache.load('result:1',unexpected),first)
 cache.clear('result')
 const second=cache.load('result:1',()=>current.promise)
 old.resolve(thumb())
 assert.equal(await first,undefined)
 assert.equal(cache.load('result:1',unexpected),second)
 current.resolve(thumb())
 assert.equal(await second,cache.find('result:1'))
 await assert.rejects(cache.load('failed',async()=>{throw Error('读取失败')}),/读取失败/)
 assert.ok(await cache.load('failed',async()=>thumb()))
})
