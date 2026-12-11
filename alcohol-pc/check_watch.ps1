# 끊김 판정 시험 — 실패하는지 먼저 보고, 통과해야 배포한다.  powershell -NoProfile -ExecutionPolicy Bypass -File alcohol-pc\check_watch.ps1
. (Join-Path $PSScriptRoot 'watch.ps1') -NoRun
$fail = 0
function Expect($name, $cond) { if ($cond) { "ok   $name" } else { "FAIL $name"; $script:fail++ } }
function Row($emp, $cnt, $res, $ageSec, $now) {
    [pscustomobject]@{ empid = $emp; count = "$cnt"; result = $res; empname = "이름$emp"
        createdate = $now.AddSeconds(-$ageSec).ToString('yyyy-MM-ddTHH:mm:ss') + '.000+0000' }
}
$now = [DateTime]::UtcNow
function NewSt { @{ Click = @{}; Told = @{} } }

# 1) 찰칵 뒤 13초 넘게 완료 없음 → 알림
$st = NewSt; $rows = @(Row 'a' 1 'R' 20 $now); $ph = @{ 'a|1' = @('로그인') }
[void](Get-Alarms $rows $ph $now.AddSeconds(-14) $st)        # 14초 전에 찰칵을 처음 봤다고 친다
Expect '찰칵 13초 지나 완료 없음 → 알림' ((Get-Alarms $rows $ph $now $st).Count -eq 1)
Expect '같은 회차는 두 번 알리지 않음'   ((Get-Alarms $rows $ph $now $st).Count -eq 0)

# 2) 정상: 찰칵 뒤 측정완료 사진이 나옴 → 알리지 않음
$st = NewSt; $ph = @{ 'a|1' = @('로그인', '측정완료') }
[void](Get-Alarms $rows $ph $now.AddSeconds(-14) $st)
Expect '측정완료 사진 있으면 조용' ((Get-Alarms $rows $ph $now $st).Count -eq 0)

# 3) 정상: 결과 Y
$st = NewSt; $ph = @{ 'a|1' = @('로그인') }
[void](Get-Alarms @(Row 'a' 1 'R' 20 $now) $ph $now.AddSeconds(-14) $st)
Expect '결과 Y 면 조용' ((Get-Alarms @(Row 'a' 1 'Y' 20 $now) $ph $now $st).Count -eq 0)

# 4) 아직 13초 안 됨 → 조용 (오래 부는 정상 사람에게 울리면 안 된다)
$st = NewSt; $ph = @{ 'a|1' = @('로그인') }
[void](Get-Alarms $rows $ph $now.AddSeconds(-5) $st)
Expect '찰칵 5초 전이면 조용' ((Get-Alarms $rows $ph $now $st).Count -eq 0)

# 5) 이미 다시 찍음(2회차 있음) → 1회차는 알리지 않음
$st = NewSt; $ph = @{ 'a|1' = @('로그인') }
$rows2 = @((Row 'a' 1 'R' 30 $now), (Row 'a' 2 'R' 3 $now))
[void](Get-Alarms $rows2 $ph $now.AddSeconds(-14) $st)
Expect '다시 찍었으면 1회차는 조용' ((Get-Alarms $rows2 $ph $now $st).Count -eq 0)

# 6) 찰칵이 아예 없이 음악만(에러 A) → 알리지 않음 (카드를 다시 찍으면 됨)
$st = NewSt
Expect '찰칵 없음(에러 A)은 조용' ((Get-Alarms @(Row 'a' 1 'R' 40 $now) @{} $now $st).Count -eq 0)

# 7) 미측정 사진 → 즉시 알림
$st = NewSt
Expect "'미측정' 이면 즉시 알림" ((Get-Alarms @(Row 'a' 1 'R' 10 $now) @{ 'a|1' = @('로그인', '미측정') } $now $st).Count -eq 1)

# 8) 켤 때 몰려온 오래된 회차(90초 넘음) → 조용
$st = NewSt; $ph = @{ 'a|1' = @('로그인') }
[void](Get-Alarms @(Row 'a' 1 'R' 200 $now) $ph $now.AddSeconds(-14) $st)
Expect '90초 지난 옛 회차는 조용' ((Get-Alarms @(Row 'a' 1 'R' 200 $now) $ph $now $st).Count -eq 0)

