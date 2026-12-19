import test from 'node:test'
import assert from 'node:assert/strict'
import {rowWindow} from '../renderer/domain/virtualRows.ts'
import {eventBatch} from '../main/event-batch.mts'
import {encodingSummary} from '../renderer/domain/encoding.ts'
import {translate} from '../locale.mts'
import english from '../locales/en.json' with {type:'json'}

test('虚拟网格跨列数、缩放和末尾不满行时保持滚动总高度',()=>{
 for(const length of [65,100,500,1000,5000,10000]){
   for(const columns of [1,3,5,11]){
     const stride=columns===1?84:197.5, gap=columns===1?0:7
     const total=Math.ceil(length/columns)*stride-gap
     for(const top of [0,328,total/2,total-600,total+1000]){
       const w=rowWindow(length,columns,stride,gap,top,600)
       assert.equal(w.start%columns,0)
       assert.ok(w.start>=0&&w.end<=length&&w.end>w.start)
       assert.ok(w.end-w.start<=columns*(Math.ceil(600/stride)+5))
       const h=Math.ceil((w.end-w.start)/columns)*stride-gap
       assert.equal(h+(w.before?w.before+gap:0)+(w.after?w.after+gap:0),total)
       if(top+600>=total)assert.equal(w.end,length)
     }
   }
 }
})

test('事件批量送达保留完整次序，终态及超时释放尾部',async()=>{
 const packets=[]
 const sender=eventBatch(rows=>packets.push(rows),8)
 for(let seq=1;seq<=205;seq++)sender.push({seq,type:seq===205?'finished':'processing'})
 assert.deepEqual(packets.map(rows=>rows.length),[100,100,5])
 assert.deepEqual(packets.flat().map(e=>e.seq),Array.from({length:205},(_,i)=>i+1))
 sender.push({type:'processing',seq:206})
 await new Promise(done=>setTimeout(done,30))
 assert.equal(packets.at(-1)[0].seq,206)
 sender.flush()
 assert.equal(packets.length,4)
})

test('试压显示原始字节、编码质量和达标状态',()=>{
 assert.match(encodingSummary({bytes:1025,quality:10,target_bytes:1024}),/1025 字节.*质量 10.*超过目标/)
 assert.match(encodingSummary({bytes:1024,target_bytes:1024}),/已满足目标/)
 assert.equal(encodingSummary(), '')
 const details={bytes:1025,quality:10,target_bytes:1024}
 assert.match(encodingSummary(details,(source,params)=>translate(english,source,params)),/1025 bytes.*Quality 10.*Over target/)
 assert.deepEqual(details,{bytes:1025,quality:10,target_bytes:1024})
})
