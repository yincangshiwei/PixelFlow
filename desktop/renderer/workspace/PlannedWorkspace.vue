<script setup lang="ts">
import {computed} from 'vue'
import {ArrowRight,FolderOpen,Info,LayoutGrid,SlidersHorizontal,UserRound} from '@lucide/vue'
import {dim} from '../domain/catalog'
import PlannedCamera,{samples} from './PlannedCamera.vue'
import {items} from './materials'
import PlannedCanvas from './PlannedCanvas.vue'
import type {Tool} from './tools'

const props=defineProps<{tool:Tool,collapsed:boolean}>()
defineEmits<{browse:[]}>()
const id=computed(()=>props.tool.id)
const number=(n:number)=>String(n+1).padStart(2,'0')
const fileHeadings:Record<string,string[]>={
 rename:['原文件名','新文件名','检查结果'],
 archive:['原文件名','归档目录','归档规则'],
 info:['文件名','像素尺寸','文件格式'],
 privacy:['文件名','计划清除','计划保留'],
 classify:['文件名','建议分类','处理方式'],
 faces:['文件名','人物分组','匹配情况']
}
function fileFields(i:number){
 const it=samples[i]
 switch(id.value){
  case 'archive':return ['照片 / '+(it.w===it.h?'方图':'横图'),'按宽高比']
  case 'info':return [dim(it.w,it.h),'PNG']
  case 'privacy':return ['定位、拍摄设备','版权']
  case 'classify':return ['电子产品 / 相机','待确认']
  case 'faces':return ['人物 '+number(Math.floor(i/3)),i%3===0?'待确认':'同一组']
  case 'rename':return ['相机系列_'+number(i)+'.png',i===3?'目标已存在':'可用']
  default:return [dim(it.w,it.h),'示例']
 }
}
const comparisons:Record<string,string[]>={
 dedupe:['相似组','建议保留','同图缩小版','压缩副本'],
 check:['规格检查','符合规格','尺寸偏小','体积超限'],
 culling:['连拍组','建议保留','轻微模糊','曝光偏低'],
 ocr:['文字区域','产品编号','批次编号','颜色编号'],
 redact:['隐私区域','电话','地址','姓名']
}
const labels=computed(()=>comparisons[id.value]??['示例组','素材一','素材二','素材三'])
const flowSteps:Record<string,string[]>={
 condition:['图片尺寸','大图压缩 / 小图保留'],
 filter:['当前素材','仅透明图片'],
 group:['当前素材','按目录分组输出'],
 autoArchive:['处理结果','按年月保存'],
 watch:['指定目录','新图片进入工作流'],
 report:['运行结果','批次报告']
}
const route=computed(()=>flowSteps[id.value]??['输入','输出'])
</script>
<template>
<main class="planned" :class="{collapsed}" :aria-label="(tool.name+$t('布局预览'))">
 <PlannedCamera/>
 <section class="demo">
  <div class="panel-head">
   <h2><component :is="tool.icon"/>{{$t(tool.name)}}<span class="flag">{{ $t("待开发") }}</span></h2>
   <small>{{ $t("{0}　/　布局示例", [tool.group]) }}</small>
  </div>
  <div v-if="tool.layout==='files'" class="file-example">
   <table>
    <thead><tr><th>{{ $t("序号") }}</th><th v-for="heading in fileHeadings[id]??['文件名','像素尺寸','状态']" :key="heading">{{$t(heading)}}</th></tr></thead>
    <tbody>
     <tr v-for="(file,i) in samples" :key="file.id">
      <td>{{number(i)}}</td>
      <td><div v-if="id==='faces'" class="row"><UserRound/>{{ $t("合影_{0}.jpg", [number(i)]) }}</div>
       <div v-else class="row"><PlannedCamera :item="file"/>{{file.name}}</div></td>
      <td v-for="(value,j) in fileFields(i)" :key="j" :class="{warning:value==='目标已存在'}">{{$t(value)}}</td>
     </tr>
    </tbody>
   </table>
  </div>
  <div v-else-if="tool.layout==='inspect'" class="groups">
   <section v-for="i in 2" :key="i">
    <h2>{{$t(labels[0])}} {{number(i-1)}}<small v-if="id==='dedupe'">{{ $t("相似度 {0}%", [i===1?99:96]) }}</small></h2>
    <div class="examples">
     <div v-for="(label,j) in labels.slice(1)" :key="label">
      <div class="photo">
       <PlannedCamera :item="samples[i-1]" :style="{filter:id==='culling'?['none','blur(1.6px)','brightness(.55)'][j]:'none'}"/>
       <span v-if="id==='ocr'">{{['PF','LOT','RGB'][j]}}-{{i}}0{{j}}</span>
       <span v-if="id==='redact'" class="mask"></span>
      </div>
      <div class="caption"><b>{{$t(label)}}</b><small>{{['3000 × 3000','960 × 960','1200 × 1200'][j]}}</small></div>
     </div>
    </div>
   </section>
  </div>
  <div v-else-if="tool.layout==='flow'" class="route">
   <span><FolderOpen/>{{$t(route[0])}}</span><ArrowRight/>
   <span class="planned-node"><component :is="tool.icon"/>{{$t(tool.name)}}</span><ArrowRight/>
   <span>{{$t(route[1])}}</span>
  </div>
  <PlannedCanvas v-else :key="id" :tool="tool"/>
 </section>
 <aside v-if="!collapsed">
  <div class="panel-head"><h2><SlidersHorizontal/>{{tool.layout==='flow'?$t("节点规划"):$t("功能规划")}}</h2><small>{{ $t("开发清单 · {0}", [tool.task]) }}</small></div>
  <div class="notes">
   <p>{{$t(tool.description)}}</p>
   <ol>
    <li v-for="(example,i) in tool.examples" :key="example"><small>{{number(i)}}</small>{{$t(example)}}</li>
   </ol>
   <template v-if="id==='rename'">
    <small>{{ $t("命名预览") }}</small>
    <div class="rule">{{ $t("相机系列_") }}<b>01</b>.png</div>
    <p>{{ $t("可在「基础处理 → 批量重命名」中使用前缀和序号。") }}</p>
   </template>
  </div>
 </aside>
 <div class="foot row spread">
  <div class="row"><Info/>{{ $t("仅展示内置示例，不执行处理。") }}<small>{{ $t("当前工作区保留 {0} 张素材", [items.length]) }}</small></div>
  <button @click="$emit('browse')"><LayoutGrid/>{{ $t("全部工具") }}</button>
 </div>