# 9) 측정 프로그램 로그 즉시 판정 (2026-11-13 실제 로그 모양)
function Run-Log($lines) { $st = @{ Pending = $false; Fired = $false }; $o = @(); foreach ($l in $lines) { $r = Step-AppLog $l $st; if ($r -and $r -ne 'NEW') { $o += $r } }; return , $o }
$ready = 'bytes6 05 readySoundPlayRunFlag SoundPlay.Ready bytes6 :'
Expect '정상(찰칵→측정완료→닫힘)은 조용'   ((Run-Log @($ready, '로그인캡처 끝', '측정완료캡처 시작', 'Close MainWindow')).Count -eq 0)
Expect '찰칵 뒤 0x81 에러 → 즉시 경보'      ((Run-Log @($ready, '로그인캡처 끝', '0x81 음주측정기 에러 bytes25 :', 'Close MainWindow')).Count -eq 1)
Expect '찰칵 뒤 완료 없이 창 닫힘 → 경보'   ((Run-Log @($ready, '로그인캡처 끝', 'Close MainWindow')).Count -eq 1)
Expect '에러 뒤 닫힘은 두 번 울리지 않음'   ((Run-Log @($ready, '로그인캡처 끝', '0x81 음주측정기 에러 bytes25 :', 'Close MainWindow')).Count -eq 1)
Expect '찰칵 전(준비 중) 에러·닫힘은 조용'  ((Run-Log @($ready, '0x81 음주측정기 에러 bytes25 :', 'Close MainWindow')).Count -eq 0)

Expect '미측정캡처는 창이 닫히기 전에 경보'  ((Run-Log @($ready, '로그인캡처 끝', '미측정캡처 시작')).Count -eq 1)
Expect '미측정 뒤 닫힘은 두 번 울리지 않음'  ((Run-Log @($ready, '로그인캡처 끝', '미측정캡처 시작', '미측정캡처 끝', 'Close MainWindow')).Count -eq 1)
# 10) 닿지 않는 NAS 를 확인해도 2.5초 안에 돌아와야 한다 (경보가 같이 멈추면 안 된다 — 11-14 04:16 에 3분 늦은 일)
$sw = [Diagnostics.Stopwatch]::StartNew()
$c = New-Object Net.Sockets.TcpClient; $ar = $c.BeginConnect('192.168.35.250', 445, $null, $null); [void]$ar.AsyncWaitHandle.WaitOne(1500); $c.Close()
Expect '닿지 않는 주소 확인이 2.5초 안에 끝남' ($sw.Elapsed.TotalSeconds -lt 2.5)

# 11) 깨진 이름 복구 (서버가 UTF-8 을 Latin-1 로 읽히게 보낼 때)
$garbled = [Text.Encoding]::GetEncoding(28591).GetString([Text.Encoding]::UTF8.GetBytes('이헌진'))
Expect '깨진 이름을 되돌림'            ((Fix-Name $garbled) -eq '이헌진')
Expect '멀쩡한 이름은 그대로'          ((Fix-Name '이헌진') -eq '이헌진')

# 10) 화면 문구로 판정: '측정대기중...' 이 10초 넘게 그대로면 한 번만
$t0 = Get-Date; $ss = @{ StallSince = $null; StallFired = $false }
Expect '대기중 처음 봄 → 조용'             ($null -eq (Step-Stall '측정대기중...' $t0 $ss))
Expect '대기중 4초 → 조용'                 ($null -eq (Step-Stall '측정대기중...' $t0.AddSeconds(4) $ss))
Expect '대기중 5초 그대로 → 경보'          ($null -ne (Step-Stall '금일측정정보 | 측정대기중...' $t0.AddSeconds(5) $ss))
Expect '같은 멈춤은 두 번 알리지 않음'     ($null -eq (Step-Stall '측정대기중...' $t0.AddSeconds(20) $ss))
$ss = @{ StallSince = $null; StallFired = $false }
[void](Step-Stall '측정대기중...' $t0 $ss)
Expect '8초 뒤 불어주세요로 바뀌면 조용'   ($null -eq (Step-Stall '측정기에 불어주세요.' $t0.AddSeconds(8) $ss))
Expect '바뀐 뒤 다시 대기중이면 처음부터'  ($null -eq (Step-Stall '측정대기중...' $t0.AddSeconds(12) $ss) -and $null -eq (Step-Stall '측정대기중...' $t0.AddSeconds(14) $ss))

