import {test} from 'node:test'
import assert from 'node:assert/strict'
import {describeError,safeText} from '../diagnostics.mts'

test('权限、占用、空间不足及长路径给出可操作说明、路径和原始错误码',()=>{
  for(const [code,hint] of [
    ['EACCES','读写权限'],['EPERM','读写权限'],['EROFS','读写权限'],
    ['EBUSY','文件正在被占用'],['ENOSPC','磁盘空间不足'],['ENAMETOOLONG','路径过长'],
    ['ENOENT','文件或目录不存在'],
  ]){
    const problem=describeError(Object.assign(Error('写入失败'),{code,path:'D:/图片/成片.png'}))
    assert.ok(problem.includes(hint))
    assert.ok(problem.includes(code))
    assert.ok(problem.includes('D:/图片/成片.png'))
    assert.equal(describeError(Error(problem)),problem)
  }
  assert.match(describeError('[WinError 32]','runtime/uv'),/被占用.*\n路径 runtime\/uv/)
  assert.doesNotMatch(describeError('HTTP 403 Forbidden'),/读写权限/)
})

test('下载进度、异常和导出日志隐藏认证参数及请求头',()=>{
  const raw=['https://me:p@ss@host.example/file?token=PRIVATE&size=33&X-Amz-Signature=PRIVATE',
    'https://cn.example/file?auth_key=PRIVATE&OSSAccessKeyId=PRIVATE',
    'Authorization: Bearer PRIVATE','Cookie: sid=PRIVATE; more=PRIVATE','GITHUB_TOKEN=PRIVATE',
    '{"password":"with \\"spaces PRIVATE", "api_key":"other PRIVATE"}',
    "token='quoted PRIVATE' next=value",'data:image/png;base64,PRIVATE',
    '[Errno 13] 访问被拒绝'].join('\n')
  for(const text of [safeText(raw),describeError(Error(raw))]){
    assert.doesNotMatch(text,/PRIVATE|me:p/)
    assert.match(text,/host\.example/)
    assert.match(text,/size=33/)
    assert.match(text,/Errno 13/)
    assert.equal(safeText(text),text)
  }
})
