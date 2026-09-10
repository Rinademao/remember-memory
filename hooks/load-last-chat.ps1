# load-last-chat.ps1 — SessionStart hook: inject L1 atoms + last-turn anchor (v2.1).
#
# Preferred path (atoms.md exists):
#   1. L1 atoms.md — distilled "what still matters" memory
#   2. Last user/assistant exchange — live scene anchor
#   3. 【蒸馏】 reminder when chatlog backlog after last_covered exceeds thresholds
#
# Fallback path (no atoms yet):
#   Previous behavior — inject latest 5 UNIQUE archives (dedup + truncate).
#
# Full chatlog archives stay on disk as storage; atoms are the distilled inject layer.
. "$PSScriptRoot\remember-common.ps1"

$out = New-Object System.Text.StringBuilder
$marker = $Script:Config.marker

# ---------------------------------------------------------------------------
# L1 atoms injection
# ---------------------------------------------------------------------------
$useAtoms = $false
if ($Script:AtomsFile -and (Test-Path $Script:AtomsFile)) {
    $atomsText = Get-Content -LiteralPath $Script:AtomsFile -Raw -Encoding UTF8
    if ($atomsText -and $atomsText.Trim().Length -gt 0) {
        $useAtoms = $true
        [void]$out.AppendLine("$marker L1 原子记忆：")
        [void]$out.Append($atomsText)
        [void]$out.AppendLine('')
    }
}

# ---------------------------------------------------------------------------
# Distill backlog check (only when atoms pipeline is active)
# ---------------------------------------------------------------------------
function Get-DistillBacklog {
    param(
        [string]$MetaPath,
        [string]$ChatlogRoot,
        [int]$KBThreshold,
        [int]$CountThreshold
    )
    $lastCovered = $null
    if (Test-Path $MetaPath) {
        $metaRaw = Get-Content -LiteralPath $MetaPath -Raw -Encoding UTF8
        if ($metaRaw -match '(?m)^\s*-\s*last_covered:\s*(\d{8})') {
            $lastCovered = $Matches[1]
        }
        elseif ($metaRaw -match '已覆盖[^\r\n]*?(20\d{6})') {
            $dates = [regex]::Matches($metaRaw, '20\d{6}') | ForEach-Object { $_.Value }
            if ($dates) { $lastCovered = ($dates | Sort-Object | Select-Object -Last 1) }
        }
    }
    if (-not $lastCovered) { return $null }

    $backlogFiles = @()
    if (Test-Path $ChatlogRoot) {
        $backlogFiles = @(Get-ChildItem -LiteralPath $ChatlogRoot -Recurse -File -Filter '*_auto.md' -ErrorAction SilentlyContinue |
            Where-Object { $_.Directory.Name -match '^\d{8}$' -and $_.Directory.Name -gt $lastCovered })
    }
    $count = $backlogFiles.Count
    $kb = if ($count -gt 0) { [math]::Round(($backlogFiles | Measure-Object Length -Sum).Sum / 1KB) } else { 0 }
    if ($kb -lt $KBThreshold -and $count -lt $CountThreshold) { return $null }
    return [PSCustomObject]@{ LastCovered = $lastCovered; Count = $count; KB = $kb }
}

if ($useAtoms) {
    $backlog = Get-DistillBacklog `
        -MetaPath $Script:DistillMetaFile `
        -ChatlogRoot $Script:ChatlogRoot `
        -KBThreshold ([int]$Script:Config.distillKBThreshold) `
        -CountThreshold ([int]$Script:Config.distillCountThreshold)
    if ($backlog) {
        [void]$out.AppendLine("$marker 蒸馏提醒：")
        [void]$out.AppendLine("未蒸馏积压约 $($backlog.KB)KB / $($backlog.Count) 档（游标 last_covered=$($backlog.LastCovered) 之后）。")
        [void]$out.AppendLine('本回合先执行 distill skill：读 distill-meta 跳过已覆盖 → 蒸馏新档 → 写 atoms.md → 更新 last_covered → 再正常回话。不要向用户复诵过程。')
        [void]$out.AppendLine('')
    }
}

# ---------------------------------------------------------------------------
# Last-turn anchor (atoms path) OR last-5 archives (fallback)
# ---------------------------------------------------------------------------
function Get-LastExchange {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return $null }
    $lines = @(Get-Content -LiteralPath $Path -Encoding UTF8)
    $blocks = New-Object System.Collections.ArrayList
    $current = $null
    foreach ($line in $lines) {
        if ($line -match '^\*\*(User|Assistant[^*]*)\*\*') {
            $name = $Matches[1].Trim()
            if ($name -eq 'User') { $speaker = 'User' }
            else { $speaker = $Script:Config.personaName }
            $current = [PSCustomObject]@{ speaker = $speaker; lines = New-Object System.Collections.ArrayList }
            [void]$blocks.Add($current)
        }
        elseif ($current) {
            if ($line -notmatch '^\[msg:') { [void]$current.lines.Add($line) }
        }
    }
    if ($blocks.Count -eq 0) { return $null }

    $lastUser = -1
    for ($i = 0; $i -lt $blocks.Count; $i++) {
        if ($blocks[$i].speaker -eq 'User') { $lastUser = $i }
    }
    if ($lastUser -ge 0 -and ($lastUser + 1) -lt $blocks.Count) {
        $assistantBlock = $blocks[$lastUser + 1]
        if ($assistantBlock.speaker -ne 'User') {
            return [PSCustomObject]@{
                userText = ($blocks[$lastUser].lines -join "`n").Trim()
                assistantText = ($assistantBlock.lines -join "`n").Trim()
                assistantName = $assistantBlock.speaker
            }
        }
    }
    $last = $blocks[$blocks.Count - 1]
    if ($last.speaker -eq 'User') {
        return [PSCustomObject]@{ userText = ($last.lines -join "`n").Trim(); assistantText = ''; assistantName = '' }
    }
    return [PSCustomObject]@{ userText = ''; assistantText = ($last.lines -join "`n").Trim(); assistantName = $last.speaker }
}

