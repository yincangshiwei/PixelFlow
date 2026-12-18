import {createHash} from 'node:crypto'
import {readFileSync} from 'node:fs'

// 公开构建的防误改检查。发行包的作者身份另由独立签名证明。
export function checkIdentity(root, product, edition='standard'){
  const digest=data=>createHash('sha256').update(data).digest('hex')
  const license=readFileSync(new URL('LICENSE',root),'utf8').replaceAll('\r\n','\n')
  if(digest(license)!=='e979637f0e2bcd3f8ff1cb3258bd4be99f5fb1c1de18511e3851ebc79fbc4b04')
    throw Error('软件许可协议与发行基准不一致，请核对根目录 LICENSE')
  if(edition==='standard'){
    if(product.NAME!=='PixelFlow'||product.TITLE!=='PixelFlow - 图像处理工作台'||
        product.COPYRIGHT!=='SEQL'||product.COPYRIGHT_URL!=='https://github.com/yincangshiwei')
      throw Error('标准版名称、标题或作者信息不一致，请核对 config.py 与 LICENSE')
    if(digest(readFileSync(new URL('resources/app.ico',root)))!=='c69a71720c285a6416b681f7ba5828f0d2e7d0e3a98ecd10fe529207bdbe70d7')
      throw Error('标准版图标不一致，请核对 resources/app.ico 与 LICENSE')
  }
  return license.trim()
}
