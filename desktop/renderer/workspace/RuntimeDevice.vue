<script setup lang="ts">
import {configure,runtime} from './runtimeSettings'
</script>
<template>
 <label>推理设备
  <select aria-label="推理设备" v-model="runtime.device" @change="configure({device:runtime.device})">
   <option value="auto">自动（优先 GPU）</option>
   <option value="cuda">CUDA（仅 GPU）</option>
   <option value="cpu">CPU（系统内存）</option>
  </select>
 </label>
</template>
