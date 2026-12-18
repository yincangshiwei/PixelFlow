#Requires -Version 5.1
# 临时检出和临时账户，只使用本次生成的测试密钥。无需交互或额外依赖。
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ([Environment]::OSVersion.Platform -ne 'Win32NT') { throw '请在 Windows 上测试。' }
if ($PSVersionTable.PSVersion -lt [version]'7.4') {
    $exe = & (Join-Path $PSScriptRoot 'find-pwsh.ps1')
    & $exe -NoProfile -NonInteractive -File $PSCommandPath
    exit $LASTEXITCODE
}

function Assert-AuthorFailure([scriptblock]$Operation, [string]$Reason) {
    try { & $Operation | Out-Null }
    catch {
        if ($_.Exception.Message -notmatch $Reason) { throw }
        return
    }
    throw "预期拒绝操作 $Reason"
}

function New-TestPassphrase([int]$Length) {
    $value = [Security.SecureString]::new()
    foreach ($octet in [Security.Cryptography.RandomNumberGenerator]::GetBytes($Length)) {
        $value.AppendChar([char](0x4E00 + $octet))
    }
    $value.MakeReadOnly()
    return $value
}
function Read-Host([string]$Prompt, [switch]$AsSecureString) {
    if (-not $AsSecureString) { throw '密码必须使用安全输入。' }
    return $answers.Dequeue().Copy()
}

$scratch = [IO.Directory]::CreateTempSubdirectory('pf-author-test-').FullName
$short = New-TestPassphrase 7
$pass = New-TestPassphrase 8
$other = New-TestPassphrase 24
$answers = [Collections.Generic.Queue[Security.SecureString]]::new()
try {
    $source = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'author-key.ps1')
    $location = '$localData = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)'
    if (-not $source.Contains($location)) { throw '无法隔离账户目录，已停止。' }
    $copy = $source.Replace($location, '$localData = $testAccount')
    if ($copy.Contains('SpecialFolder]::LocalApplicationData')) { throw '测试脚本仍引用真实密钥路径。' }
    $repo = Join-Path $scratch 'repo'
    $entry = Join-Path $repo 'tools/release/author-key.ps1'
    $pub = Join-Path $repo 'resources/author-public.pem'
    $manifest = Join-Path $repo 'release.txt'
    $sig = Join-Path $repo 'release.sig'
    $restored = Join-Path $repo 'restored.sig'
    $backup = Join-Path $scratch 'encrypted.pfkey'
    $testAccount = Join-Path $scratch 'account-one'
    $relativeKey = 'PixelFlow/Signing/author-private.pk8.dpapi'
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($entry))
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($pub))
    [IO.File]::WriteAllText($entry, $copy)
    & $entry init | Out-Null
    $trusted = [IO.File]::ReadAllBytes($pub)
    Assert-AuthorFailure { & $entry init } '禁止覆盖'
    Assert-AuthorFailure { & $entry backup -File (Join-Path $repo 'backup.pfkey') } '项目目录以外'
    $header = 'PixelFlow-Release-v1' + [char]10
    foreach ($text in @('{}', ('PixelFlow-Release-v1' + [char]13 + [char]10 + '{}'), ($header + '[]'))) {
        [IO.File]::WriteAllText($manifest, $text)
        Assert-AuthorFailure { & $entry sign -File $manifest -Signature $sig } '清单'
    }
    [IO.File]::WriteAllText($manifest, $header + '{"name":"签名验证"}')
    & $entry sign -File $manifest -Signature $sig | Out-Null
    Assert-AuthorFailure { & $entry sign -File $manifest -Signature $sig } 'Move|已存在|exist'
    $answers.Enqueue($short)
    $answers.Enqueue($short)
    Assert-AuthorFailure { & $entry backup -File $backup } '至少 8 个字符'
    if (Test-Path -LiteralPath $backup) { throw '短密码不应生成备份。' }
    $answers.Enqueue($pass)
    $answers.Enqueue($other)
    Assert-AuthorFailure { & $entry backup -File $backup } '不一致'
    $answers.Enqueue($pass)
    $answers.Enqueue($pass)
    & $entry backup -File $backup | Out-Null
    Assert-AuthorFailure { & $entry backup -File $backup } '禁止覆盖'
    Assert-AuthorFailure { & $entry restore -File $backup } '禁止覆盖'

    $testAccount = Join-Path $scratch 'account-two'
    Assert-AuthorFailure { & $entry init } '已有公钥'
    $answers.Enqueue($short)
    Assert-AuthorFailure { & $entry restore -File $backup } '至少 8 个字符'
    $answers.Enqueue($other)
    Assert-AuthorFailure { & $entry restore -File $backup } '密码错误'
    $corrupt = [IO.File]::ReadAllBytes($backup)
    $corrupt[-1] = $corrupt[-1] -bxor 1
    [IO.File]::WriteAllBytes("$backup.bad", $corrupt)
    $answers.Enqueue($pass)
    Assert-AuthorFailure { & $entry restore -File "$backup.bad" } '备份损坏'
    $fake = [Security.Cryptography.RSA]::Create(3072)
    try { [IO.File]::WriteAllText($pub, $fake.ExportSubjectPublicKeyInfoPem()) }
    finally { $fake.Dispose() }
    $answers.Enqueue($pass)
    Assert-AuthorFailure { & $entry restore -File $backup } '不匹配'
    if (Test-Path -LiteralPath (Join-Path $testAccount $relativeKey)) { throw '恢复失败后留下了私钥。' }
    [IO.File]::WriteAllBytes($pub, $trusted)
    $answers.Enqueue($pass)
    & $entry restore -File $backup | Out-Null
    & $entry sign -File $manifest -Signature $restored | Out-Null
    [IO.File]::WriteAllText($pub, 'untrusted')
    Assert-AuthorFailure { & $entry sign -File $manifest -Signature "$restored.bad" } '不匹配'
    [IO.File]::WriteAllBytes($pub, $trusted)
    if ($answers.Count -ne 0) { throw '未按预期使用密码。' }
    $verify = @'
const { verify, constants } = require('node:crypto')
const { readFileSync } = require('node:fs')
const assert = require('node:assert/strict')
const [pub, manifest, ...signatures] = process.argv.slice(1)
const options = { key: readFileSync(pub), padding: constants.RSA_PKCS1_PSS_PADDING, saltLength: 32 }
for (const name of signatures) {
  const data = readFileSync(manifest), signature = readFileSync(name)
  assert.equal(signature.length, 384)
  assert(verify('sha256', data, options, signature))
  data[data.length - 1] ^= 1
  assert(!verify('sha256', data, options, signature))
}
'@
    node -e $verify $pub $manifest $sig $restored
    if ($LASTEXITCODE -ne 0) { throw 'Node.js 验证未通过。' }
    Write-Output '已通过 7 位拒绝、8 位备份和恢复、签名、拒绝覆盖、错误口令、篡改、公私钥匹配和 Node.js 验签测试。'
} finally {
    $short.Dispose()
    $pass.Dispose()
    $other.Dispose()
    $tempRoot = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')
    $target = (Resolve-Path -LiteralPath $scratch).Path
    if ([IO.Path]::GetDirectoryName($target) -eq $tempRoot -and [IO.Path]::GetFileName($target) -like 'pf-author-test-*') {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
