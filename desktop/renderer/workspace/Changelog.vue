<script setup lang="ts">
import {computed,ref,watch} from 'vue'
import {Search} from '@lucide/vue'
import Modal from '../shared/Modal.vue'
import {notes,product} from './product'

// Release notes are local Markdown. Render the small subset used in CHANGELOG
// through text nodes so markup and links cannot execute in the desktop window.
const releases=notes.replaceAll('\r','').split(/^## /m).slice(1).map(section=>{
 const [date,...body]=section.trim().split('\n')
 const lines=body.filter(line=>line.trim()&&line.trim()!=='---').map(line=>{
  const heading=line.startsWith('### ')
  const bullet=/^\s*- /.test(line)
  const text=line.replace(/^(?:### |\s*- )/,'').replace(/\[([^\]]+)\]\([^)]+\)/g,'$1')
  const parts=text.split(/(\x60[^\x60]+\x60|\*\*[^*]+\*\*)/).filter(Boolean).map(s=>
   s.startsWith('**')?{tag:'strong',value:s.slice(2,-2)}:
   s.startsWith('\x60')?{tag:'code',value:s.slice(1,-1)}:{tag:'span',value:s})
  return {heading,bullet,indent:bullet&&/^\s/.test(line),parts}
 })
 return {date,lines,search:section.toLowerCase()}
})
const query=ref('')
const matches=computed(()=>releases.filter(item=>item.search.includes(query.value.trim().toLowerCase())))
const active=ref(0)
const dates=ref<HTMLElement>()
watch(matches,()=>{active.value=0;dates.value?.scrollTo(0,0)})
const release=computed(()=>matches.value[active.value])
</script>
<template>
 <Modal :title="$t('版本日志')">
  <div class="row filter">
   <Search/><input type="search" v-model="query" :aria-label="$t('搜索版本日志')" :placeholder="$t('搜索日期或更新内容')">
   <small>{{ $t("{0} v{1}　·　{2} 条更新记录", [product.NAME, product.VERSION, matches.length]) }}</small>
  </div>
  <div class="history" v-if="release">
   <nav :aria-label="$t('更新日期')" ref="dates">
    <button v-for="(entry,i) in matches" :key="entry.date" :aria-current="i===active?'date':undefined" class="quiet" @click="active=i">
     {{entry.date}}<small v-if="entry.date===releases[0].date">{{ $t("最新") }}</small>
    </button>
   </nav>
   <article :key="release.date" tabindex="0">
    <h2>{{release.date}}</h2>
    <component v-for="(line,i) in release.lines" :is="line.heading?'h3':'p'" :key="i" :class="{bullet:line.bullet,indent:line.indent}">
     <component v-for="(part,j) in line.parts" :key="j" :is="part.tag">{{part.value}}</component>
    </component>
   </article>
  </div>
  <div v-else class="empty">{{ $t("未找到相关更新") }}<button class="link" @click="query=''">{{ $t("清空搜索") }}</button></div>
 </Modal>
</template>
<style scoped>
.filter{gap:12px;color:var(--muted)}
.filter input{color:var(--ink)}
.history,.empty{height:min(57vh,500px);border:1px solid var(--border);border-radius:9px;overflow:hidden}
.history{display:grid;grid-template-columns:164px minmax(0,1fr)}
nav,article{overflow-y:auto}
nav{background:var(--soft);padding:7px;border-right:1px solid var(--border)}
nav button{width:100%;height:35px;justify-content:space-between}
nav button[aria-current]{color:var(--accent);background:var(--active);font-weight:600}
nav small{color:var(--accent)}
article{user-select:text;padding:18px 24px}
article h2{font-size:19px;color:var(--accent)}
h3{font-size:14px;margin:18px 0 8px}
p{margin:7px 0;line-height:1.8}
.bullet{padding-left:17px;position:relative}
.bullet::before{content:"";background:var(--accent);width:5px;height:5px;border-radius:50%;position:absolute;left:1px;top:.7em}
.indent{margin-left:21px}
code{background:var(--wash);border-radius:4px;padding:1px 4px}
</style>
