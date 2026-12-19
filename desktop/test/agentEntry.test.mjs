import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {createHash} from 'node:crypto'
import {cpSync,existsSync,lstatSync,mkdirSync,mkdtempSync,readFileSync,realpathSync,renameSync,rmSync,symlinkSync,unlinkSync,writeFileSync} from 'node:fs'
import {basename,dirname,join,resolve} from 'node:path'
import {test} from 'node:test'
import {agentGuidance,skillStatus,skillVersion} from '../agent.mts'
import {agentEntry} from '../main/agent-entry.mts'

function fixture(t){
  const parent=resolve(import.meta.dirname,'../test-results')
  mkdirSync(parent,{recursive:true})
  const home=mkdtempSync(join(parent,'pf-入口 '))
  const appData=join(home,'用户目录'),profile=join(home,'工作台')
  mkdirSync(profile)
  const links=new Set()
  function entry(file,folder=profile,source){
    const item=agentEntry(appData,folder,file,source)
    for(const name of ['engine','source','python'])links.add(join(item.directory,name))
    return item
  }
  function release(version){
    const engine=join(home,version,'engine','pixelflow-engine.exe')
    mkdirSync(dirname(engine),{recursive:true})
    writeFileSync(engine,version)
    return engine
  }
  t.after(()=>{
    const root=realpathSync(home)
    assert.equal(dirname(root),realpathSync(parent))
    assert.ok(basename(root).startsWith('pf-入口 '))
    for(const link of links)if(lstatSync(link,{throwIfNoEntry:false})?.isSymbolicLink())unlinkSync(link)
    rmSync(root,{recursive:true,force:true,maxRetries:3})
  })
  function canLink(){
    const probe=join(home,'probe')
    try{symlinkSync(profile,probe,process.platform==='win32'?'junction':'dir')}
    catch(e){
      if(!['EPERM','EACCES','ENOTSUP'].includes(e.code))throw e
      t.skip('当前环境不允许目录链接')
      return false
    }
    unlinkSync(probe)
    return true
  }
  return {home,appData,profile,entry,release,canLink}
}

test('首次关闭时不落盘，沿用旧连接目录，升级、回退后仍可用首次配置',t=>{
  const {home,appData,profile,entry,release,canLink}=fixture(t)
  if(!canLink())return
  const old=release('旧版'),next=release('新版')
  const first=entry(old)
  assert.equal(existsSync(appData),false)
  const hash=createHash('sha256').update(profile).digest('hex').slice(0,24)
  assert.equal(first.directory,join(appData,'PixelFlow','agent',hash))
  const config=join(first.directory,'connection.json')
  mkdirSync(first.directory,{recursive:true})
  writeFileSync(join(first.directory,'enabled'),'1')
  first.activate()
  const original=first.client(config)
  assert.equal(original.stable,true)
  assert.deepEqual(original.args,['--agent','--config',config])
  assert.equal(readFileSync(original.command,'utf8'),'旧版')
  // 原目录已不在，仍能替换失效的联接。
  assert.equal(dirname(dirname(old)),join(home,'旧版'))
  renameSync(join(home,'旧版'),join(home,'保留版本'))
  for(const [engine,version] of [[next,'新版'],[next,'新版'],[join(home,'保留版本','engine',basename(old)),'旧版']]){
    const current=entry(engine)
    current.activate()
    assert.deepEqual(current.client(config),original)
    assert.equal(readFileSync(original.command,'utf8'),version)
    assert.equal(readFileSync(join(current.directory,'enabled'),'utf8'),'1')
  }
})

test('已识别的副本即使从未开过服务，原目录消失后也不会继承授权',t=>{
  const {home,profile,entry,release}=fixture(t)
  const file=release('程序')
  const original=entry(file)
  original.activate()
  writeFileSync(join(original.directory,'enabled'),'1')
  const copy=join(home,'副本')
  cpSync(profile,copy,{recursive:true})
  const separate=entry(file,copy)
  assert.notEqual(separate.directory,original.directory)
  assert.equal(dirname(realpathSync(profile)),realpathSync(home))
  renameSync(profile,join(home,'存档'))
  assert.equal(entry(file,copy).directory,separate.directory)
})

