<script setup lang="ts">
import {computed} from 'vue'
import {CircleDashed,Clock,LoaderCircle,CheckCircle2,TriangleAlert,LockKeyhole,Ban} from '@lucide/vue'
import {stateOf,stateNames} from './execution'
const props=defineProps<{id:string}>()
const state=computed(()=>stateOf(props.id))
const icons={idle:CircleDashed,waiting:Clock,running:LoaderCircle,done:CheckCircle2,failed:TriangleAlert,blocked:LockKeyhole,cancelled:Ban}
</script>
<template>
 <span class="state-badge" :class="'is-'+state"><component :is="icons[state]" :class="{spin:state==='running'}"/>{{$t(stateNames[state])}}</span>
</template>
