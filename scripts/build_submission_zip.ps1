param(
    [string]$Output = ""
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($Output)) {
    $Output = ([string][char]0x7A0B) + ([string][char]0x5E8F) + ".zip"
}

$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$stageRoot = Join-Path $root ".submission_build"
$stage = Join-Path $stageRoot "程序"
$zipPath = Join-Path $root $Output

$excludedDirs = @(
    ".git",
    ".submission_build",
    ".submission_check",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tmp_test",
    "logs",
    "result",
    "reports",
    "data",
    "正式数据",
    "示例数据"
)

$excludedDirPatterns = @(
    "pytest-cache-files-*",
    "*.egg-info"
)

$excludedFileNames = @(
    ".env",
    ".DS_Store",
    "settings.yaml",
    "文件树.txt",
    "程序.zip"
)

$excludedExtensions = @(
    ".pyc",
    ".pyo",
    ".log",
    ".db",
    ".sqlite",
    ".pdf",
    ".xlsx",
    ".xls",
    ".csv",
    ".jpg",
    ".jpeg",
    ".png",
    ".zip"
)

function Test-ExcludedPath {
    param([string]$RelativePath)

    $parts = $RelativePath -split '[\\/]'
    foreach ($part in $parts) {
        if ($excludedDirs -contains $part) {
            return $true
        }
        foreach ($pattern in $excludedDirPatterns) {
            if ($part -like $pattern) {
                return $true
            }
        }
    }

    $name = Split-Path -Leaf $RelativePath
    if ($excludedFileNames -contains $name) {
        return $true
    }

    $ext = [IO.Path]::GetExtension($name)
    if ($excludedExtensions -contains $ext) {
        return $true
    }

    if ($ext -eq ".md" -and $RelativePath -ne "README.md") {
        return $true
    }

    if ($ext -eq ".txt" -and $RelativePath -ne "requirements.txt") {
        return $true
    }

    return $false
}

if (Test-Path -LiteralPath $stageRoot) {
    Remove-Item -LiteralPath $stageRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $stage | Out-Null

$files = Get-ChildItem -LiteralPath $root -Recurse -Force -File -ErrorAction SilentlyContinue
foreach ($file in $files) {
    if (-not $file.FullName.StartsWith($root + [IO.Path]::DirectorySeparatorChar)) {
        continue
    }
    $relative = $file.FullName.Substring($root.Length + 1)
    if (Test-ExcludedPath $relative) {
        continue
    }

    $target = Join-Path $stage $relative
    $targetDir = Split-Path -Parent $target
    if (-not (Test-Path -LiteralPath $targetDir)) {
        New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $file.FullName -Destination $target -Force
}

foreach ($dir in @("问题二\result", "问题三\result", "问题二\logs", "问题三\logs")) {
    New-Item -ItemType Directory -Path (Join-Path $stage $dir) -Force | Out-Null
}

if (Test-Path -LiteralPath $zipPath) {
    Remove-Item -LiteralPath $zipPath -Force
}

Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zipPath -Force
Write-Host "Created $zipPath"
