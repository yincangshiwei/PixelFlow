<script setup lang="ts">
import {Save,Ellipsis,Download,FileUp,RotateCcw,Trash2,PenLine} from '@lucide/vue'
import {ref} from 'vue'
import {mattingBusy} from './mattingSession'
import {popup} from '../shared/browser'
import {presetFeature,presetTitle,profiles,selectedName,modified,selectPreset,openSave,importPreset,exportPreset,removePreset,save,editMode,nameInput,nameError,collision} from './presets'
import Modal from '../shared/Modal.vue'
defineProps<{locked:boolean}>()
const picker=ref<HTMLInputElement>()
async function choose(e:Event){
 const control=e.target as HTMLSelectElement
 await selectPreset(control.value)
 control.value=selectedName.value
}
const changed=(e:Event)=>{
 const el=e.target as HTMLInputElement
 if(el.files?.length)importPreset(el.files[0])
 el.value=''
}
</script>
<template>
<fieldset class="presets row" :disabled="locked||(presetFeature==='transparent_image'&&mattingBusy)">
  <b>{{ $t("预设") }}</b>
  <select :aria-label="$t('功能预设')" :value="selectedName" @change="choose">
    <option value="default">{{ $t("默认预设{0}", [modified&&selectedName==='default'?' *':'']) }}</option>
    <option v-for="p in profiles" :key="p.name" :value="p.name">{{p.name}}{{modified&&selectedName===p.name?' *':''}}</option>
  </select>
  <button class="icon" :aria-label="$t('保存预设')" :title="$t('保存预设')" @click="openSave()"><Save/></button>
  <button :title="$t('管理预设')" :aria-label="$t('管理预设')" class="icon" @click="popup='presets'"><Ellipsis/></button>
  <input hidden type="file" accept=".json" ref="picker" @change="changed">
</fieldset>
<Modal v-if="popup==='save'" :title="(editMode==='rename'?$t('重命名')+' · '+$t('预设'):editMode==='import'?$t('导入')+' · '+$t('预设'):$t('保存预设'))+' · '+$t(presetTitle)" small>
 <form class="stack" @submit.prevent="save">
 <label class="field">{{ $t("预设名称") }}<input autofocus :placeholder="$t('输入名称')" :aria-label="$t('预设名称')" maxlength="128" v-model="nameInput" @focus="($event.target as HTMLInputElement).select()"></label>
 <p :class="{warning:nameError||collision}">{{nameError?$t(nameError):collision?$t("同名预设已存在，确认后将替换原参数。"):$t("仅用于当前功能，不改变输出路径、覆盖选项和处理范围。")}}</p>
 <div class="end"><button type="button" @click="popup=''">{{ $t("取消") }}</button><button class="primary" :disabled="!!nameError">{{collision?$t("确认覆盖"):$t("确认保存")}}</button></div>
 </form>
</Modal>
<Modal v-if="popup==='presets'" :title="$t('管理预设 · ')+$t(presetTitle)" small>
 <p>{{ $t("当前 · {0}{1}", [selectedName==='default'?$t("默认预设"):selectedName, modified?$t("（已修改）"):'']) }}</p>
 <div class="command-list">
  <button @click="picker?.click()"><FileUp/>{{ $t("导入 JSON") }}</button><button @click="exportPreset"><Download/>{{ $t("导出当前参数") }}</button>
  <button :disabled="selectedName==='default'" @click="openSave('rename')"><PenLine/>{{ $t("重命名") }}</button>
  <button class="danger" :disabled="selectedName==='default'" @click="removePreset"><Trash2/>{{ $t("删除预设") }}</button>
  <button @click="selectPreset('default');popup=''"><RotateCcw/>{{ $t("恢复默认参数") }}</button>
 </div>
 <p class="muted">{{ $t("预设按功能保存在本机数据目录中。星号表示参数已修改，切换预设会替换当前参数。") }}</p>
</Modal>
</template>
