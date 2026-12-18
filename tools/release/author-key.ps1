#Requires -Version 5.1
<#
管理 PixelFlow 发布清单签名密钥。用法见同目录的《密钥管理.md》。
密钥不经命令行、环境变量或 PowerShell 输出流传递。
#>
[CmdletBinding(PositionalBinding=$false)]
param(
    [Parameter(Position=0, Mandatory)]
    [ValidateSet('init','backup','restore','sign')]
    [string]$Action,
    [string]$File,
    [string]$Signature
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ([Environment]::OSVersion.Platform -ne 'Win32NT') { throw '此脚本必须在 Windows 当前用户下运行。' }
if (($Action -ne 'init') -ne [bool]$File -or ($Action -eq 'sign') -ne [bool]$Signature) {
    throw '用法为 init、backup -File 路径、restore -File 路径 或 sign -File 清单 -Signature 签名。'
}

# 5.1 只负责定位运行环境。交互式密码输入、密钥解封及签名始终在 7.4+ 进程中完成。
if ($PSVersionTable.PSVersion -lt [version]'7.4') {
    $exe = & (Join-Path $PSScriptRoot 'find-pwsh.ps1')
    $options = @('-NoProfile')
    if ($Action -eq 'sign') { $options += '-NonInteractive' }
    $options += @('-File', $PSCommandPath, $Action)
    if ($File) { $options += @('-File', $File) }
    if ($Signature) { $options += @('-Signature', $Signature) }
    & $exe @options
    exit $LASTEXITCODE
}

$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$publicPath = Join-Path $root 'resources/author-public.pem'
$localData = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
if (-not $localData -or [IO.Path]::GetFileName($localData) -like '#!sandbox.*') {
    throw '找不到持久的本机用户目录。请在作者本人登录的 Windows 账户下执行。'
}
$keyDir = Join-Path $localData 'PixelFlow/Signing'
$keyPath = Join-Path $keyDir 'author-private.pk8.dpapi'
if ($File) { $File = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($File) }
if ($Signature) { $Signature = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Signature) }
$privatePaths = @($keyPath)
if ($Action -eq 'backup') { $privatePaths += $File }
foreach ($path in $privatePaths) {
    if ($path.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw '私钥和备份必须保存在项目目录以外。'
    }
}

# .NET 的 Span 接口由 C# 调用，避免私钥字节进入 PowerShell 管道或被转为字符串。
$assemblies = 'System.Runtime','System.Security.Cryptography','System.Security.Cryptography.ProtectedData',
              'System.Security.SecureString','System.Runtime.InteropServices','System.Text.Json','System.Memory',
              'System.Text.Encoding.Extensions'
Add-Type -ReferencedAssemblies $assemblies -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

public static class PixelFlowAuthorKey
{
    public const int MinPasswordLength = 8;
    const int KeyBits = 3072;
    const int MaxKeyFile = 16384;
    const string ReleaseHeader = "PixelFlow-Release-v1\n";
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
    static readonly byte[] BackupHeader = Encoding.ASCII.GetBytes("PixelFlow-Key-Backup-v1\n");

    static byte[] Read(string path, int limit = MaxKeyFile)
    {
        using var stream = File.OpenRead(path);
        if (stream.Length <= 0 || stream.Length > limit) throw new InvalidDataException("文件长度异常。");
        byte[] bytes = new byte[stream.Length];
        stream.ReadExactly(bytes);
        return bytes;
    }

    // 先写入同目录临时文件，再以不覆盖模式发布，拒绝同名文件和并发写入。
    static void Create(string path, byte[] bytes)
    {
        string temp = Path.Combine(Path.GetDirectoryName(path), Path.GetRandomFileName());
        var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        try
        {
            using (stream)
            {
                stream.Write(bytes);
                stream.Flush(true);
            }
            File.Move(temp, path, false);
        }
        catch { File.Delete(temp); throw; }
    }

    static byte[] Seal(byte[] pkcs8) =>
        ProtectedData.Protect(pkcs8, null, DataProtectionScope.CurrentUser);

