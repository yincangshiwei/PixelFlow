import {createApp} from 'vue'
import {observeRenderer,reportError} from './diagnosticEvents'
import App from './App.vue'
import './styles/base.css'
import './styles/workspace.css'
import './styles/navigation.css'
import './styles/parameters.css'
import './styles/feature-panels.css'
import './styles/processing.css'
import './styles/document.css'
import './styles/layers.css'
import './styles/studio.css'
import './styles/gallery.css'
import './styles/dock.css'
import {initialize,ready,fault} from './workspace/editor'
import {readRuntime} from './workspace/runtimeSettings'
import {readPresets} from './workspace/presets'
import {restoreBatches} from './jobs/run'
import {message} from './shared/browser'
import {t,reloadLanguages} from './i18n'
import {handleAgentTemplate} from './workflow/agentTemplates'

const app=createApp(App)
observeRenderer(app)
window.pixelHost.onAgentTemplate(({action,args,desktop})=>handleAgentTemplate(action,args,desktop))
app.config.globalProperties.$t=t
async function boot(){
 await reloadLanguages(true)
 app.mount('#app')
 try{await initialize();await readRuntime();await readPresets();await restoreBatches();ready.value=true}
 catch(e){reportError('initialize',e);fault.value=message(e)}
}
void boot()