test('移动工作区可沿用入口，复制工作区不共享开关，原路径再安装也隔离',t=>{
  const {home,profile,entry,release}=fixture(t)
  const file=release('程序')
  const original=entry(file)
  original.activate()
  writeFileSync(join(original.directory,'enabled'),'1')
  const copy=join(home,'副本')
  cpSync(profile,copy,{recursive:true})
  const separate=entry(file,copy)
  assert.notEqual(separate.directory,original.directory)
  assert.equal(existsSync(join(separate.directory,'enabled')),false)
  separate.activate()
  const moved=join(home,'移动后')
  assert.equal(dirname(realpathSync(profile)),realpathSync(home))
  renameSync(profile,moved)
  const current=entry(file,moved)
  assert.equal(current.directory,original.directory)
  current.activate()
  assert.equal(entry(file,copy).directory,separate.directory)
  assert.equal(dirname(realpathSync(moved)),realpathSync(home))
  renameSync(moved,profile)
  const back=entry(file)
  assert.equal(back.directory,original.directory)
  back.activate()
  assert.equal(dirname(realpathSync(profile)),realpathSync(home))
  renameSync(profile,moved)
  mkdirSync(profile)
  const fresh=entry(file)
  assert.notEqual(fresh.directory,current.directory)
  fresh.activate()
  assert.equal(entry(file).directory,fresh.directory)
  // 原路径被另一工作区占用，不能仅凭复制来的标识接管该位置的授权。
  assert.notEqual(entry(file,moved).directory,original.directory)
})

test('入口被普通目录占用时不覆盖内容，切回实际路径并提示',t=>{
  const {entry,release}=fixture(t)
  const file=release('程序'),current=entry(file)
  const occupied=join(current.directory,'engine')
  mkdirSync(occupied,{recursive:true})
  writeFileSync(join(occupied,'保留'),'原内容')
  current.activate()
  const {command,args,stable}=current.client(join(current.directory,'connection.json'))
  assert.equal(stable,false)
  assert.equal(command,file)
  assert.equal(readFileSync(join(occupied,'保留'),'utf8'),'原内容')
  assert.match(agentGuidance(command,args,false,stable).instructions.mcp,/直连路径/)
})

test('Skill 版本按三个数值段比较，异常版本交给用户确认',()=>{
  assert.equal(skillStatus(skillVersion),'current')
  assert.equal(skillStatus('1.0.19'),'outdated')
  assert.equal(skillStatus('1.10.0'),'newer')
  for(const input of ['','01.1.0','1.1.0-dev','1.1','1.0.0\n',null,{},true])assert.equal(skillStatus(input),'unknown')
})

for(const [mode,exe] of [['源码',process.env.PF_PYTHON],['冻结',process.env.PF_AGENT_TEST_EXE]]){
  if(!exe)continue
  test(mode+'客户端从含中文和空格的入口运行，Skill 保存相同固定路径',t=>{
    const {home,profile,entry,canLink}=fixture(t)
    if(!canLink())return
    const source=mode==='源码'?resolve(import.meta.dirname,'../../engine/agent.py'):undefined
    const current=entry(resolve(exe),profile,source)
    current.activate()
    const {stable,command,args}=current.client(join(current.directory,'connection.json'))
    assert.ok(stable)
    const run=action=>execFileSync(command,[...args,action],{cwd:home,encoding:'utf8',windowsHide:true,timeout:30000,
      env:{...process.env,HOME:home,USERPROFILE:home,CODEX_HOME:join(home,'.codex'),CLAUDE_CONFIG_DIR:join(home,'.claude'),PYTHONDONTWRITEBYTECODE:'1'}})
    const info=JSON.parse(run('info'))
    assert.equal(info.skill_version,skillVersion)
    assert.equal(info.skill_check.status,'missing')
    const skill=run('skill')
    assert.deepEqual(JSON.parse(skill.match(/`{3}json\s+([^\n]+)/)[1]),[command,...args])
    assert.ok(skill.includes('version: "'+skillVersion+'"'))
  })
}
