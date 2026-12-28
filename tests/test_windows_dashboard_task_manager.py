"""Проверки правил управления задачей без изменения планировщика Windows."""
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(sys.platform != 'win32' or not shutil.which('pwsh'), reason='Нужен PowerShell 7 на Windows')
def test_task_policy_rejects_foreign_and_running_tasks(tmp_path):
    command = r'''
$ErrorActionPreference = 'Stop'
. $env:POLICY
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$project = $env:PROJECT
$task = [pscustomobject]@{
    Description = 'Локальная панель Steam Cart Manager без бота и ASF'; State = 'Ready'
    Principal = [pscustomobject]@{ UserId = $identity.User.Value; LogonType = 'Interactive'; RunLevel = 'Limited' }
    Actions = @([pscustomobject]@{ Execute = 'C:\Python\pythonw.exe'; WorkingDirectory = $project;
        Arguments = '"' + (Join-Path $project 'dashboard_service.py') + '" --data-dir "x" --token-file "y" --port 8765' })
}
function Must-Fail($block) {
    $failed = $false
    try { & $block | Out-Null } catch { $failed = $true }
    if (-not $failed) { throw 'Ожидался отказ' }
}
$sid = $identity.User.Value
$name = $identity.Name
$results = @()
$results += Get-DashboardTaskPlan Status $null $project $sid $name
$results += Get-DashboardTaskPlan Register $null $project $sid $name
$results += Get-DashboardTaskPlan Status $task $project $sid $name
$results += Get-DashboardTaskPlan Remove $task $project $sid $name
$task.Principal.UserId = ($name -split '\\')[-1]
if (-not (Test-DashboardTaskOwnership $task $project $sid $name)) { throw 'Не распознано имя пользователя Windows' }
Must-Fail { Get-DashboardTaskPlan Register $task $project $sid $name }
$task.State = 'Running'
Must-Fail { Get-DashboardTaskPlan Remove $task $project $sid $name }
$task.State = 'Ready'
$task.Actions[0].Execute = 'C:\Python\python.exe'
$results += Get-DashboardTaskPlan Status $task $project $sid $name
Must-Fail { Get-DashboardTaskPlan Remove $task $project $sid $name }
Must-Fail { Get-DashboardTaskPlan Register $task $project $sid $name }
$task.Actions[0].Execute = 'C:\Python\pythonw.exe'
$task.Actions[0].Arguments += ' --extra'
Must-Fail { Get-DashboardTaskPlan Remove $task $project $sid $name }
$task.Actions[0].Arguments = $task.Actions[0].Arguments -replace ' --extra$', ''
$task.Principal.UserId = 'S-1-5-18'
Must-Fail { Get-DashboardTaskPlan Remove $task $project $sid $name }
ConvertTo-Json -InputObject $results -Compress
'''
    encoded = base64.b64encode(command.encode('utf-16le')).decode('ascii')
    env = {**os.environ, 'POLICY': str(ROOT / 'scripts/windows_dashboard_task_policy.ps1'),
           'PROJECT': str(tmp_path / 'project with spaces')}
    result = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                            env=env, capture_output=True, encoding='utf-8', timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ['Не зарегистрирована', 'Register', 'Ready', 'Remove',
                                        'Чужая или изменённая задача']


@pytest.mark.skipif(sys.platform != 'win32' or not shutil.which('pwsh'), reason='Нужен PowerShell 7 на Windows')
def test_generated_definition_is_recognized_without_registration(tmp_path):
    project = tmp_path / 'project with spaces'
    project.mkdir()
    for name in ('dashboard_service.py', 'run_dashboard.py'):
        (project / name).touch()
    token = tmp_path / 'token.txt'
    token.write_text('synthetic', encoding='ascii')
    python = Path(sys.executable).with_name('pythonw.exe')
    if not python.is_file():
        pytest.skip('pythonw.exe недоступен')
    command = r'''
$ErrorActionPreference = 'Stop'
. $env:POLICY
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$definition = & $env:DEFINITION -PythonPath $env:PYTHONW -DataDirectory $env:DATA -TokenFile $env:TOKEN -ProjectDirectory $env:PROJECT
if (-not (Test-DashboardTaskOwnership $definition $env:PROJECT $identity.User.Value $identity.Name)) { throw 'Описание задачи не распознано' }
'''
    encoded = base64.b64encode(command.encode('utf-16le')).decode('ascii')
    env = {**os.environ, 'POLICY': str(ROOT / 'scripts/windows_dashboard_task_policy.ps1'),
           'DEFINITION': str(ROOT / 'scripts/new_windows_dashboard_task.ps1'), 'PROJECT': str(project),
           'DATA': str(tmp_path), 'TOKEN': str(token), 'PYTHONW': str(python)}
    result = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                            env=env, capture_output=True, encoding='utf-8', timeout=30)
    assert result.returncode == 0, result.stderr