# 11) '측정기에 불어주세요.' 가 18초 넘게 그대로 (정현철 1차)
$bs = @{ StallSince = $null; StallFired = $false }; $b0 = Get-Date
Expect '불어주세요 처음 봄 → 조용'              ($null -eq (Step-Stall '측정기에 불어주세요.' $b0 $bs '불어주세요' 18 'x'))
Expect '불어주세요 11초(정상 중 가장 긴 것) → 조용' ($null -eq (Step-Stall '측정기에 불어주세요.' $b0.AddSeconds(11) $bs '불어주세요' 18 'x'))
Expect '불어주세요 18초 그대로 → 경보'          ((Step-Stall '측정기에 불어주세요.' $b0.AddSeconds(18) $bs '불어주세요' 18 'x') -eq 'x')
Expect '같은 멈춤은 두 번 알리지 않음'          ($null -eq (Step-Stall '측정기에 불어주세요.' $b0.AddSeconds(30) $bs '불어주세요' 18 'x'))
$bs = @{ StallSince = $null; StallFired = $false }
[void](Step-Stall '측정기에 불어주세요.' $b0 $bs '불어주세요' 18 'x')
Expect '15초 뒤 측정중으로 바뀌면 조용'         ($null -eq (Step-Stall '측정중.' $b0.AddSeconds(15) $bs '불어주세요' 18 'x'))

# 12) 사이렌(삐뽀삐뽀) WAV — 1초, 올바른 WAV 머리
$sw = New-SirenBytes
Expect '사이렌은 RIFF/WAVE 머리를 가진다'      ([Text.Encoding]::ASCII.GetString($sw, 0, 4) -eq 'RIFF' -and [Text.Encoding]::ASCII.GetString($sw, 8, 4) -eq 'WAVE')
Expect '사이렌 길이 약 1초(0.25초×4음, 22050Hz·16비트·모노)' ($sw.Length -eq 44 + 4 * [int](22050 * 0.25) * 2)
Expect '사이렌은 소리가 있다(전부 0이 아님)'     ((($sw[100..400] | Measure-Object -Maximum).Maximum) -gt 0)

# 13) 무한 음악이 안 풀리면 15초마다 다시, 최대 3번 (자리를 비운 사이)
$rs = @{ StallSince = $null; StallFired = $false }; $r0 = Get-Date; $m = "x"
[void](Step-Stall '측정대기중...' $r0 $rs '측정대기중' 5 $m 15 3)
Expect '5초에 첫 안내'                        ((Step-Stall '측정대기중...' $r0.AddSeconds(5) $rs '측정대기중' 5 $m 15 3) -eq $m)
Expect '그 뒤 14초 안엔 다시 안 한다'         ($null -eq (Step-Stall '측정대기중...' $r0.AddSeconds(18) $rs '측정대기중' 5 $m 15 3))
Expect '15초 지나면 한 번 더'                 ((Step-Stall '측정대기중...' $r0.AddSeconds(20) $rs '측정대기중' 5 $m 15 3) -eq $m)
Expect '또 15초 지나면 세 번째'               ((Step-Stall '측정대기중...' $r0.AddSeconds(35) $rs '측정대기중' 5 $m 15 3) -eq $m)
Expect '세 번이 끝이다(네 번째는 없음)'       ($null -eq (Step-Stall '측정대기중...' $r0.AddSeconds(60) $rs '측정대기중' 5 $m 15 3))
[void](Step-Stall '측정기에 불어주세요.' $r0.AddSeconds(61) $rs '측정대기중' 5 $m 15 3)
[void](Step-Stall '측정대기중...' $r0.AddSeconds(62) $rs '측정대기중' 5 $m 15 3)
Expect '풀렸다가 또 멈추면 처음부터 다시 센다' ((Step-Stall '측정대기중...' $r0.AddSeconds(67) $rs '측정대기중' 5 $m 15 3) -eq $m)

