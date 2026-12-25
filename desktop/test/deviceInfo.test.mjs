import assert from 'node:assert/strict'
import {test} from 'node:test'
import {translate} from '../locale.mts'
import en from '../locales/en.json' with {type:'json'}
import zh from '../locales/zh-CN.json' with {type:'json'}
import {deviceLabels,deviceRows,deviceText} from '../renderer/domain/deviceInfo.ts'

const t=(source,params)=>translate(zh,source,params)
const english=(source,params)=>translate(en,source,params)
const intel={name:'Intel(R) UHD Graphics 610',driver_version:'31.0.101.2140',vram_mib:null}
const nvidia={name:'NVIDIA GeForce RTX 4060 Laptop GPU',driver_version:'32.0.16.1771',vram_mib:8188}
const machine={
 cpu_name:'Intel(R) Pentium(R) Gold G6400 CPU @ 4.00GHz',cpu_physical_cores:2,cpu_logical_cores:4,
 memory_total_mib:16165,os_name:'Windows',os_version:'10.0.19041',gpus:[intel]
}

test('设备信息按整段缩短，保留品牌、型号和系统报告的真实核心与线程数',()=>{
 const cpu='Intel Pentium G6400，2 核 4 线程'
 assert.deepEqual(deviceLabels(machine,t),[cpu+' · UHD 610',cpu,'设备信息'])
 const mixed={...machine,cpu_name:'Intel(R) Core(TM) i9-14900HX',cpu_physical_cores:24,cpu_logical_cores:32,gpus:[intel,nvidia]}
 assert.equal(deviceLabels(mixed,t)[0],'Intel Core i9-14900HX，24 核 32 线程 · RTX 4060 Laptop')
 assert.equal(deviceLabels(mixed,english)[1],'Intel Core i9-14900HX, 24 cores, 32 threads')
 assert.equal(deviceLabels({...machine,cpu_name:'AMD Ryzen 5 5600X 6-Core Processor',cpu_physical_cores:6,cpu_logical_cores:12},t)[1],
   'AMD Ryzen 5 5600X，6 核 12 线程')
})

test('读取不到物理核心时仍能提供线程数，不猜测配置或当前推理设备',()=>{
 const partial={...machine,cpu_physical_cores:null,gpus:[]}
 assert.deepEqual(deviceLabels(partial,t),['Intel Pentium G6400，4 线程','设备信息'])
 assert.deepEqual(deviceLabels(null,t),['设备信息'])
 const info=deviceText(deviceRows(null,null,english),'PixelFlow v2')
 assert.match(info,/No cutout model loaded/)
 assert.doesNotMatch(info,/CUDA|undefined|null|NaN|\p{Script=Han}/u)
})

test('设备复制保留完整型号和多张卡，实际设备由模型会话提供',()=>{
 const data={...machine,gpus:[intel,nvidia],path:'private_path',user:'private_name'}
 const text=device=>deviceText(deviceRows(data,{model:'ben3',device},t),'PixelFlow v2')
 const cpu=text('cpu')
 for(const value of ['PixelFlow v2',machine.cpu_name,'2 核 4 线程',intel.name,nvidia.name,nvidia.driver_version,'8.0 GiB','BEN3 · CPU'])
   assert.ok(cpu.includes(value),value)
 assert.doesNotMatch(cpu,/CUDA|private_/)
 assert.match(text('cuda'),/BEN3 · GPU \(CUDA\)/)
 const unloading=deviceRows(machine,{model:'ben3',device:'cuda'},t,'releasing')
 assert.match(deviceText(unloading,'PixelFlow v2'),/正在释放模型…/)
 assert.doesNotMatch(deviceText(unloading,'PixelFlow v2'),/CUDA/)
})