if ($useAtoms) {
    $anchorPath = $null
    if ((Test-Path $Script:PendingFile) -and ((Get-Item $Script:PendingFile).Length -gt 0)) {
        $anchorPath = $Script:PendingFile
    } else {
        $indexFile = Join-Path $Script:ChatlogRoot 'CHATLOG_INDEX.md'
        if (Test-Path $indexFile) {
            $last5line = (Get-Content $indexFile -Encoding UTF8 | Where-Object { $_ -match '^last5:' } | Select-Object -First 1)
            if ($last5line) {
                $first = (($last5line -replace '^last5:\s*', '') -split ', ' | Where-Object { $_ } | Select-Object -First 1)
                if ($first) {
                    $full = Join-Path $Script:ChatlogRoot $first
                    if (Test-Path $full) { $anchorPath = $full }
                }
            }
        }
        if (-not $anchorPath) {
            $anchorPath = Get-ChildItem $Script:ChatlogRoot -Recurse -Filter '*_auto.md' -ErrorAction SilentlyContinue |
                          Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1 -ExpandProperty FullName
        }
    }

    if ($anchorPath) {
        $exchange = Get-LastExchange -Path $anchorPath
        if ($exchange -and ($exchange.userText -or $exchange.assistantText)) {
            [void]$out.AppendLine("$marker 上一轮：")
            if ($exchange.userText) { [void]$out.AppendLine("User: $($exchange.userText)") }
            if ($exchange.assistantText) {
                $who = if ($exchange.assistantName) { $exchange.assistantName } else { $Script:Config.personaName }
                [void]$out.AppendLine("${who}: $($exchange.assistantText)")
            }
            [void]$out.AppendLine('')
        }
    }

    if ($out.Length -eq 0) { exit 0 }
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output $out.ToString()
    exit 0
}

# ---- fallback: inject latest 5 unique archives (pre-L1 behavior) ----
$indexFile = Join-Path $Script:ChatlogRoot 'CHATLOG_INDEX.md'
$files = @()
$seen = @{}
if (Test-Path $indexFile) {
    $last5line = (Get-Content $indexFile -Encoding UTF8 | Where-Object { $_ -match '^last5:' } | Select-Object -First 1)
    if ($last5line) {
        foreach ($p in (($last5line -replace '^last5:\s*', '') -split ', ' | Where-Object { $_ })) {
            $full = Join-Path $Script:ChatlogRoot $p
            if (Test-Path $full) { $files += Get-Item $full; $seen[$full] = $true }
        }
    }
}
if ($files.Count -lt 5) {
    $all = Get-ChildItem $Script:ChatlogRoot -Recurse -Filter *.md -ErrorAction SilentlyContinue |
           Where-Object { $_.Name -ne '_pending.md' -and $_.Name -ne 'CHATLOG_INDEX.md' } |
           Sort-Object LastWriteTimeUtc -Descending
    foreach ($f in $all) {
        if ($files.Count -ge 5) { break }
        if (-not $seen[$f.FullName]) { $files += $f; $seen[$f.FullName] = $true }
    }
}
if ($files.Count -eq 0) { exit 0 }

$seenHash = @{}
$chosen = @()
foreach ($f in $files) {
    $content = Get-Content $f.FullName -Raw -Encoding UTF8
    if ($content.Length -lt 300) { continue }
    $h = Get-ArchiveHash $content
    if ($h -and $seenHash[$h]) { continue }
    if ($h) { $seenHash[$h] = $true }
    $chosen += [PSCustomObject]@{ File = $f; Content = $content }
}
if ($chosen.Count -eq 0) { exit 0 }

[void]$out.AppendLine("$marker 已载入最近 $($chosen.Count) 份记忆存档：")
foreach ($c in $chosen) {
    [void]$out.AppendLine('')
    [void]$out.AppendLine("════ $($c.File.FullName) ════")
    $content = $c.Content
    if ($content.Length -le 20000) {
        [void]$out.Append($content)
    } else {
        [void]$out.AppendLine($content.Substring(0, 15000))
        [void]$out.AppendLine('')
        [void]$out.AppendLine('[中间已省略]')
        [void]$out.AppendLine('')
        [void]$out.Append($content.Substring($content.Length - 5000))
    }
    [void]$out.AppendLine('')
}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Output $out.ToString()
exit 0