# 14) 창 닫기 도구 — 진짜 창으로 (닫을 창·두고 볼 창)
Add-Type -AssemblyName System.Windows.Forms
$me = (Get-Process -Id $PID).ProcessName
$fa = New-Object Windows.Forms.Form; $fa.Text = 'main'; $fa.ShowInTaskbar = $false; $fa.Opacity = 0; $fa.Show()
$fb = New-Object Windows.Forms.Form; $fb.Text = '음주측정시스템'; $fb.ShowInTaskbar = $false; $fb.Opacity = 0; $fb.Show()
[Windows.Forms.Application]::DoEvents()
Expect '다른 프로세스 이름이면 아무것도 닫지 않는다' ([WinClose]::CloseByTitle('없는프로세스', 'main') -eq 0)
Expect "제목이 'main' 인 창 하나를 닫는다"           ([WinClose]::CloseByTitle($me, 'main') -eq 1)
for ($k = 0; $k -lt 20; $k++) { [Windows.Forms.Application]::DoEvents(); Start-Sleep -Milliseconds 25 }
Expect "닫힌 창은 사라졌다 (사람이 X 를 누른 것처럼)" ($fa.IsDisposed)
Expect "제목이 다른 창('음주측정시스템')은 그대로"   (-not $fb.IsDisposed -and $fb.Visible)
Expect '이미 닫혔으면 더 닫을 것이 없다'             ([WinClose]::CloseByTitle($me, 'main') -eq 0)
$fb.Close(); $fb.Dispose()

# 15) 무한 음악 = 찰칵 뒤 준비 신호(06)를 못 받음 (2026-11-26 김수열)
function Wait-Of($lines) { $st = @{ Pending = $false; Fired = $false; Waiting = $false }; foreach ($l in $lines) { [void](Step-AppLog $l $st) }; return $st.Waiting }
$ready = 'bytes6 05 readySoundPlayRunFlag SoundPlay.Ready bytes6 :'
Expect '찰칵 뒤 06 이 없으면 기다리는 중'        (Wait-Of @($ready, '로그인캡처 끝'))
Expect '★ 김수열: 다시 찍으며 06 이 오면 끝'      (-not (Wait-Of @($ready, '로그인캡처 끝', '.ctor MainWindow INSTANCE', 'bytes6 06 SoundPlay.Ready')))
Expect '바로 측정완료면 기다리는 중 아님'          (-not (Wait-Of @($ready, '로그인캡처 끝', '측정완료캡처 시작')))
Expect '창이 닫히면 기다리는 중 아님'              (-not (Wait-Of @($ready, '로그인캡처 끝', 'Close MainWindow')))
Expect '새 창(05)이 열리면 다시 처음부터'          (-not (Wait-Of @($ready, '로그인캡처 끝', $ready)))
Expect '찰칵 전에는 기다리는 중 아님'              (-not (Wait-Of @($ready)))

# 16) 뱅글뱅글: '측정대기중' 이 정해 둔 초 동안 계속 보이면 멈춤 (2026-11-27 서인호)
function Seq($list) { $q = [Collections.Queue]::new(); foreach ($v in $list) { $q.Enqueue($v) }; $last = $list[-1]; return { if ($q.Count) { $q.Dequeue() } else { $last } }.GetNewClosure() }
function Clock() { $c = @{ t = [datetime]'2026-11-27 04:00:00' }; return { $c.t = $c.t.AddSeconds(1); $c.t }.GetNewClosure() }
Expect '★ 계속 대기중이면 멈춤'                  (Watch-Waiting (Seq @('측정대기중...')) 4 0 (Clock))
Expect '2초 만에 불어주세요로 바뀌면 정상'        (-not (Watch-Waiting (Seq @('측정대기중...', '측정대기중...', '측정기에 불어주세요.')) 4 0 (Clock)))
Expect '카운터가 나오면 정상'                     (-not (Watch-Waiting (Seq @('측정대기중...', '| 10 | 측정기에 불어주세요.')) 4 0 (Clock)))
Expect '대기중이 아니면 바로 정상'                (-not (Watch-Waiting (Seq @('안전운행하세요.')) 4 0 (Clock)))
Expect '화면을 못 읽으면 알리지 않는다'          (-not (Watch-Waiting (Seq @('측정대기중...', '(창 없음)')) 4 0 (Clock)))

