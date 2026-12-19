<script setup lang="ts">
import {configure,runtime} from './runtimeSettings'
</script>
<template>
 <label>{{ $t("推理设备") }} <select :aria-label="$t('推理设备')" v-model="runtime.device" @change="configure({device:runtime.device})">
   <option value="auto">{{ $t("自动（优先 GPU）") }}</option>
   <option value="cuda">{{ $t("CUDA（仅 GPU）") }}</option>
   <option value="cpu">{{ $t("CPU（系统内存）") }}</option>
  </select>
 </label>
</template>