</main>
</template>
<style scoped>
.planned{grid-area:2/1/5/2;grid-template-columns:minmax(0,1fr) clamp(305px,30vw,470px);grid-template-rows:minmax(0,1fr) auto}
.planned.collapsed{grid-template-columns:minmax(0,1fr)}
.demo{display:grid;grid-template-rows:auto minmax(0,1fr);min-height:0;min-width:0}
.panel-head{border-bottom:1px solid var(--border)}
.flag{color:var(--warn);background:var(--warn-bg);font-size:12px;font-weight:500;border-radius:5px;padding:2px 7px}
.foot{grid-column:1/-1;padding:10px var(--pad);border-top:1px solid var(--border);color:var(--secondary)}
.foot small{padding-left:12px;border-left:1px solid var(--border);margin-left:6px}
.foot svg,.foot button,.rule b{color:var(--accent)}
aside{border-left:1px solid var(--border);overflow:auto}
.notes{display:grid;padding:var(--pad);gap:12px}
.notes ol{list-style:none;padding:0;margin:0 0 12px}
.notes li{display:flex;align-items:center;gap:12px;border-bottom:1px solid var(--border);padding:14px 0}
.notes li small{display:grid;place-items:center;height:27px;width:27px;color:var(--accent);background:var(--active);border-radius:6px}
.rule{font-size:18px;font-weight:600;background:var(--soft);padding:18px;border-radius:8px}
.file-example,.groups{overflow:auto}
th,td{padding:10px var(--pad);overflow-wrap:anywhere}
th,td:first-child{color:var(--muted);font-size:12px;font-weight:500}
th:first-child{width:68px}
th:last-child{width:21%}
td:nth-child(3){font-weight:600}
td:last-child:not(.warning){color:var(--accent)}
td .row{gap:12px}
td .asset{flex:none;padding:4px;width:58px;height:43px;border-radius:6px;background:var(--soft)}
.groups{background:var(--stage);padding:var(--pad)}
.groups section{max-width:1100px;margin:0 auto 21px}
.examples{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:10px}
.examples>div{border:1px solid var(--border);background:var(--bg);box-shadow:var(--shadow);border-radius:8px;overflow:hidden}
.photo{padding:13px;position:relative;background:var(--soft);height:clamp(108px,22vh,236px)}
.photo span{position:absolute;left:50%;bottom:8%;transform:translateX(-50%);padding:2px 6px;background:var(--bg);border:1px dashed var(--accent)}
.photo .mask{width:30%;height:14%;background:var(--ink)}
.caption{display:flex;gap:4px;flex-wrap:wrap;align-items:center;justify-content:space-between;padding:10px}
.route{display:flex;align-items:center;justify-content:center;gap:12px;color:var(--muted);background:radial-gradient(var(--dot) .8px,transparent 1px) 0 0/14px 14px,var(--stage)}
.route span{display:flex;align-items:center;gap:8px;padding:20px 16px;min-width:18%;border:1px solid var(--edge);background:var(--bg);color:var(--ink);border-radius:9px;box-shadow:var(--shadow)}
.route .planned-node{border-color:var(--accent);color:var(--accent);background:var(--active);font-weight:600}
</style>
