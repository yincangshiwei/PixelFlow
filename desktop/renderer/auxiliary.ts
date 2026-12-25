import {createApp} from 'vue'
import {observeRenderer} from './diagnosticEvents'
import type {AuxHost} from '../windows.mts'
import './styles/base.css'
import Auxiliary from './Auxiliary.vue'

declare global{interface Window{pixelPanel:AuxHost}}
const theme='pf.desktop.v1.dark'
function updateTheme(){
  document.documentElement.dataset.theme=localStorage.getItem(theme)==='true'?'dark':'light'
}
updateTheme()
window.addEventListener('storage',event=>{if(event.key===theme)updateTheme()})
const app=createApp(Auxiliary)
observeRenderer(app)
app.mount('#app')
