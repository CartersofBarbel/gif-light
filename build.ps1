param(
    [string]$Python = 'python',
    [string]$OutputDirectory = (Join-Path $PSScriptRoot '..\outputs'),
    [ValidateSet('en','zh','both')]
    [string]$Language = 'both',
    [switch]$SkipInstall,
    [switch]$Onedir
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$sourceRoot = [System.IO.Path]::GetFullPath($PSScriptRoot)
$outputRoot = [System.IO.Path]::GetFullPath($OutputDirectory)
$venvPython = Join-Path $sourceRoot '.venv\Scripts\python.exe'
$savedMode = $env:GIFLIGHT_BUNDLE_MODE
$savedLanguage = $env:GIFLIGHT_LANGUAGE
Push-Location -LiteralPath $sourceRoot
try {
    if (-not $SkipInstall) {
        if (-not (Test-Path -LiteralPath $venvPython)) {
            & $Python -m venv (Join-Path $sourceRoot '.venv')
            if ($LASTEXITCODE -ne 0) { throw '创建 Python 虚拟环境失败。请使用 Windows x64 Python 3.13。' }
        }
        & $venvPython -m pip install --disable-pip-version-check -r (Join-Path $sourceRoot 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw '依赖安装失败。' }
        $buildPython = $venvPython
    } elseif (Test-Path -LiteralPath $venvPython) {
        $buildPython = $venvPython
    } else {
        $buildPython = $Python
    }
    foreach ($relative in @('launcher.py', 'launcher_en.py', 'app\bin\gifsicle.exe', 'app\assets\app.ico', 'GIF轻压.spec')) {
        if (-not (Test-Path -LiteralPath (Join-Path $sourceRoot $relative))) { throw "缺少构建文件：$relative" }
    }
    New-Item -ItemType Directory -Force -Path $outputRoot | Out-Null
    $env:GIFLIGHT_BUNDLE_MODE = if ($Onedir) { 'onedir' } else { 'onefile' }
    $editions = if ($Language -eq 'both') { @('en', 'zh') } else { @($Language) }
    foreach ($edition in $editions) {
        $env:GIFLIGHT_LANGUAGE = $edition.ToLowerInvariant()
        $name = if ($edition -eq 'en') { 'GIFLight' } else { 'GIF轻压' }
        Write-Host "Building $name..."
        $buildArgs = @(
            '-m', 'PyInstaller', '--noconfirm', '--clean',
            '--distpath', $outputRoot, '--workpath', (Join-Path $sourceRoot "build\$edition"),
            (Join-Path $sourceRoot 'GIF轻压.spec')
        )
        & $buildPython @buildArgs
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 打包失败。' }
        $verificationArgs = @('-X', 'utf8', (Join-Path $sourceRoot 'verify_bundle.py'))
        if ($Onedir) {
            $verificationArgs += @((Join-Path $outputRoot $name), '--onedir')
        } else {
            $verificationArgs += (Join-Path $outputRoot "$name.exe")
        }
        & $buildPython @verificationArgs
        if ($LASTEXITCODE -ne 0) { throw '打包内容验证失败。' }
    }
    $docs = Join-Path $sourceRoot 'docs'
    if (Test-Path -LiteralPath $docs) {
        $docOutput = Join-Path $outputRoot 'docs'
        New-Item -ItemType Directory -Force -Path $docOutput | Out-Null
        foreach ($item in Get-ChildItem -LiteralPath $docs) {
            Copy-Item -LiteralPath $item.FullName -Destination $docOutput -Recurse -Force
        }
    }
    Copy-Item -LiteralPath (Join-Path $sourceRoot 'LICENSE.txt') -Destination (Join-Path $outputRoot 'LICENSE.txt') -Force
    $licenseOutput = Join-Path $outputRoot 'licenses'
    New-Item -ItemType Directory -Force -Path $licenseOutput | Out-Null
    foreach ($licenseItem in Get-ChildItem -LiteralPath (Join-Path $sourceRoot 'third_party\licenses')) {
        Copy-Item -LiteralPath $licenseItem.FullName -Destination $licenseOutput -Recurse -Force
    }
    Write-Host "构建完成：$outputRoot"
} finally {
    $env:GIFLIGHT_BUNDLE_MODE = $savedMode
    $env:GIFLIGHT_LANGUAGE = $savedLanguage
    Pop-Location
}
