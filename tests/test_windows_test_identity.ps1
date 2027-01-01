$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts/windows_test_identity.ps1')
$a = 'a' * 64
$b = 'b' * 64
$c = 'c' * 64
if (Test-DistinctInstalledVersion $a $a $b $b) { throw 'Один установщик ошибочно подтверждает откат.' }
if (-not (Test-DistinctInstalledVersion $a $b $b $c)) { throw 'Разные EXE не подтверждены.' }
$rejected = $false
try { $null = Test-DistinctInstalledVersion $a $b $c $c }
catch { $rejected = $_.Exception.Message -like '*одинаковый EXE*' }
if (-not $rejected) { throw 'Одинаковый EXE в разных установщиках не отклонён.' }
