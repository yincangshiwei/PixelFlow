import {basename,dirname,join,resolve} from 'node:path'
import {existsSync} from 'node:fs'

/** 源码、本地构建、免安装目录、版本槽各自的稳定根。只检查约定的固定层级。 */
export function applicationRoot(exe:string, source?:string) {
  if(source)return resolve(source,'../..')
  const folder=dirname(exe)
  const parent=dirname(folder)
  if(basename(parent)==='versions'&&/^[a-f0-9]{16}$/.test(basename(folder))
      &&existsSync(join(parent,'../.pixelflow-desktop-v1')))return dirname(parent)
  const project=resolve(folder,'../../../..')
  if(dirname(parent)===join(project,'dist','desktop')&&existsSync(join(project,'desktop/package.json'))
      &&existsSync(join(project,'tools/release/build_desktop.py')))return project
  return folder
}
