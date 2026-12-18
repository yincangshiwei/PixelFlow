import {createApp} from 'vue'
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

createApp(App).mount('#app')
async function boot(){
 try{await initialize();await readRuntime();await readPresets();await restoreBatches();ready.value=true}
 catch(e){fault.value=message(e)}
}
void boot()