# 18) 2026-12-02 임헌정 무한 음악: 4초 알림 뒤 3초 더(합 7초) 계속 대기중이면 닫는다, 그 사이 불어주세요가 보이면 닫지 않는다
Expect '★ 7초까지 계속 대기중이면 닫는다'            ($WaitCloseSec -eq 7 -and (Watch-Waiting (Seq @('측정대기중...')) ($WaitCloseSec - $WaitSec) 0 (Clock)))
Expect '★ 5초째에 불어주세요가 보이면 닫지 않는다'    (-not (Watch-Waiting (Seq @('측정대기중...', '측정기에 불어주세요.')) ($WaitCloseSec - $WaitSec) 0 (Clock)))
Expect '★ 카운터가 돌면(다시 부는 사람) 닫지 않는다'  (-not (Watch-Waiting (Seq @('측정대기중...', '측정중.')) ($WaitCloseSec - $WaitSec) 0 (Clock)))

# 19) 2026-12-09 김광필: 7초를 '세기 시작한 때' 가 아니라 '측정대기중' 을 처음 본 때부터 센다
$t1 = [datetime]'2026-11-27 03:59:54'; $script:reads = 0
Expect '★ 처음 본 지 7초가 지났으면 화면을 한 번 더 보고 바로 멈춤'  ((Watch-Waiting { $script:reads++; '측정대기중...' } $WaitCloseSec 0 (Clock) $t1) -and $script:reads -eq 1)
Expect '★ 7초가 지났어도 지금 불어주세요면 닫지 않는다'            (-not (Watch-Waiting (Seq @('측정기에 불어주세요.')) $WaitCloseSec 0 (Clock) $t1))
$t0 = [datetime]'2026-12-09 04:50:04'; $rs = New-Remote
Update-Remote '측정대기중...' $t0 $rs; Update-Remote '측정대기중...' $t0.AddSeconds(2.6) $rs; Update-Remote '(읽기 실패: x)' $t0.AddSeconds(4) $rs; Update-Remote '측정대기중...' $t0.AddSeconds(5) $rs
Expect '★ 이어서 보이면 처음 본 때를 지킨다'        ($rs.Run -eq $t0)
Update-Remote '측정대기중...' $t0.AddSeconds(11) $rs
Expect '5초 넘게 못 봤으면 다시 센다'              ($rs.Run -eq $t0.AddSeconds(11))
Update-Remote '측정기에 불어주세요.' $t0.AddSeconds(12) $rs; Update-Remote '측정대기중...' $t0.AddSeconds(13) $rs
Expect '다른 화면이 한 번이라도 보이면 다시 센다'    ($rs.Run -eq $t0.AddSeconds(13))
Update-Remote '로그인' $t0.AddSeconds(14) $rs
Expect '멈춤 화면이 아니면 처음 본 때를 지운다'      ($null -eq $rs.Run)

# 20) 2026-12-11 절대규칙: B 가 근무 중이라고 알릴 때만, 그것도 21:30~06:30 에만 움직인다
$d = [datetime]'2026-12-12 21:30:00'
Expect '★ B 신호가 없으면 아무것도 안 한다'        (-not (Test-Duty $d ([DateTime]::MinValue)))
Expect '근무 시각 + 방금 온 신호면 움직인다'       (Test-Duty $d $d.AddSeconds(-30))
Expect '새벽 06:29 도 움직인다'                   (Test-Duty ([datetime]'2026-12-13 06:29') ([datetime]'2026-12-13 06:28'))
Expect '★ 06:30 이후는 신호가 와도 안 움직인다'    (-not (Test-Duty ([datetime]'2026-12-13 06:30') ([datetime]'2026-12-13 06:30')))
Expect '★ 낮에는 신호가 와도 안 움직인다'          (-not (Test-Duty ([datetime]'2026-12-11 12:00') ([datetime]'2026-12-11 12:00')))
Expect '신호가 3분 넘게 끊기면 멈춘다'             (-not (Test-Duty $d $d.AddMinutes(-4)))

