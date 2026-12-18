<script setup lang="ts">
import FeatureFields from './FeatureFields.vue'
import PresetBar from '../workspace/PresetBar.vue'
import {feature} from '../workspace/editor'
import {renderKey} from '../workspace/presets'
defineProps<{locked:boolean}>()
</script>
<template>
<aside class="inspector pane">
  <PresetBar :locked="locked"/>
  <form id="parameters" :key="feature+renderKey" :class="feature" @submit.prevent>
    <fieldset :disabled="locked">
      <FeatureFields :feature="feature"/>
    </fieldset>
  </form>
</aside>
</template>