    static void CheckKey(RSA rsa, byte[] pkcs8, string publicPath)
    {
        rsa.ImportPkcs8PrivateKey(pkcs8, out int length);
        string expected = Utf8.GetString(Read(publicPath)).Replace("\r\n", "\n").TrimEnd('\n');
        if (length != pkcs8.Length || rsa.KeySize != KeyBits ||
            expected != rsa.ExportSubjectPublicKeyInfoPem().Replace("\r\n", "\n").TrimEnd('\n'))
            throw new InvalidDataException("私钥与仓库中受信任的公钥不匹配。");
    }

    public static void Init(string keyPath, string publicPath)
    {
        using var rsa = RSA.Create(KeyBits);
        byte[] secret = rsa.ExportPkcs8PrivateKey();
        try
        {
            byte[] sealedKey = Seal(secret);
            Create(publicPath, Utf8.GetBytes(rsa.ExportSubjectPublicKeyInfoPem() + "\n"));
            try { Create(keyPath, sealedKey); }
            catch { File.Delete(publicPath); throw; }
        }
        finally { CryptographicOperations.ZeroMemory(secret); }
    }

    public static void Sign(string keyPath, string publicPath, string file, string output)
    {
        byte[] data = Read(file, 2 * 1024 * 1024);
        string text = Utf8.GetString(data);
        if (!text.StartsWith(ReleaseHeader, StringComparison.Ordinal))
            throw new InvalidDataException("需要以 PixelFlow-Release-v1 和 LF 开头的 UTF-8 清单。");
        using var document = JsonDocument.Parse(text.Substring(ReleaseHeader.Length));
        if (document.RootElement.ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("清单正文必须是 JSON 对象。");
        using var rsa = RSA.Create();
        byte[] secret = ProtectedData.Unprotect(Read(keyPath), null, DataProtectionScope.CurrentUser);
        try { CheckKey(rsa, secret, publicPath); }
        finally { CryptographicOperations.ZeroMemory(secret); }
        Create(output, rsa.SignData(data, HashAlgorithmName.SHA256, RSASignaturePadding.Pss));
    }

    static byte[] PasswordBytes(SecureString password)
    {
        if (password.Length < MinPasswordLength)
            throw new ArgumentException($"请使用至少 {MinPasswordLength} 个字符的独立备份密码。");
        IntPtr buffer = Marshal.SecureStringToBSTR(password);
        try
        {
            byte[] bytes = new byte[password.Length * 2];
            Marshal.Copy(buffer, bytes, 0, bytes.Length);
            return bytes;
        }
        finally { Marshal.ZeroFreeBSTR(buffer); }
    }

    static AesGcm Cipher(SecureString password, SecureString confirmation, byte[] salt)
    {
        byte[] value = PasswordBytes(password);
        try
        {
            if (confirmation != null)
            {
                byte[] repeat = PasswordBytes(confirmation);
                try
                {
                    if (!CryptographicOperations.FixedTimeEquals(value, repeat))
                        throw new ArgumentException("两次输入的密码不一致。");
                }
                finally { CryptographicOperations.ZeroMemory(repeat); }
            }
            byte[] key = Rfc2898DeriveBytes.Pbkdf2(value, salt, 1000000, HashAlgorithmName.SHA256, 32);
            try { return new AesGcm(key, 16); }
            finally { CryptographicOperations.ZeroMemory(key); }
        }
        finally { CryptographicOperations.ZeroMemory(value); }
    }

    // 备份 v1 的二进制布局为版本头、16 字节盐、12 字节随机数、16 字节认证标签、密文。
    public static void Backup(string keyPath, string publicPath, string file, SecureString password, SecureString confirmation)
    {
        ArgumentNullException.ThrowIfNull(confirmation);
        byte[] salt = RandomNumberGenerator.GetBytes(16), nonce = RandomNumberGenerator.GetBytes(12);
        using var cipher = Cipher(password, confirmation, salt);
        using var rsa = RSA.Create();
        byte[] secret = ProtectedData.Unprotect(Read(keyPath), null, DataProtectionScope.CurrentUser);
        try
        {
            CheckKey(rsa, secret, publicPath);
            int offset = BackupHeader.Length;
            byte[] backup = new byte[offset + 44 + secret.Length];
            BackupHeader.CopyTo(backup, 0);
            salt.CopyTo(backup, offset);
            nonce.CopyTo(backup, offset + 16);
            cipher.Encrypt(nonce, secret, backup.AsSpan(offset + 44), backup.AsSpan(offset + 28, 16), BackupHeader);
            Create(file, backup);
        }
        finally { CryptographicOperations.ZeroMemory(secret); }
    }

    public static void Restore(string keyPath, string publicPath, string file, SecureString password)
    {
        byte[] backup = Read(file);
        int offset = BackupHeader.Length;
        if (backup.Length <= offset + 44 || !backup.AsSpan(0, offset).SequenceEqual(BackupHeader))
            throw new InvalidDataException("无法识别此备份格式。");
        using var cipher = Cipher(password, null, backup.AsSpan(offset, 16).ToArray());
        using var rsa = RSA.Create();
        byte[] secret = new byte[backup.Length - offset - 44];
        try
        {
            try
            {
                cipher.Decrypt(backup.AsSpan(offset + 16, 12), backup.AsSpan(offset + 44),
                               backup.AsSpan(offset + 28, 16), secret, BackupHeader);
            }
            catch (CryptographicException) { throw new InvalidDataException("密码错误或备份损坏。"); }
            CheckKey(rsa, secret, publicPath);
            Create(keyPath, Seal(secret));
        }
        finally { CryptographicOperations.ZeroMemory(secret); }
    }
}
'@

if ($Action -in 'init','restore') {
    if (Test-Path -LiteralPath $keyPath) { throw '当前账户已有签名密钥，禁止覆盖。' }
    [void][IO.Directory]::CreateDirectory($keyDir)
} elseif (-not [IO.File]::Exists($keyPath)) {
    throw '当前账户缺少签名密钥。请在原账户签名或从备份恢复。'
}
if ($Action -eq 'init') {
    if (Test-Path -LiteralPath $publicPath) { throw '仓库已有公钥，禁止覆盖。请使用匹配的备份恢复私钥。' }
    [PixelFlowAuthorKey]::Init($keyPath, $publicPath)
    Write-Output "已生成发布密钥。公钥 $publicPath"
    Write-Output "当前账户的加密私钥 $keyPath"
    Write-Output '请立即通过 backup 在仓库外创建加密备份。'
    return
}
if (-not [IO.File]::Exists($publicPath)) { throw '缺少受信任的 resources/author-public.pem。' }
if ($Action -eq 'sign') {
    [PixelFlowAuthorKey]::Sign($keyPath, $publicPath, $File, $Signature)
    Write-Output "已签署发布清单 $Signature"
    return
}
if ($Action -eq 'backup') {
    if ($File.EndsWith('\') -or $File.EndsWith('/')) { throw '请提供完整的备份文件名，结尾不要带斜杠。' }
    if (-not [IO.Directory]::Exists([IO.Path]::GetDirectoryName($File))) { throw '备份目录不存在，请先确认盘符和目录。' }
    if (Test-Path -LiteralPath $File) { throw '备份路径已存在，禁止覆盖。' }
}
if ($Action -eq 'restore' -and -not [IO.File]::Exists($File)) { throw '找不到备份文件。' }
$password = $confirmation = $null
try {
    $password = Read-Host "输入备份密码（至少 $([PixelFlowAuthorKey]::MinPasswordLength) 个字符）" -AsSecureString
    if ($Action -eq 'backup') {
        $confirmation = Read-Host '再次输入备份密码' -AsSecureString
        [PixelFlowAuthorKey]::Backup($keyPath, $publicPath, $File, $password, $confirmation)
        Write-Output "已生成加密备份 $File"
    } else {
        [PixelFlowAuthorKey]::Restore($keyPath, $publicPath, $File, $password)
        Write-Output "已核对公钥并恢复当前账户的加密私钥 $keyPath"
    }
} finally {
    if ($password) { $password.Dispose() }
    if ($confirmation) { $confirmation.Dispose() }
}
