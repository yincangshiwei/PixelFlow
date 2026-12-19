import test from 'node:test'
import assert from 'node:assert/strict'
import {newLayer} from '../renderer/domain/layers.ts'
import {direction,gridStep,placement,subjectShift} from '../renderer/preview/placement.ts'

const canvas={width:600,height:360}
const box={width:288,height:21,left:156,top:303,inkX:0,inkY:0}

test('锚定从实际可见位置移动，越界不累积偏移，反向立即生效',()=>{
 const l=newLayer('text')
 const initial=placement(l,box,canvas)
 assert.deepEqual(initial.project(),{left:156,top:303})
 const target=initial.move(900,80)
 assert.deepEqual(target,{x:120,y:0})
 assert.deepEqual(initial.follow(900,80),{left:276,top:303})
 assert.deepEqual(initial.follow(.25,-.125),{left:156.25,top:302.875})
 assert.deepEqual(initial.move(.25,-.125),{x:0,y:0})
 assert.equal(l.offsetX,0)
 initial.apply(target)
 l.offsetY=500 // 老预设在较小工作副本上已被限制在画布边缘。
 assert.deepEqual(placement(l,box,canvas).move(-1,-1),{x:119,y:-1})
 l.keepInside=false
 assert.deepEqual(placement(l,box,canvas).move(-30,50),{x:90,y:550})
})
test('奇数宽的居中框与引擎取偶数一致，旧百分比逐像素移动',()=>{
 const l={...newLayer('text'),margin:0}
 const odd={...box,width:51}
 const size={width:200,height:80}
 assert.equal(placement(l,odd,size).project().left,74)
 Object.assign(l,{layoutMode:'percent',x:50,y:50})
 for(let i=1;i<=30;i++){
  const m=placement(l,odd,size)
  m.apply(m.move(1,0))
  assert.equal(placement(l,odd,size).project().left,74+i)
  assert.equal(l.y,50)
 }
})
test('自由坐标保留字形偏移与绘制原点，按画布而非宿主窗口限制',()=>{
 const l={...newLayer('text'),layoutMode:'free',naturalText:true,x:10,y:14}
 const rect={...box,inkX:-2,inkY:6}
 const m=placement(l,rect,canvas)
 assert.deepEqual(m.project(),{left:8,top:20})
 assert.deepEqual(m.move(-30,10),{x:2,y:24})
 assert.deepEqual(m.move(1e5,1e5),{x:314,y:333})
 l.keepInside=false
 assert.deepEqual(placement(l,rect,canvas).move(-30,10),{x:0,y:24})
})
test('页面偏移按厘米保留两位小数，微调与十倍步长均可连续累积',()=>{
 const l=newLayer('image',true)
 const page={width:1980,height:1140}
 const m=placement(l,box,page,33)
 assert.deepEqual(m.move(60,30),{x:1,y:.5})
 for(let i=0;i<10;i++){
  const next=placement(l,box,page,33)
  next.apply(next.move(next.step,10*next.step))
 }
 assert.equal(l.offsetX,.1)
 assert.equal(l.offsetY,1)
 assert.deepEqual(placement(l,box,page,33).project(),{left:36,top:90})
})
test('九宫格方向键不绕行，主体投影使用实际预留框、裁边和居中取整',()=>{
 assert.equal(direction('PageDown'),undefined)
 assert.equal(gridStep(2,direction('ArrowRight')),2)
 assert.equal(gridStep(3,direction('ArrowLeft')),3)
 assert.equal(gridStep(7,direction('ArrowUp')),4)
 assert.equal(gridStep(0,direction('ArrowDown')),3)
 const details={available_box:[5,10,298,200],layout_display_size:[100,91],paste_pos:[5,10]}
 assert.deepEqual(subjectShift(details,'center'),{x:96,y:49})
 assert.deepEqual(subjectShift(details,'bottom_right'),{x:193,y:99})
 assert.equal(subjectShift(details,'top_left'),undefined)
 assert.equal(subjectShift({},'top_left'),undefined)
})
