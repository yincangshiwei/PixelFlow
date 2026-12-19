import {test} from 'node:test'
import assert from 'node:assert/strict'
import {fitImage,zoomAt,clampPosition} from '../renderer/preview/viewTransform.mts'

test('独立看图按窗口完整居中，适配横图与竖图',()=>{
  assert.deepEqual(fitImage(2400,1200,900,700),{scale:.375,x:0,y:125})
  assert.deepEqual(fitImage(600,1200,900,700),{scale:700/1200,x:275,y:0})
})

test('滚轮缩放保持指针下像素不动，连滚有上下限',()=>{
  const fit=fitImage(2000,1000,900,600)
  const zoom=zoomAt(fit,fit.scale,270,150,1.7)
  assert.ok(Math.abs((270-zoom.x)/zoom.scale-(270-fit.x)/fit.scale)<1e-8)
  assert.ok(Math.abs((150-zoom.y)/zoom.scale-(150-fit.y)/fit.scale)<1e-8)
  assert.equal(zoomAt(zoom,fit.scale,1,1,1e10).scale,16)
  assert.equal(zoomAt(zoom,fit.scale,1,1,1e-10).scale,fit.scale/4)
})

test('看图拖动过界仍留可抓取部分，未越界不校正坐标',()=>{
  const view={scale:2,x:50,y:-10}
  assert.deepEqual(clampPosition(view,500,200,900,300),view)
  assert.deepEqual(clampPosition({...view,x:-5000,y:5000},500,200,900,300),
    {scale:2,x:-976,y:276})
})
