# B 엑셀 밀어넣기 예약 작업을 한 번 등록한다 (가장 높은 권한, 손으로 부를 때만 돈다).
# 관리자 PowerShell 이 아니어도 된다 — 등록하는 사람의 권한으로 '높은 권한' 작업이 만들어진다.
$py = 'C:\Users\user\AppData\Local\Programs\Python\Python313\pythonw.exe'
$act = New-ScheduledTaskAction -Execute $py -Argument '"D:\프로그램2\꾀꼬리\busyardapp\tools\b_push.py"' -WorkingDirectory 'D:\프로그램2\꾀꼬리\busyardapp\tools'
$pri = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName 'B밀어넣기' -Action $act -Principal $pri -Settings $set -Force | Out-Null
"등록했습니다: $((Get-ScheduledTask B밀어넣기).Principal.RunLevel)"
