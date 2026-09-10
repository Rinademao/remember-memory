# check-atoms.ps1 — L1 atoms health check. (v2.1)
# Read-only. Verifies last_covered cursor, chatlog backlog, atom counts, and source tags.
# Exit code: 0 = healthy (warnings allowed), 1 = hard issues.
. "$PSScriptRoot\remember-common.ps1"

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$personaTargetMin = 8
$personaTargetMax = 15
$personaHardMax   = 20
$episodicTargetMin = 5
$episodicTargetMax = 10
$episodicHardMax   = 15

$errors = New-Object System.Collections.ArrayList
$warns  = New-Object System.Collections.ArrayList
function Add-Err([string]$m) { [void]$errors.Add($m) }
function Add-Warn([string]$m) { [void]$warns.Add($m) }

$lastCovered = $null
if (-not (Test-Path $Script:DistillMetaFile)) {
    Add-Warn "缺少 distill-meta.md（尚未启用 distill 或路径不对）: $($Script:DistillMetaFile)"
} else {
    $metaRaw = Get-Content -LiteralPath $Script:DistillMetaFile -Raw -Encoding UTF8
    if ($metaRaw -match '(?m)^\s*-\s*last_covered:\s*(\d{8})') {
        $lastCovered = $Matches[1]
    } elseif ($metaRaw -match '已覆盖[^\r\n]*?(20\d{6})') {
        $dates = [regex]::Matches($metaRaw, '20\d{6}') | ForEach-Object { $_.Value }
        if ($dates) {
            $lastCovered = ($dates | Sort-Object | Select-Object -Last 1)
            Add-Warn "无 last_covered 行，fallback 抓到 $lastCovered；请在 distill-meta 写一行 last_covered: $lastCovered"
        }
    } else {
        Add-Err "distill-meta.md 里找不到 last_covered，也解析不出已覆盖日期"
    }
}

$backlogCount = 0
$backlogKB = 0
if ($lastCovered -and (Test-Path $Script:ChatlogRoot)) {
    $backlogFiles = @(Get-ChildItem -LiteralPath $Script:ChatlogRoot -Recurse -File -Filter '*_auto.md' -ErrorAction SilentlyContinue |
        Where-Object { $_.Directory.Name -match '^\d{8}$' -and $_.Directory.Name -gt $lastCovered })
    $backlogCount = $backlogFiles.Count
    if ($backlogCount -gt 0) {
        $backlogKB = [math]::Round(($backlogFiles | Measure-Object Length -Sum).Sum / 1KB)
    }
}

$persona = New-Object System.Collections.ArrayList
$episodic = New-Object System.Collections.ArrayList
$section = ''
if (-not (Test-Path $Script:AtomsFile)) {
    Add-Warn "atoms.md 不存在（L1 未启用或尚未蒸馏）: $($Script:AtomsFile)"
} else {
    foreach ($line in Get-Content -LiteralPath $Script:AtomsFile -Encoding UTF8) {
        if ($line -match '^\s*##\s*persona') { $section = 'persona'; continue }
        if ($line -match '^\s*##\s*episodic') { $section = 'episodic'; continue }
        if ($line -match '^\s*##\s*') { $section = ''; continue }
        if ($line -match '^\s*-\s*\[(\d+)\]\s*(.+)$') {
            $pri = [int]$Matches[1]
            $body = $Matches[2].Trim()
            $hasSource = ($body -match '`\(源\s|源\s*\d{4}')
            $item = [PSCustomObject]@{ Priority = $pri; Body = $body; HasSource = $hasSource }
            switch ($section) {
                'persona' { [void]$persona.Add($item) }
                'episodic' { [void]$episodic.Add($item) }
            }
        }
    }
}

$pCount = $persona.Count
$eCount = $episodic.Count

if ($pCount -gt $personaHardMax) {
    Add-Err "persona 超硬上限: $pCount > $personaHardMax（目标 $personaTargetMin–$personaTargetMax）"
} elseif ($pCount -gt $personaTargetMax) {
    Add-Warn "persona 超目标区: $pCount > $personaTargetMax（硬上限 $personaHardMax）"
} elseif ($pCount -gt 0 -and $pCount -lt $personaTargetMin) {
    Add-Warn "persona 偏少: $pCount < $personaTargetMin（长期未蒸或只出不进）"
}

if ($eCount -gt $episodicHardMax) {
    Add-Err "episodic 超硬上限: $eCount > $episodicHardMax（目标 $episodicTargetMin–$episodicTargetMax）"
} elseif ($eCount -gt $episodicTargetMax) {
    Add-Warn "episodic 超目标区: $eCount > $episodicTargetMax（硬上限 $episodicHardMax）"
} elseif ($eCount -gt 0 -and $eCount -lt $episodicTargetMin) {
    Add-Warn "episodic 偏少: $eCount < $episodicTargetMin（长期未蒸或只出不进）"
}

foreach ($item in $persona) {
    if (-not $item.HasSource) {
        Add-Err "persona 缺来源: $($item.Body.Substring(0, [Math]::Min(36, $item.Body.Length)))…"
    }
    if ($item.Priority -lt 50) {
        Add-Warn "persona 优先级 <50: [$($item.Priority)] …"
    }
}
foreach ($item in $episodic) {
    if (-not $item.HasSource) {
        Add-Err "episodic 缺来源: $($item.Body.Substring(0, [Math]::Min(36, $item.Body.Length)))…"
    }
    if ($item.Priority -lt 60) {
        Add-Warn "episodic 优先级 <60: [$($item.Priority)] …"
    }
}

Write-Host '=== check-atoms ==='
Write-Host ("atoms          : {0}" -f $Script:AtomsFile)
Write-Host ("distill-meta   : {0}" -f $(if ($lastCovered) { "last_covered=$lastCovered" } else { '(无游标)' }))
Write-Host ("积压(>游标)    : {0} 档 / {1} KB  (阈值 {2}KB 或 {3}档)" -f $backlogCount, $backlogKB, [int]$Script:Config.distillKBThreshold, [int]$Script:Config.distillCountThreshold)
Write-Host ("persona        : {0} 条  (目标 {1}-{2}, 硬上限 {3})" -f $pCount, $personaTargetMin, $personaTargetMax, $personaHardMax)
Write-Host ("episodic       : {0} 条  (目标 {1}-{2}, 硬上限 {3})" -f $eCount, $episodicTargetMin, $episodicTargetMax, $episodicHardMax)

if ($warns.Count -gt 0) {
    Write-Host ''
    Write-Host 'WARN:'
    $warns | ForEach-Object { Write-Host ("  - " + $_) }
}
if ($errors.Count -gt 0) {
    Write-Host ''
    Write-Host 'ERROR:'
    $errors | ForEach-Object { Write-Host ("  - " + $_) }
}

Write-Host ''
if ($errors.Count -eq 0) {
    Write-Host 'OK'
    exit 0
} else {
    Write-Host ("FAIL ({0})" -f $errors.Count)
    exit 1
}
