<script setup lang="ts">
import {computed} from 'vue'
import {FileText,LocateFixed} from '@lucide/vue'
import {openNodeLogs} from '../jobs/logs'
import {states,lastJob,locateFailure,statusDetail} from './execution'
import StateBadge from './StateBadge.vue'
const props=defineProps<{id:string}>()
const status=computed(()=>states.get(props.id))
const detail=computed(()=>status.value?statusDetail(status.value):'')
</script>
<template>
 <section class="stack node-report" :class="'is-'+(status?.state||'idle')">
  <div class="row spread">
   <StateBadge :id="id"/>
   <button class="link" @click="openNodeLogs(id,lastJob)"><FileText/>{{ $t("节点日志") }}</button>
  </div>
  <div v-if="status" :title="detail" class="report-detail">{{status.state==='failed'?detail:detail.split('\n')[0]}}</div>
  <button v-if="status?.origin" class="link" @click="locateFailure(status.origin)"><LocateFixed/>{{ $t("定位失败节点") }}</button>
 </section>
</template>
