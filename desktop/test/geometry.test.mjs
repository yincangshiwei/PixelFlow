import assert from 'node:assert/strict'
import test from 'node:test'
import {defaultGeometry,dragCrop,fitCrop} from '../renderer/domain/geometry.ts'
import {defaults} from '../renderer/domain/catalog.ts'

const size={w:501,h:332},box={x:11,y:32,w:290,h:150},start={x:0,y:0}
const drag=(handle,x,y)=>dragCrop(box,size,handle,start,{x,y})

test('基础处理默认不改方向、不裁剪、不缩放，旧草稿补齐的初值互不影响',()=>{
  const a=defaults().basic_process,b=defaults().basic_process
  assert.deepEqual(a.geometry,defaultGeometry())
  assert.equal(a.geometry.enable_rotate||a.geometry.enable_crop||a.geometry.enable_resize,false)
  assert.equal(a.geometry.no_upscale,true)
  a.geometry.enable_crop=true
  a.sizes.push({resize_mode:'height',resize_w:80,resize_h:55})
  assert.equal(b.geometry.enable_crop,false)
  assert.deepEqual(b.sizes,[])
})
test('拖动整框不改变尺寸，超出边缘时保留原画面内的完整矩形',()=>{
  assert.deepEqual(drag('move',-110,999),{...box,x:0,y:182})
  assert.deepEqual(drag('move',999,-999),{...box,x:211,y:0})
  assert.deepEqual(drag('move',1.3,-4.8),{...box,x:12,y:27})
})
test('向各方向画框与手工改值均按边界截断，最小保留 1 像素',()=>{
  assert.deepEqual(dragCrop(box,size,'draw',{x:450,y:222},{x:20,y:22}),{x:20,y:22,w:430,h:200})
  assert.deepEqual(drag('draw',700,400),{...start,...size})
  assert.deepEqual(drag('draw',0,0),{...start,w:1,h:1})
  assert.deepEqual(fitCrop({x:500,y:0,w:90,h:900},size),{x:500,y:0,w:1,h:332})
  assert.deepEqual(fitCrop({x:-5,y:332,w:0,h:1},size),{x:0,y:331,w:1,h:1})
})
test('拖边和角保留对边位置，越界或跨越对角线仍有有效像素',()=>{
  assert.deepEqual(drag('nw',5,10),{x:16,y:42,w:285,h:140})
  assert.deepEqual(drag('sw',-999,999),{x:0,y:32,w:301,h:300})
  assert.deepEqual(drag('ne',999,-999),{x:11,y:0,w:490,h:182})
  assert.deepEqual(drag('se',-999,-999),{x:11,y:32,w:1,h:1})
  for(const handle of ['n','s','w','e','nw','sw','ne','se','move','draw']){
    for(const dx of [-1000,0,1000])for(const dy of [-1000,0,1000]){
      const next=drag(handle,dx,dy)
      assert.deepEqual(fitCrop(next,size),next)
    }
  }
})
