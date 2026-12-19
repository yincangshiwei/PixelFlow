<script setup lang="ts">
import {computed,ref} from 'vue'
import {QrCode,UserRound} from '@lucide/vue'
import PlannedCamera,{samples} from './PlannedCamera.vue'
import type {Tool} from './tools'
const props=defineProps<{tool:Tool}>()
const id=computed(()=>props.tool.id)
const index=ref(0)
const layouts:Record<string,[ratio:number,caption:string]>={
 stitch:[1,'四张拼图 · 2 × 2'],sprites:[1,'独立素材 · 4 个区域'],split:[1,'等分切割 · 3 × 3'],
 idphoto:[.72,'一寸证件照 · 排版示例'],gif:[1.5,'帧序列 · 100 ms / 帧'],qr:[1,'二维码样式 · 不可扫描'],
 pdf:[.71,'整页导出 · PDF → PNG'],icon:[2,'多尺寸图标 · 256 / 128 / 64 px'],
 crop:[1.5,'居中裁剪 · 1:1'],smartcrop:[1.5,'主体定位 · 4:3'],resize:[1.5,'等比缩放 · 长边 1200 px'],
 rotate:[.8,'顺时针旋转 · 90°'],compressPlus:[1.5,'目标大小 · 200 KB 以内'],phone:[1.5,'手机照片 · HEIC → JPG'],
 enhance:[1.5,'左右对照 · 原图 / 调色'],scan:[.71,'扫描件 · 黑白增强'],edges:[.83,'边缘定位 · 透视校正']
}
const staticSheet=computed(()=>['stitch','sprites','qr','idphoto'].includes(id.value))
const layout=computed(()=>layouts[id.value]??[1.5,props.tool.name])
</script>
<template>
<div class="canvas-preview">
 <div class="artboard">
  <div class="sheet" :class="id" :style="{'--ratio':layout[0]}">
   <template v-if="id==='stitch'||id==='sprites'">
    <div v-for="sample in samples.slice(0,4)" :key="sample.id"><PlannedCamera :item="sample"/></div>
   </template>
   <template v-else-if="id==='idphoto'">
    <div v-for="n in 8" :key="n"><UserRound/></div>
   </template>
   <QrCode v-else-if="id==='qr'"/>
   <template v-else-if="id==='icon'">
    <div v-for="size in [46,23,11.5]" :key="size" :style="{width:size+'%'}"><PlannedCamera :item="samples[index]"/></div>
   </template>
   <template v-else>
    <PlannedCamera :item="samples[index]"/>
    <PlannedCamera v-if="id==='enhance'" class="after" :item="samples[index]"/>
    <div v-else-if="id==='split'" class="cuts"><span v-for="n in 9" :key="n">{{n}}</span></div>
    <div v-else-if="id==='crop'||id==='smartcrop'" class="crop-line"></div>
    <div v-else-if="id==='pdf'||id==='scan'||id==='edges'" class="page-lines"></div>
   </template>
  </div>
 </div>
 <div class="guide">{{$t(layout[1])}}</div>
 <div v-if="!staticSheet" class="strip row">
  <button v-for="(sample,i) in samples" :key="sample.id" :aria-label="$t('预览样图 ')+(i+1)"
    :aria-pressed="index===i" @click="index=i"><PlannedCamera :item="sample"/></button>
 </div>
</div>
</template>
<style scoped>
.canvas-preview{display:flex;flex-direction:column;min-height:0;background:radial-gradient(var(--dot) .8px,transparent 1px) 0 0/15px 15px,var(--stage)}
.artboard{display:grid;place-items:center;container-type:size;min-height:0;flex:1}
.sheet{position:relative;display:flex;align-items:center;justify-content:center;width:min(84cqw,calc(83cqh * var(--ratio)));aspect-ratio:var(--ratio);background:#fff;box-shadow:var(--shadow);overflow:hidden}
.sheet>.asset{position:absolute;width:72%;height:78%}
.guide{margin:0 auto 18px;border-radius:6px;padding:5px 12px;color:var(--secondary);background:var(--bg);box-shadow:var(--shadow)}
.strip{justify-content:center;flex:none;padding:10px var(--pad);background:var(--bg);border-top:1px solid var(--border)}
.strip button{width:min(10%,82px);height:clamp(44px,7vh,64px);padding:5px}
.stitch,.sprites,.idphoto{display:grid;grid-template-columns:repeat(2,1fr);grid-template-rows:repeat(2,1fr);align-items:stretch;gap:2%;padding:1.4cqh}
.stitch>div,.sprites>div{display:grid;place-items:center;min-height:0;min-width:0}
.stitch>div{background:#f2efea}
.stitch>div:nth-child(2),.stitch>div:nth-child(3){background:#e4eeed}
.sprites>div{border:1px dashed #087869}
.sprites .asset,.stitch .asset{width:83%;height:85%;min-width:0;min-height:0}
.idphoto{grid-template-rows:repeat(4,minmax(0,1fr));padding:3cqh;gap:3% 8%}
.idphoto>div{display:grid;place-items:center;background:#3978bc;color:#fff;aspect-ratio:5/7;justify-self:center;height:100%}
.idphoto svg.lucide,.qr svg.lucide{width:75%;height:75%}
.qr{color:#182632}
.icon{gap:5%}
.rotate .asset{transform:rotate(90deg)}
.enhance .after{clip-path:inset(0 0 0 50%);filter:saturate(.72) sepia(.65)}
.enhance::after{content:'';height:100%;position:absolute;width:1px;background:#087869}
.cuts{position:absolute;inset:0;display:grid;grid-template-columns:repeat(3,1fr);grid-template-rows:repeat(3,1fr)}
.cuts span{outline:1px dashed #087869;outline-offset:-1px;color:#087869;padding:6px}
.crop-line{position:absolute;height:92%;aspect-ratio:1;border:2px solid #087869;box-shadow:0 0 0 100vw #12232e70}
.smartcrop .crop-line{aspect-ratio:4/3}
.crop .asset{width:56%}
.pdf .asset,.scan .asset,.edges .asset{top:13%;height:42%;width:70%}
.scan .asset{filter:grayscale(1) contrast(1.3)}
.edges{transform:skew(-4deg) rotate(2deg);outline:2px dashed var(--accent);outline-offset:4px}
.page-lines{position:absolute;inset:64% 13% 11%;background:repeating-linear-gradient(#cad1d5 0 7%,transparent 7% 19%)}
</style>
