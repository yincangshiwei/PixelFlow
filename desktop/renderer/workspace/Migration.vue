<script setup lang="ts">
import {ref,onMounted} from 'vue'
import {ArchiveRestore,Undo2,FolderOpen} from '@lucide/vue'
import type {MigrationReport} from '../../../contracts/responses.mts'
import {readPresets} from './presets'
import {message,download} from '../shared/browser'
defineProps<{disabled:boolean}>()
const report=ref<MigrationReport>()
const error=ref('')
const busy=ref(false)
const host=window.pixelHost
onMounted(async()=>{
 try{report.value=(await host.engine['migration.latest']({})).report??undefined}
 catch(e){error.value=message(e)}
})
async function run(undo=false){
 busy.value=true
 error.value=''
 try{
  const result=undo&&report.value?await host.undoMigration(report.value.migration_id):await host.migrate()
  if(!result)return
  report.value=result
  await readPresets(true)
 }catch(e){error.value=message(e)}
 finally{busy.value=false}
}
</script>
<template>
 <section class="migration">
  <h2>旧版预设</h2>
  <p>选择含 presets 的旧版根目录。导入时保留同名项，旧版默认值另存为「旧版默认」。当前草稿会保留。</p>
  <div class="row">
   <button :disabled="busy||disabled" @click="run()"><ArchiveRestore/>备份并导入</button>
   <button v-if="report?.status==='completed'" :disabled="busy||disabled" class="quiet" @click="run(true)"><Undo2/>撤销本次迁移</button>
  </div>
  <p v-if="error" class="danger" role="alert">{{error}}</p>
  <details v-if="report" :open="true">
   <summary>{{report.status==='completed'?'已导入 '+report.entries.filter(x=>x.status==='imported').length+' 项':report.status==='interrupted'?'导入中断，已还原':'已回退'}} · {{report.entries.length}} 条记录</summary>
   <div class="row">
    <button class="link" @click="host.reveal(report.backup)"><FolderOpen/>定位备份</button>
    <button class="link" @click="download('PixelFlow-预设迁移.json',JSON.stringify(report,null,2))">导出报告</button>
   </div>
   <ul>
    <li v-for="row of report.entries" :key="row.file" :class="{warning:row.status==='failed'}">{{row.file}} · {{({saved:'已备份',imported:'已导入',skipped:'已跳过',failed:'无法导入'})[row.status]}} {{row.reason}}</li>
   </ul>
  </details>
 </section>
</template>
<style scoped>
.migration{border-top:1px solid var(--border);margin-top:10px;padding-top:12px}
.migration p,.migration details{margin:7px 0;font-size:12px;line-height:1.6}
ul{padding-left:15px;max-height:115px;overflow:auto;overflow-wrap:anywhere;user-select:text}
</style>
