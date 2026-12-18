import {build} from 'vite'
import {build as bundle} from 'esbuild'
import {product,releaseId} from '../vite.config.mjs'
import {copyFileSync,readFileSync,readdirSync,writeFileSync} from 'node:fs'
import {createHash} from 'node:crypto'

await build()
copyFileSync('../resources/app.ico','dist/renderer/app.ico')
writeFileSync('dist/product.json', JSON.stringify(product))
function releaseTrust(){
  const publicKey=releaseId?readFileSync('../resources/author-public.pem','utf8'):''
  const files={}
  for(const name of ['LICENSE','dist/product.json','dist/preload.cjs',
    ...readdirSync('dist/renderer',{recursive:true,withFileTypes:true}).filter(file=>file.isFile())
      .map(file=>file.parentPath.replaceAll('\\','/')+'/'+file.name)]){
    files[name]=createHash('sha256').update(readFileSync(name==='LICENSE'?'../LICENSE':name)).digest('hex')
  }
  return {id:releaseId,publicKey,files}
}
for (const entry of ['preload','main']) {
  const esm = entry==='main'
  await bundle({entryPoints:[entry+'/index.mts'], bundle:true, external:['electron'],
    platform:'node', target:'node22', format:esm?'esm':'cjs',
    define:{__PF_PRODUCT__:JSON.stringify(product),...(esm?{__PF_TRUST__:JSON.stringify(releaseTrust())}:{})},
    outfile: 'dist/'+entry+(esm?'.mjs':'.cjs')})
}