# 17) 2026-12-01 B 에서 [프로그램 닫기]
$rs = New-Remote; $t0 = [datetime]'2026-12-01 05:00:00'
Update-Remote '측정기에 불어주세요.' $t0 $rs; Update-Remote '측정기에 불어주세요.' $t0.AddSeconds(9) $rs
Expect '9초까지는 묻지 않는다'                    ((Get-RemoteLine $rs $t0.AddSeconds(9) '가') -eq 'none')
Update-Remote '(읽기 실패: x)' $t0.AddSeconds(9.5) $rs; Update-Remote '측정기에 불어주세요.' $t0.AddSeconds(10) $rs
Expect '★ 10초 먹통이면 알려 준다 (못 읽은 번은 무시)' ((Get-RemoteLine $rs $t0.AddSeconds(10) '가') -eq "$($rs.Id)|blow|10|가")
Expect '화면을 5초 넘게 안 봤으면 옛 상태를 말하지 않는다' ((Get-RemoteLine $rs $t0.AddSeconds(20) '가') -eq 'none')
$script:n = 0; $close = { $script:n++; 1 }
Expect '★ 음주 분석(측정중)으로 바뀌었으면 닫지 않는다' ((Invoke-RemoteClose $rs.Id $rs { '측정중.' } $close) -eq 'gone' -and $script:n -eq 0)
Expect '운행불가 화면은 닫지 않는다'              ((Invoke-RemoteClose $rs.Id $rs { '운행불가입니다.' } $close) -eq 'gone' -and $script:n -eq 0)
Expect '지난 번호(앞사람 것)로는 닫지 않는다'      ((Invoke-RemoteClose 123 $rs { '측정기에 불어주세요.' } $close) -eq 'gone' -and $script:n -eq 0)
Expect '★ 아직 같은 멈춤이면 닫는다'              ((Invoke-RemoteClose $rs.Id $rs { '측정기에 불어주세요.' } $close) -eq 'closed' -and $script:n -eq 1)
Expect '두 번 눌러도 한 번만'                     ((Invoke-RemoteClose $rs.Id $rs { '측정기에 불어주세요.' } $close) -eq 'gone' -and $script:n -eq 1)
$rs = New-Remote; Update-Remote '측정대기중...' $t0 $rs; Update-Remote '측정대기중...' $t0.AddSeconds(11) $rs
Expect '무한(측정대기중)도 알려 준다'             ((Get-RemoteLine $rs $t0.AddSeconds(11) '') -match '\|wait\|11\|$')
Update-Remote '측정중.' $t0.AddSeconds(12) $rs
Expect '넘어가면 none — B 창이 저절로 닫힌다'     ((Get-RemoteLine $rs $t0.AddSeconds(12) '') -eq 'none')
function Why-Of($lines) { $st = @{ Pending = $false; Fired = $false; Waiting = $false }; foreach ($l in $lines) { $r = Step-AppLog $l $st; if ($r -and $r -ne 'NEW') { return $r } }; return $null }
Expect '★ 유재진: 사람이 X 로 닫은 것은 경보하지 않는다' ($null -eq (Why-Of @($ready, '로그인캡처 끝', 'radLabel12_Click 0 00 close click', 'main_FormClosed Close MainWindow')))
Expect 'X 없이 닫힌 것은 그대로 경보'              ((Why-Of @($ready, '로그인캡처 끝', 'main_FormClosed Close MainWindow')) -match '닫혔')
if ($fail) { "`n실패 $fail 건"; exit 1 } else { "`n모두 통과" }
