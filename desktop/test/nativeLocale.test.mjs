import test from 'node:test'
import assert from 'node:assert/strict'
import {resolve} from 'node:path'
import {Grants,pathKey,externalFiles} from '../main/permissions.mts'
import {HostIssueError,setNativeLanguage,t} from '../main/native-i18n.mts'
import {builtins} from '../main/locales.mts'
import {isHostIssue,issueText,unwrapEngineReply,wasCancelled} from '../host-issue.mts'
import {translate} from '../locale.mts'

test('native language changes prompt copy without changing path grants or external assets',()=>{
  const folder=resolve('素材 {0}'),asset=resolve(folder,'取消.png')
  const grants=new Grants()
  try{
    setNativeLanguage({schemaVersion:1,locale:'en',name:'English',messages:{
      '需先授权{0}，请浏览选择或确认路径':'Permission to {0} is required. Select or confirm the paths.',
      '写入输出目录':'write to output directories',
      '请指定有效绝对路径':'Specify a valid absolute path',
      '选择 {0}':'Select {0}',
    }})
    assert.throws(()=>grants.require(folder,'output'),/Permission to write to output directories is required/)
    assert.throws(()=>pathKey('relative/path'),/Specify a valid absolute path/)
    assert.equal(t('选择 {0}',[asset]),'Select '+asset)
    assert.deepEqual(externalFiles({type:'image',asset}),[asset])
    grants.grant(folder,'output')
    assert.equal(grants.has(folder,'output'),true)
    assert.equal(grants.has(folder,'assets'),false)
    setNativeLanguage(undefined)
    assert.equal(grants.has(folder,'output'),true)
    assert.doesNotThrow(()=>grants.require(folder,'output'))
    assert.throws(()=>pathKey('relative/path'),/请指定有效绝对路径/)
  }finally{setNativeLanguage(undefined)}
})

// ipcMain returns only plain data. The caller still observes a rejected engine request.
async function roundTrip(error){
  assert.ok(error instanceof HostIssueError)
  let issue
  await assert.rejects(Promise.resolve(structuredClone(error.issue)).then(unwrapEngineReply),reason=>{
    issue=reason
    return isHostIssue(reason)
  })
  assert.ok(isHostIssue(issue))
  assert.deepEqual(issue,error.issue)
  return issue
}
test('输出目录、外部素材和工作流权限独立于语言，可在预检之后重新翻译',async()=>{
  const [zh,en]=builtins
  const path=resolve('授权写入 已取消 {0}','保存.png')
  const custom={...en,messages:{
    '需先授权{0}，请浏览选择或确认路径':'Allow {0}',
    '写入输出目录':'output','读取外部素材':'assets',
    '需要确认工作流路径，请点击“授权路径”或重新选取 · {0}':'Path: {0}',
    [path]:'do not translate paths',
  }}
  const format=(issue,pack)=>issueText(issue,(key,params)=>translate(pack,key,params))
  const grants=new Grants()
  try{
    setNativeLanguage(en)
    for(const purpose of ['output','assets']){
      let error
      try{grants.require(path,purpose)}catch(e){error=e}
      const issue=await roundTrip(error)
      assert.deepEqual(issue,{pfIssue:'permission',purpose})
      assert.equal(format(issue,en),error.message)
      assert.match(format(issue,zh),/需先授权/)
      assert.equal(format(issue,custom),'Allow '+purpose)
      assert.equal(wasCancelled(issue),false)
    }
    const issue=await roundTrip(new HostIssueError({pfIssue:'workflowPermission',path}))
    assert.ok(format(issue,en).endsWith(path))
    assert.equal(format(issue,custom),'Path: '+path)
    assert.equal(wasCancelled(issue),false)
    const plan={plan_id:'test',targets:[path]}
    assert.equal(unwrapEngineReply(plan),plan)
    assert.equal(isHostIssue(Error('需要确认工作流路径，请点击“授权路径”')),false)
  }finally{setNativeLanguage(undefined)}
})

test('用户主动取消与同名错误分开处理，无需用译文中的关键字判断',async()=>{
  const [zh,en]=builtins
  const actions={overwrite:'已取消覆盖',settings:'已取消设置',path:'已取消更换路径',maintenance:'操作已取消',workflow:'未授权工作流路径',preview:'已取消预览'}
  for(const [action,key] of Object.entries(actions)){
    const issue=await roundTrip(new HostIssueError({pfIssue:'cancelled',action}))
    assert.equal(wasCancelled(issue),true)
    for(const pack of [zh,en]){
      const text=issueText(issue,source=>translate(pack,source))
      assert.equal(text,pack.messages[key])
      assert.equal(wasCancelled(Error(text)),false)
    }
  }
  assert.equal(wasCancelled({pfIssue:'cancelled',action:'unknown'}),false)
})
