<script setup lang="ts">
import {Save,Ellipsis,Download,FileUp,RotateCcw,Trash2,PenLine} from '@lucide/vue'
import {ref} from 'vue'
import {feature} from './editor'
import {catalog} from '../domain/catalog'
import {popup} from '../shared/browser'
import {profiles,selectedName,modified,selectPreset,openSave,importPreset,exportPreset,removePreset,save,editMode,nameInput,nameError,collision} from './presets'
import Modal from '../shared/Modal.vue'
defineProps<{locked:boolean}>()
const picker=ref<HTMLInputElement>()
const changed=(e:Event)=>{
 const el=e.target as HTMLInputElement
 if(el.files?.length)importPreset(el.files[0])
 el.value=''
}
</script>
<template>
<fieldset class="presets row" :disabled="locked">
  <b>预设</b>
  <select aria-label="功能预设" :value="selectedName" @change="selectPreset(($event.target as HTMLSelectElement).value)">
    <option value="default">默认预设{{modified&&selectedName==='default'?' *':''}}</option>
    <option v-for="p in profiles" :key="p.name" :value="p.name">{{p.name}}{{modified&&selectedName===p.name?' *':''}}</option>
  </select>
  <button title="命名保存当前功能参数" @click="openSave()"><Save/>保存预设</button>
  <button title="管理预设" aria-label="管理预设" class="icon" @click="popup='presets'"><Ellipsis/></button>
  <input hidden type="file" accept=".json" ref="picker" @change="changed">
</fieldset>
<Modal v-if="popup==='save'" :title="(editMode==='rename'?'重命名':editMode==='import'?'导入':'保存')+'预设 · '+catalog[feature].name" small>
 <form class="stack" @submit.prevent="save">
 <label class="field">预设名称<input autofocus placeholder="输入名称" aria-label="预设名称" maxlength="128" v-model="nameInput" @focus="($event.target as HTMLInputElement).select()"></label>
 <p :class="{warning:nameError||collision}">{{nameError||(collision?'同名预设已存在，确认后将替换原参数。':'仅用于当前功能，不改变输出路径、覆盖选项和处理范围。')}}</p>
 <div class="end"><button type="button" @click="popup=''">取消</button><button class="primary" :disabled="!!nameError">{{collision?'确认覆盖':'确认保存'}}</button></div>
 </form>
</Modal>
<Modal v-if="popup==='presets'" :title="'管理预设 · '+catalog[feature].name" small>
 <p>当前 · {{selectedName==='default'?'默认预设':selectedName}}{{modified?'（已修改）':''}}</p>
 <div class="command-list">
  <button @click="picker?.click()"><FileUp/>导入 JSON</button><button @click="exportPreset"><Download/>导出当前参数</button>
  <button :disabled="selectedName==='default'" @click="openSave('rename')"><PenLine/>重命名</button>
  <button class="danger" :disabled="selectedName==='default'" @click="removePreset"><Trash2/>删除预设</button>
  <button @click="selectPreset('default');popup=''"><RotateCcw/>恢复默认参数</button>
 </div>
 <p class="muted">预设按功能保存在本机数据目录中。星号表示参数已修改，切换预设会替换当前参数。</p>
</Modal>
</template>
