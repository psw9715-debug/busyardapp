# -*- coding: utf-8 -*-
"""차고지 받아쓰기 — 운영관리 엑셀을 열어 둔 PC(A)에 상주하며 순찰판을 받아 적는다.

왜 필요한가
    그날 입출차 운영관리 엑셀은 Z: 에 있고, 보통 사무실 PC(A)가 열어 두고 쓴다.
    엑셀은 열려 있는 파일을 다른 PC 가 고쳐 쓸 수 없으므로, 지금까지는 "A 에서 좀
    닫아 주세요" 하고 부탁한 뒤에야 넣을 수 있었다.
    이 프로그램을 A 에 띄워 두면, 폰에서 [운영관리 엑셀에 넣기] 를 누를 때
    **A 가 자기 엑셀에 직접 적고 저장한다.** 닫을 필요가 없다.

어떻게 받아 오는가
    폰은 공개 저장소의 inbox 가지에 요청과 판을 올린다. 이 프로그램은 그것을
    HTTPS 로 읽기만 한다 — 토큰도, git 도, 사내망 공유도 필요 없다.
    바뀐 것이 없으면 304 로 돌아오므로 GitHub 의 시간당 횟수도 거의 쓰지 않는다.

무엇을 적는가
    `고정차고지_입력` 시트의 그 차고지 블록에, 자리마다 **차량번호 한 줄만** 적는다.
    그 아래 이름·출근시각은 원래 수식이라 저절로 따라 붙는다. 공차와 승용차는 빈 칸이다.

    신차고지(6차고지)   38~97행   (순찰 양식 3행이 38행 — 35줄 아래)
    구차고지(1·2차고지)  1~34행   (순찰 양식과 행이 그대로 겹친다)
"""
import datetime
import gc
import io
import json
import os
import re
import ssl
import subprocess
import sys
import time
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request

APP_NAME = "차고지 받아쓰기"
# ★ [2026-10-28] 이 판 번호는 **installer.iss 의 AppVer 과 같아야 한다.**
#    (tools\pc\check_판올림.py 가 둘이 어긋나면 실패한다.)
VERSION = "1.9.22"
REPO = "psw9715-debug/busyardapp"
# api.github.com 은 토큰 없이 한 시간에 60번뿐이다. 10초마다 보면 금세 막힌다.
# raw 는 그 제한이 없으므로 받아 오기만 하는 이쪽은 raw 로 읽는다.
RAW = f"https://raw.githubusercontent.com/{REPO}/inbox/inbox/{{name}}"
#
# 얼마나 자주 보는가
#   폰은 셀룰러, 이 PC 는 사내망 안에 있어 폰이 이 PC 를 직접 부를 길이 없다.
#   그래서 이쪽에서 우편함을 들여다보는 수밖에 없는데, 아무도 순찰하지 않는
#   낮에까지 10초마다 볼 일은 없다. 순찰하는 밤에만 바짝 보고, 낮에는 길게 쉰다.
#   낮에 급히 넣어야 하면 시작 메뉴에서 한 번 껐다 켜면 그 자리에서 본다.
POLL_BUSY = 3             # 21시~9시 — 순찰하고 엑셀에 넣는 시간 (누르면 곧바로 받게)
POLL_IDLE = 900           # 그 밖 — 15분에 한 번만 (하루 요청 수가 크게 줄어든다)
BUSY_FROM, BUSY_TO = 21, 9


def poll_sec(now=None):
    h = (now or datetime.datetime.now()).hour
    return POLL_BUSY if h >= BUSY_FROM or h < BUSY_TO else POLL_IDLE
STALE = datetime.timedelta(minutes=10)      # 이보다 오래된 요청은 적지 않는다

# 새벽에 운영관리 엑셀을 저장하고 닫는다 — B(사무실) PC 의 출퇴근 관리가 그 엑셀을 열기 **2분 전**.
#   여기서 열어 두고 있으면 저쪽은 읽기 전용으로만 열린다.
#   ★ [2026-10-28] 02:09 → 02:08. 1분은 너무 빡빡했다 (사용자 판단).
#   ★ [2026-11-03] 출퇴근 관리가 02:15 로 바뀌었는데 02:08 에 닫고 있었다. 일이 늦어질 수도
#      있으니 **출퇴근 관리 시각의 2분 전**에 닫는다 (사용자). 그 시각은 B 가 근무일.json 에 적어 준다.
ATTEND_AT = (2, 15)                         # 출퇴근 관리 시각을 모를 때
CLOSE_BEFORE = 2                            # 그보다 몇 분 먼저 닫나
CLOSE_UNTIL = 6                             # 6시(근무 끝)까지는 늦게라도 닫는다
CLOSE_ASK_SEC = 60                          # 묻고 1분 뒤에는 저절로 닫는다
# 닫은 뒤에도 출퇴근 관리가 열 때까지는 **다시 열렸는지 지켜본다**.

# 공유 폴더는 업무관리\설정.json 에서 본다. A 컴퓨터에는 그 파일이 없을 수 있으므로
# (받아쓰기만 따로 설치한다) 아래 예비 값으로도 돌게 둔다.
BASE = r"Z:\교통사업처_버스운영센터\상황실"
# Z: 로 연결돼 있지 않은 PC 도 있다. 그럴 때는 공유 폴더를 바로 찾아간다.
BASE_UNC = r"\\192.168.35.22\sctc17\교통사업처_버스운영센터\상황실"
try:
    import sys as _sys
    if r"D:\\업무관리\\공용" not in _sys.path:
        _sys.path.insert(0, r"D:\\업무관리\\공용")
    import 설정 as _설정
    BASE = _설정.상황실()
    BASE_UNC = _설정.UNC경로(BASE)
except Exception:
    pass
# ── 스스로 판올림 ───────────────────────────────────────────────────────────
#    ★ [2026-10-28] 고칠 때마다 A 컴퓨터 자리로 가서 설치하는 것이 번거롭다는 말에
#    따라, **공유 폴더에 올려 두면 A 가 스스로 깐다.** 사무실 PC 에서 배포.ps1 을
#    돌리는 것으로 끝난다. 설치본은 묻는 것이 없고(PrivilegesRequired=lowest),
#    깔기 전에 돌고 있는 것을 스스로 끄고, 다 깔면 새것을 띄운다.
SETUP_DIR_PARTS = ("유틸리티", "차고지순찰프로그램")
SETUP_RE = re.compile(r"^차고지받아쓰기_Setup_(\d+)\.(\d+)\.(\d+)\.exe$")
UPDATE_EVERY = 120                          # 2분에 한 번만 본다 (공유 폴더를 덜 두드린다)
# 이 사이에는 깔지 않는다 — 엑셀을 닫고 B 컴퓨터가 그것을 여는 참이다.
NO_UPDATE_FROM, NO_UPDATE_TO = (2, 0), (2, 20)
UPDATE_TRIES = 2                            # 같은 판으로 두 번 실패하면 더 매달리지 않는다

KEYWORD = "입출차 운영관리"
# 했다/못 했다를 놓아 두는 자리 (사무실 PC 가 여기를 보고 폰에 전해 준다).
# 어느 PC 든 같은 곳을 보게, 경로는 그때그때 고른다 — base_dir() 참고.
RESULT_NAME = "받아쓰기"
SHEET = "고정차고지_입력"
YARDS = {
    "new": {"data": "yard-data.js", "offset": 35},
    "old": {"data": "yard-old-data.js", "offset": 0},
}

HOME = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "차고지받아쓰기")
LOG_FILE = os.path.join(HOME, "받아쓰기.log")
LAST_FILE = os.path.join(HOME, "마지막요청.txt")
CLOSED_FILE = os.path.join(HOME, "닫은날.txt")       # 하루에 한 번만 닫게


_못쓴기록 = []       # 공유 폴더에 못 쓴 줄 — 다시 써질 때 함께 남긴다 (2026-11-03 00:52~01:18 이 통째로 비었다)


def _공유기록남기기(길, 줄):
    _못쓴기록.append(줄)
    try:
        with io.open(길, "a", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in _못쓴기록))
        _못쓴기록.clear()
    except Exception:
        del _못쓴기록[:-500]             # 너무 오래 못 쓰면 끝의 500줄만 쥔다


def 로컬기록올리기(몇줄=600):
    """이 PC 의 기록(끝 몇 줄)을 공유 폴더에 올린다. 공유 폴더에 못 쓰던 동안의 일도 여기엔 있다."""
    try:
        with io.open(LOG_FILE, encoding="utf-8", errors="replace") as f:
            줄들 = f.read().splitlines()[-몇줄:]
        os.makedirs(result_dir(), exist_ok=True)
        with io.open(os.path.join(result_dir(), "A로컬기록.log"), "w", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in 줄들))
    except Exception:
        pass


_한번말함 = {}


def log_once(msg, every=600):
    """같은 말은 every 초에 한 번만 (3초마다 도는 길에서 도배하지 않게)"""
    now = time.time()
    if now - _한번말함.get(msg, 0) >= every:
        _한번말함[msg] = now
        log(msg)


_하는일 = ["쉼", None]


def 하는중(무엇):
    """지금 하는 일을 적어 둔다 — 심장 소리에 실려 사무실 PC 에서 보인다 (멎으면 어디서 멎었는지)."""
    _하는일[:] = [무엇, datetime.datetime.now().strftime("%H:%M:%S")]


def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
    os.makedirs(HOME, exist_ok=True)
    try:
        with io.open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass
    # ★ [2026-11-02] 같은 기록을 Z: 에도 남긴다 — A 에 무슨 일이 있었는지 사무실 PC 에서
    #    볼 길이 없어 '01:48 최종 인쇄를 왜 못 끝냈나' 를 끝내 가리지 못했다.
    if getattr(sys, "frozen", False):     # 시험·개발 중에는 공유 폴더에 남기지 않는다
        _공유기록남기기(os.path.join(result_dir(), f"A기록_{datetime.date.today():%Y%m%d}.log"),
                    f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}")
    if sys.stdout:                   # 창 없이 묶은 exe 는 내보낼 곳이 없다
        try:
            print(line)
        except Exception:
            pass                     # 한글·그림글자를 못 받는 콘솔에서 터지지 않게


# ---- 우편함 읽기 ---------------------------------------------------------

def _ssl_context():
    """사내망이 HTTPS 를 자체 인증서로 다시 서명한다. 윈도우는 믿지만 파이썬 3.13 의
    엄격 검사가 그 형식을 거부하므로, 인증서 확인은 두고 엄격 검사만 뺀다."""
    ctx = ssl.create_default_context()
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    # ★ [2026-12-31] GitHub 가 발급기관을 바꾼 뒤(12-12~) 이 PC 의 윈도우 목록에 그 뿌리가 없어 매번
    #    '인증서 오류' 였다. 확인은 그대로 하고, 함께 묶어 온 공인 목록(certifi)도 믿을 목록에 더한다.
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except Exception as e:
        log_once(f"공인 인증서 목록을 못 더했습니다 — {type(e).__name__}: {e}")
    return ctx


_etags = {}


def _inbox_sha_from(text):
    """git 의 refs 목록(info/refs)에서 inbox 가지의 커밋 번호"""
    m = re.search(r"([0-9a-f]{40}) refs/heads/inbox(?:\x00|\n|$)", text)
    return m.group(1) if m else None


def _inbox_sha():
    """GitHub 의 inbox 가지가 지금 어느 커밋인가. CDN 을 타지 않아 늘 지금 것이다 (B 의 ls-remote 와 같은 길)."""
    req = urllib.request.Request(f"https://github.com/{REPO}.git/info/refs?service=git-upload-pack",
                                 headers={"User-Agent": "git/2.40 busyard-agent"})
    with urllib.request.urlopen(req, timeout=10, context=_ssl_context()) as res:
        return _inbox_sha_from(res.read().decode("utf-8", "replace"))


def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "busyard-agent"})
    try:
        with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None          # 아직 없는 파일
        raise


def fetch(name):
    """inbox 의 파일 하나. 지난번에 본 커밋 그대로면 None (바뀐 것이 없다).

    ★ [2026-11-03] raw 주소를 가지 이름으로 부르면 CDN 이 몇 분 묵은 것을 내줬다 (244초).
       커밋 번호를 먼저 묻고 **그 번호가 든 주소**로 받는다 — 번호가 든 주소는 묵지 않는다.
    """
    sha = _inbox_sha()
    if not sha or _etags.get(name) == sha:
        return None
    것 = _get_json(f"https://raw.githubusercontent.com/{REPO}/{sha}/inbox/{urllib.parse.quote(name)}")
    _etags[name] = sha
    return 것


_받은때 = {}      # 요청 id → A 가 집은 때 (순찰 로그 — 사무실 PC 가 '언제 받고 언제 끝냈나' 를 적는다)


_쪽지잠금 = threading.Lock()
_끝난쪽지 = set()


def report(req, state, msg, printed=False):
    """쪽지는 한 번에 하나씩 놓는다.

    ★ [2026-12-14] '집었습니다'(뒤 가닥)와 '끝' 쪽지가 같은 임시 파일을 동시에 써서 저장은 됐는데
      '저장 못 함' 이 폰에 갔다. 끝난 요청에는 늦게 온 '집었습니다' 를 놓지 않는다.
    """
    with _쪽지잠금:
        if state == "working" and req["id"] in _끝난쪽지:
            return
        _쪽지놓기(req, state, msg, printed)
        if state != "working":
            _끝난쪽지.add(req["id"])


def _쪽지놓기(req, state, msg, printed=False):
    """했다/못 했다를 Z: 에 쪽지로 놓는다. 사무실 PC 가 그것을 보고 폰에 전해 준다.

    올리는 길(GitHub)은 권한이 있어야 하지만, 사무실 PC 는 이미 그 권한을 들고
    돌고 있다. 두 PC 가 함께 보는 Z: 에 한 줄 놓아 두는 것이 가장 짧은 길이다.
    """
    os.makedirs(result_dir(), exist_ok=True)
    at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")
    받음 = _받은때.setdefault(req["id"], at)       # 처음 놓는 쪽지(집었습니다)의 때가 받은 때다
    tmp = result_file() + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as f:
        json.dump({"id": req["id"], "what": req.get("what"), "state": state,
                   "msg": msg, "printed": bool(printed),
                   "받음": 받음.replace("+00:00", "Z"),
                   "at": at.replace("+00:00", "Z")}, f, ensure_ascii=False)
    # ★ [2026-11-02] 요청마다 따로도 놓는다 (결과_요청번호.json). 한 장을 돌려 쓰면
    #    다음 요청이 덮어써 사무실 PC 가 놓칠 수 있었다 (11-02 01:01 실제로 놓쳤다).
    try:
        import shutil
        shutil.copyfile(tmp, os.path.join(result_dir(), f"결과_{req['id']}.json"))
    except Exception:
        pass
    os.replace(tmp, result_file())        # 반만 쓰인 쪽지를 사무실 PC 가 읽지 않게
    log(f"📨 결과를 놓았습니다 — {state} · {msg}")


def quit_excel(excel, *objs):
    """우리가 띄운 엑셀을 확실히 내보낸다.

    Quit() 만으로는 안 나간다. 시트·통합문서를 붙잡고 있던 COM 참조가 하나라도
    살아 있으면 엑셀은 보이지 않는 채로 남아 그 파일을 쥐고 있고, 그러면 사람이
    열 때 "읽기 전용" 으로 뜬다. (실제로 그렇게 두 개가 남아 있었다.)

    그래서 ① 붙잡고 있던 것을 먼저 놓고 ② Quit 하고 ③ 그래도 안 나가면 그
    프로세스만 끊는다. 우리가 DispatchEx 로 따로 띄운 것이라 남의 문서가 아니다.
    """
    pid = None
    try:
        import win32process
        pid = win32process.GetWindowThreadProcessId(excel.Hwnd)[1]
    except Exception:
        pass

    del objs                       # ws, wb ... 먼저 놓는다
    gc.collect()
    try:
        excel.DisplayAlerts = False
    except Exception:
        pass
    try:
        excel.Quit()
    except Exception:
        pass
    del excel
    gc.collect()

    if not pid:
        return
    for _ in range(30):            # 제대로 나가는 데 1~2초쯤 걸린다 (한 번 보는 데 0.1ms)
        if not _alive(pid):
            return
        time.sleep(0.05)
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _alive(pid):
    """그 프로세스가 아직 있는가. tasklist 는 한 번에 0.5초씩 걸려 쓰지 않는다."""
    import ctypes
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259                                      # STILL_ACTIVE


# ---- 자리와 칸 -----------------------------------------------------------

def _data_path(name):
    """PyInstaller 로 묶으면 임시 폴더에 풀린다"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


_cells = {}


def block_cells(yard):
    """순회 번호 -> (행, 열). 순찰 양식의 칸을 차고지만큼 내린 것이다."""
    if yard not in _cells:
        cfg = YARDS.get(yard, YARDS["new"])
        with io.open(_data_path(cfg["data"]), encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        out = {}
        for c in data["cells"]:
            if c["kind"] != "spot":
                continue
            m = re.match(r"([A-Z]+)(\d+)", c["xl"])
            col = 0
            for ch in m.group(1):
                col = col * 26 + (ord(ch) - 64)
            out[c["spot"]] = (int(m.group(2)) + cfg["offset"], col)
        _cells[yard] = out
    return _cells[yard]


def cells_of(board, yard):
    """순회 번호 -> (행, 열). 판이 자리마다 엑셀 칸 주소(xl)를 실어 오면 **그것만** 믿는다.

    ★ [2026-12-07] 이 파일에 묶여 있는 yard-data.js 는 만든 날의 배치다. 12-03 에 배치가 바뀌었는데
    A 는 옛 번호로 칸을 찾아 B2·B5 가 엉뚱한 칸에 들어갔다. 폰이 자기 번호의 칸 주소를 함께 보내면
    배치를 또 바꿔도 어긋나지 않는다. 주소가 없는 옛 폰 판일 때만 묶여 있는 표를 쓴다.
    """
    xl = board.get("cells")
    if not isinstance(xl, dict) or not xl:
        return block_cells(yard)
    offset = YARDS.get(yard, YARDS["new"])["offset"]
    out = {}
    for spot, addr in xl.items():
        m = re.match(r"^([A-Z]+)(\d+)$", str(addr))
        if not m:
            continue
        col = 0
        for ch in m.group(1):
            col = col * 26 + (ord(ch) - 64)
        out[int(spot)] = (int(m.group(2)) + offset, col)
    return out


def runs(want):
    """{(행,열): 값} 을 가로로 이어진 토막으로 묶는다 — 한 칸씩 쓰면 엑셀이 느리다"""
    out = []
    for row in sorted({r for r, _ in want}):
        cols = sorted(c for r, c in want if r == row)
        run, start = [], None
        for col in cols:
            if start is not None and col == start + len(run):
                run.append(want[(row, col)])
                continue
            if run:
                out.append((row, start, run))
            start, run = col, [want[(row, col)]]
        if run:
            out.append((row, start, run))
    return out


# ---- 그날 파일 찾기 (출퇴근 관리 프로그램과 같은 방식) ----------------------

def work_date(now=None):
    now = now or datetime.datetime.now()
    day = now.date() - datetime.timedelta(days=1) if now.hour < 9 else now.date()
    return day


def base_dir():
    """상황실 공유 폴더. Z: 로 연결돼 있으면 그쪽, 아니면 공유 폴더를 바로."""
    if os.path.isdir(BASE):
        return BASE
    return BASE_UNC


def share_root():
    r"""공유 폴더의 뿌리 (Z:\ 또는 \\서버\공유). 상황실에서 두 단계 위다."""
    뿌리 = os.path.dirname(os.path.dirname(base_dir()))
    return 뿌리 or base_dir()


def setup_dir():
    r"""설치본이 놓이는 자리. 배포.ps1 이 여기에 새것을 올리고 옛것을 지운다.
    (Z:\유틸리티\차고지순찰프로그램)"""
    return os.path.join(share_root(), *SETUP_DIR_PARTS)


def result_dir():
    return os.path.join(base_dir(), RESULT_NAME)


def result_file():
    return os.path.join(result_dir(), "결과.json")


def alive_file():
    return os.path.join(result_dir(), "살아있음.json")


_told_alive = [0.0]


def tell_alive(every=60):
    """"나 여기 돌고 있다" 를 공유 폴더에 남긴다.

    꺼져 있어서 못 적은 것인지, 켜져 있는데 못 적은 것인지 사무실 PC 가 가려
    폰에 제대로 알려 줄 수 있어야 한다. 1분에 한 번이면 넉넉하다.
    """
    if time.time() - _told_alive[0] < every:
        return
    _told_alive[0] = time.time()
    try:
        os.makedirs(result_dir(), exist_ok=True)
        tmp = alive_file() + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump({"pc": os.environ.get("COMPUTERNAME", "?"),
                       # ★ [2026-10-28] 어느 판이 돌고 있는지 사무실 PC 에서 보이게.
                       #    스스로 깔고 나면 이 숫자가 올라간다 — 깔렸는지를 이것으로 안다.
                       "판": VERSION,
                       "하는일": _하는일[0], "언제부터": _하는일[1],
                       "at": datetime.datetime.now(datetime.timezone.utc)
                       .isoformat(timespec="seconds").replace("+00:00", "Z")},
                      f, ensure_ascii=False)
        os.replace(tmp, alive_file())
    except Exception:
        pass          # 공유 폴더가 잠깐 끊겨도 하던 일은 계속한다


def 월폴더(root, date):
    """'00 YYYYMM' 폴더. ★ [2026-12-31] 2027년 1월은 상황실이 '00 2027 01' 로 띄어 써서 아무도 대장을 못 찾았다 —
    숫자만 보고 찾는다. 둘 다 있으면 그날 폴더가 든 쪽. 없으면 None."""
    숫자 = f"00{date:%Y%m}"
    들 = [os.path.join(root, d) for d in sorted(os.listdir(root), key=len)
         if "".join(c for c in d if c.isdigit()) == 숫자 and os.path.isdir(os.path.join(root, d))]
    return next((m for m in 들 if any(x.startswith(f"{date:%m%d}") for x in os.listdir(m))), 들[0] if 들 else None)


def find_excel(date):
    year = str(date.year)
    base = base_dir()
    root = next((os.path.join(base, d) for d in sorted(os.listdir(base))
                 if d.split()[-1:] == [year] and os.path.isdir(os.path.join(base, d))), None)
    if not root:
        raise FileNotFoundError(f"{year} 연도 폴더 없음")
    month = 월폴더(root, date)
    if not month:
        raise FileNotFoundError(f"{date:%Y%m} 월 폴더 없음")
    day = next((os.path.join(month, d) for d in sorted(os.listdir(month))
                if d.startswith(f"{date:%m%d}") and os.path.isdir(os.path.join(month, d))), None)
    if not day:
        raise FileNotFoundError(f"{date:%m%d} 날짜 폴더 없음")
    hits = [f for f in sorted(os.listdir(day))
            if KEYWORD in f and f.endswith((".xlsx", ".xlsm", ".xls")) and not f.startswith("~$")]
    if not hits:
        raise FileNotFoundError(f"{KEYWORD} 파일 없음")
    hits.sort(key=lambda f: (not f.startswith(f"{date:%m%d}"), f))
    return os.path.join(day, hits[0])


# ---- 엑셀에 적기 ---------------------------------------------------------

_MAP = {}


def unc(path):
    r"""Z:\... 를 \\서버\공유\... 로 바꾼다 (연결이 없으면 그대로).

    엑셀은 열어 둔 파일을 UNC 로 올려 두는데 우리 경로는 연결된 드라이브 문자라,
    그대로 견주면 같은 파일을 서로 다른 것으로 본다.
    """
    full = os.path.abspath(path)
    drive, rest = os.path.splitdrive(full)
    if len(drive) == 2 and drive.endswith(":"):
        if drive.upper() not in _MAP:
            try:
                import win32wnet
                _MAP[drive.upper()] = win32wnet.WNetGetConnection(drive.upper()) or ""
            except Exception:
                _MAP[drive.upper()] = ""
        remote = _MAP[drive.upper()]
        if remote:
            full = remote.rstrip("\\") + rest
    return os.path.normcase(full)


def _user32():
    """창 다루기. win32gui 는 설치본에 담기지 않아(2026-12-14) ctypes 로 직접 부른다."""
    import ctypes
    from ctypes import wintypes as W
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
    u.FindWindowExW.restype = W.HWND
    u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    u.IsWindowVisible.argtypes = [W.HWND]
    u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT,
                                      ctypes.POINTER(ctypes.c_size_t)]
    u.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    return u


def excel_windows():
    """화면의 엑셀 창들 → [(창 제목, 창 번호)]"""
    import ctypes
    u = _user32()
    found, h = [], None
    while True:
        h = u.FindWindowExW(None, h, "XLMAIN", None)
        if not h:
            return found
        if u.IsWindowVisible(h):
            t = ctypes.create_unicode_buffer(300)
            u.GetWindowTextW(h, t, 300)
            found.append((t.value, h))


def _guid_bytes(text):
    import uuid
    return uuid.UUID(text).bytes_le


def _놓기(ptr):
    """COM 개체 하나의 IUnknown::Release"""
    import ctypes
    표 = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(표[2])(ptr)


def 창에떠있나(path):
    """그 통합문서가 엑셀 창 제목에 보이는가 (붙지는 못해도 열려 있다는 증거)"""
    이름 = os.path.splitext(os.path.basename(path))[0].lower()
    try:
        return any(이름 in t.lower() for t, _ in excel_windows())
    except Exception:
        return False


def 붙기(path, log=log, 참기=3, 다시=15):
    """열어 둔 통합문서에 붙는다. 정말 안 열려 있으면 None, 열려 있는데 못 붙으면 RuntimeError.

    ★ [2026-12-19] 누가 칸에 입력 중이면 엑셀이 요청을 모두 거절한다. 그것을 '열려 있지 않음' 으로
      보아 2회차가 0대를 가져오고, 넣기는 읽기 전용으로 막혔다. 창 제목에 보이면 열려 있는 것이다 —
      3초 기다리고, 그 칸에만 Esc 를 보낸 뒤(11-02 사용자 결정) 다시 붙는다.
    """
    until, 취소함 = time.time() + 참기, False
    while True:
        wb = running_workbook(path)
        if wb is not None:
            try:
                wb.Name                        # 붙은 것이 실제로 대답하는가
                return wb
            except Exception:
                pass
        elif not 창에떠있나(path):
            return None
        if time.time() > until:
            if 취소함 or not 편집끝내기(os.path.basename(path), log):
                raise RuntimeError("A 컴퓨터 엑셀이 열려 있지만 바쁩니다 — 입력 중인 칸이나 떠 있는 창을 닫아 주세요")
            취소함, until = True, time.time() + 다시
        time.sleep(0.5)


def 같은이름(a, b):
    """파일 이름이 같은가. ★ [2026-12-19] 엑셀은 이름의 [임시] 를 속으로 (임시) 로 바꿔 부른다 —
    그래서 열려 있는 운영관리 파일을 '다른 파일' 로 보아 2회차가 0대를 가져왔다."""
    고른 = lambda t: os.path.basename(str(t)).lower().replace("[", "(").replace("]", ")")
    return 고른(a) == 고른(b)


def 같은자리(fullname, path):
    r"""이름(괄호 모양은 무시)과 바로 위 세 폴더가 같은가 — 바탕화면 같은 곳의 복사본에 적지 않게.

    ★ [2026-12-19] 앞머리(드라이브·서버)는 견주지 않는다. A 는 Y:\... 로 열고 우리는 \\서버\... 로
      찾아 같은 파일을 다른 파일로 보았다. 08 2026\00 202612\1220(일) 이 같으면 그 파일이다.
    """
    위 = lambda t: os.path.normcase(str(t)).split("\\")[-4:-1]
    return 같은이름(fullname, path) and len(위(path)) == 3 and 위(fullname) == 위(path)


def workbook_from_windows(path):
    """개체 표(ROT)에 안 보일 때 **엑셀 창에서 직접** 그 통합문서를 집는다. 없으면 None.

    ★ [2026-12-14] A 에서 엑셀을 열어 두었는데도 ROT 에 하나도 없어 '열려 있지 않아 저장할 것이 없음'
      이 되고 2회차가 0대를 가져왔다.
    """
    import ctypes
    import pythoncom
    import win32com.client

    u = _user32()
    줄기 = os.path.splitext(os.path.basename(path))[0].lower()
    본것 = []                               # 못 찾았을 때 남길 자세한 사정
    for title, top in excel_windows():
        desk = u.FindWindowExW(top, None, "XLDESK", None)
        sheet, 칸수 = None, 0
        while desk:
            sheet = u.FindWindowExW(desk, sheet, "EXCEL7", None)
            if not sheet:
                break
            칸수 += 1
            단계 = "창"
            try:
                # ★ [2026-12-15] AccessibleObjectFromWindow(OBJID_NATIVEOM) 로 Window 개체를 받는다.
                ptr = ctypes.c_void_p()
                iid = ctypes.create_string_buffer(_guid_bytes("{00020400-0000-0000-C000-000000000046}"), 16)
                ctypes.oledll.oleacc.AccessibleObjectFromWindow(
                    ctypes.c_void_p(sheet), ctypes.c_long(-16), iid, ctypes.byref(ptr))
                if not ptr.value:
                    raise OSError("창에서 개체를 못 받음")
                obj = pythoncom.ObjectFromAddress(ptr.value, pythoncom.IID_IDispatch)
                _놓기(ptr)            # 우리가 받은 몫은 돌려준다 — 안 놓으면 엑셀이 닫혀도 안 나간다
                win = win32com.client.Dispatch(obj)
                단계 = "Parent"       # ★ [2026-12-19] 창의 주인이 곧 그 통합문서다 — 목록을 훑지 않아도 된다
                wb = win.Parent
                단계 = "이름"
                이름 = str(wb.FullName)
                if 같은자리(이름, path):
                    return wb
                단계 = "목록"
                목록 = []
                for wb in win.Application.Workbooks:
                    목록.append(str(wb.FullName))
                    if 같은자리(목록[-1], path):
                        return wb
                본것.append(f"{title[:12]}: 이 창={이름!r} 목록={목록}")
            except Exception as e:
                본것.append(f"{title[:12]}: {단계}에서 {type(e).__name__} {e}")
        if not 칸수:
            본것.append(f"{title[:12]}: 시트 창 없음(desk={bool(desk)})")
    if any(줄기 in t.lower() for t, _ in excel_windows()):
        log_once("🔎 창은 있는데 문서를 못 집음 — " + " / ".join(본것), 120)
    return None


def running_workbook(path):
    """지금 열려 있는 그 통합문서를 찾는다. 없으면 None.

    엑셀은 열어 둔 파일을 **실행 중인 개체 표(ROT)** 에 전체 경로로 올려 둔다.
    거기서 찾으면 어느 엑셀 창에서 열었든 그 문서를 그대로 집을 수 있다 —
    이 프로그램이 있는 이유가 바로 "열어 둔 그 문서에 적는 것" 이다.
    """
    import pythoncom
    import win32com.client

    want = unc(path)
    try:
        rot = pythoncom.GetRunningObjectTable()
        ctx = pythoncom.CreateBindCtx(0)
    except Exception:
        return None

    opened = []                       # 지금 열려 있는 통합문서들 (못 찾았을 때 기록용)
    same_name = []
    for moniker in rot:
        try:
            name = moniker.GetDisplayName(ctx, None)
        except Exception:
            continue
        if not name.lower().endswith((".xlsx", ".xlsm", ".xls")):
            continue
        opened.append(name)
        try:
            if unc(name) == want or 같은자리(name, path):
                obj = rot.GetObject(moniker)
                return win32com.client.Dispatch(obj.QueryInterface(pythoncom.IID_IDispatch))
            if 같은이름(name, path):
                same_name.append(moniker)
        except Exception:
            continue

    # 경로 모양이 또 달라졌을 수 있다. 파일 이름이 꼭 하나만 같으면 그것으로 본다 —
    # 운영관리 파일 이름은 날짜까지 들어가 있어 헷갈릴 일이 없다.
    if len(same_name) == 1:
        try:
            obj = rot.GetObject(same_name[0])
            log("ℹ 경로 모양은 다르지만 파일 이름이 같아 그 문서로 봅니다")
            return win32com.client.Dispatch(obj.QueryInterface(pythoncom.IID_IDispatch))
        except Exception:
            pass

    try:
        wb = workbook_from_windows(path)
    except Exception as e:
        log_once(f"엑셀 창을 살피지 못했습니다 — {type(e).__name__}: {e}")
        wb = None
    if wb is not None:
        return wb

    if opened:
        # ★ [2026-11-08] 닫은 뒤에는 데우기가 3초마다 내일 대장을 찾아 이 말을 밤새 남겼다 — 한 시간에 한 번만
        if time.time() - _못찾음말함.get(want, 0) >= 3600:
            _못찾음말함[want] = time.time()
            log(f"ℹ 열려 있는 통합문서 {len(opened)}개 중에 찾는 것이 없습니다 — {opened[:3]}")
            log(f"   (찾던 것: {want})")
    return None


_못찾음말함 = {}


# 엑셀이 "지금은 못 받는다" 고 되돌리는 코드들. 셀을 편집 중이거나, 메뉴를 열어
# 두었거나, 다른 긴 일을 하고 있을 때다. 잘못된 것이 아니라 "잠깐 기다려" 라는 뜻이다.
BUSY = (-2147418111, -2147417846, -2147417851, 0x80010001, 0x8001010A, 0x80010005)


def is_busy(err):
    code = getattr(err, "hresult", None)
    if code is None:
        args = getattr(err, "args", ())
        code = args[0] if args else None
    return code in BUSY


# 엑셀이 칸을 편집할 때 자판이 가 있는 창의 종류 (칸 안 편집 · 수식 입력줄)
편집창종류 = ("EXCEL6", "EXCEL<")


def 편집창인가(종류):
    return 종류 in 편집창종류


def 편집끝내기(파일이름, log=log):
    """그 엑셀이 칸을 편집 중이면 **그 칸에만** Esc 를 보내 편집을 취소한다. → 보냈는가

    ★ [2026-11-02] 편집 중인 엑셀은 바깥 요청을 아예 받지 않는다. 사용자 결정으로
       3초 기다린 뒤 취소하고 넣는다. Enter(확정)가 아니라 Esc(취소)인 까닭 — 치다 만 글자가
       작업자 시트에 남는 것보다, 그 칸 하나를 다시 치는 편이 낫다.
       엑셀이 대화상자(저장·찾기 등)를 띄워 막힌 것이면 보내지 않는다 — 그 창을 닫아 버린다.
    """
    import ctypes
    import ctypes.wintypes as wt
    u = ctypes.windll.user32
    찾음 = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def 하나(h, _):
        cls = ctypes.create_unicode_buffer(32)
        u.GetClassNameW(h, cls, 32)
        if cls.value == "XLMAIN":
            n = u.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, buf, n + 1)
            if os.path.splitext(파일이름)[0] in buf.value:
                찾음.append(h)
        return True

    u.EnumWindows(하나, 0)
    for 엑셀창 in 찾음:
        class GUITHREADINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.DWORD), ("flags", wt.DWORD), ("hwndActive", wt.HWND),
                        ("hwndFocus", wt.HWND), ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND),
                        ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND), ("rcCaret", wt.RECT)]
        정보 = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        실 = u.GetWindowThreadProcessId(엑셀창, None)
        if not u.GetGUIThreadInfo(실, ctypes.byref(정보)) or not 정보.hwndFocus:
            continue
        cls = ctypes.create_unicode_buffer(32)
        u.GetClassNameW(정보.hwndFocus, cls, 32)
        if not 편집창인가(cls.value):
            log(f"⚠ 엑셀이 편집이 아니라 다른 창({cls.value}) 때문에 바쁩니다 — 건드리지 않습니다")
            return False
        u.PostMessageW(정보.hwndFocus, 0x0100, 0x1B, 0)   # WM_KEYDOWN Esc — 그 칸에만
        u.PostMessageW(정보.hwndFocus, 0x0101, 0x1B, 0)   # WM_KEYUP
        log("⎋ 입력 중이던 칸을 취소했습니다 (Esc) — 순찰 내용을 넣습니다")
        return True
    return False


def wait_ready(do, label, secs=45, log=log, on_busy=None):
    """엑셀이 받아 줄 때까지 기다리며 되풀이한다. 끝내 안 되면 그대로 올린다.

    on_busy: 처음 바쁜 것을 알았을 때 한 번 부른다 (안내 창을 '칸을 마쳐 주세요' 로 바꾸는 데 쓴다).
    """
    import pythoncom
    until = time.time() + secs
    told = False
    while True:
        try:
            return do()
        except pythoncom.com_error as e:
            if not is_busy(e) or time.time() > until:
                raise
            if not told:
                log(f"⌛ 엑셀이 바쁩니다({label}) — 편집이 끝나기를 기다립니다")
                told = True
                if on_busy:
                    try:
                        on_busy()
                    except Exception:
                        pass
            time.sleep(1.5)


def notice(text, secs, title=None):
    """안내 창을 잠깐 띄운다 (딴 일을 막지 않게 딴 가닥에서).

    창이 앞으로 나오면 자판이 그 창으로 가므로, 적는 동안 엑셀 칸에 글자가
    잘못 들어가는 일을 막아 준다. 돌려주는 것의 close() 를 부르면 바로 닫힌다 —
    일이 끝났는데도 창이 남아 있으면 그것을 또 닫아야 하니까.
    """
    caption = title or APP_NAME

    def run():
        try:
            import ctypes
            box = ctypes.windll.user32.MessageBoxTimeoutW
            box.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                            ctypes.c_uint, ctypes.c_ushort, ctypes.c_uint]
            box(None, text, caption,
                0x40 | 0x1000 | 0x10000 | 0x40000, 0, int(secs * 1000))
        except Exception:
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()

    def close():
        try:
            import ctypes
            for _ in range(30):                       # 창이 뜨는 데 한순간 걸린다
                h = ctypes.windll.user32.FindWindowW(None, caption)
                if h:
                    ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)   # WM_CLOSE
                    return
                time.sleep(0.05)
        except Exception:
            pass

    t.close = close
    return t


# 인쇄 영역과 방향. 1차고지는 가로 한 장, 6차고지는 세로 한 장이다.
PRINT_AREA = {"new": "A36:O97", "old": "A1:O34"}
LANDSCAPE = {"old"}
PAGE_KEYS = ("PrintArea", "Orientation", "PaperSize", "Zoom", "FitToPagesWide", "FitToPagesTall")


def page_setup(app, ws, yard, log=None):
    """그 차고지에 맞는 한 장짜리 인쇄 설정. 이미 맞는 것은 건드리지 않는다.

    읽기는 공짜지만 쓰기는 한 개에 1.5~3.5초다 (쓸 때마다 프린터 드라이버를 부른다).
    같은 차고지를 다시 뽑으면 고칠 것이 없어 0초다.
    """
    want = {
        "PrintArea": PRINT_AREA.get(yard, PRINT_AREA["new"]),
        "Orientation": 2 if yard in LANDSCAPE else 1,     # 2 = 가로
        "PaperSize": 9,                                   # A4
        "Zoom": False,
        "FitToPagesWide": 1,
        "FitToPagesTall": 1,
    }
    ps = ws.PageSetup
    try:
        app.PrintCommunication = False
    except Exception:
        pass
    changed = 0
    try:
        for key, value in want.items():
            try:
                now = getattr(ps, key)
            except Exception:
                now = None
            if key == "PrintArea":
                same = str(now or "").replace("$", "") == str(value).replace("$", "")
            else:
                same = now == value
            if same:
                continue
            try:
                setattr(ps, key, value)
                changed += 1
            except Exception:
                pass
    finally:
        try:
            app.PrintCommunication = True
        except Exception:
            pass
    if log and changed:
        log(f"🧾 인쇄 설정 {changed}가지를 맞췄습니다")
    return changed


def 바로인쇄(pdf, 이름="차고지", 프린터=None, 파일=None):
    """PDF 를 그림으로 떠서 윈도우 프린터에 바로 보낸다 — 창이 하나도 안 뜬다.

    프린터를 안 주면 윈도우 기본 프린터. 파일 — 시험할 때 종이 대신 여기에 (PDF 프린터)."""
    import pypdfium2 as pdfium
    import win32con
    import win32gui
    import win32print
    import win32ui
    from PIL import ImageWin
    doc = pdfium.PdfDocument(pdf)
    try:
        쪽들 = [doc[i].render(scale=300 / 72).to_pil().convert("RGB") for i in range(len(doc))]
    finally:
        doc.close()
    프린터 = 프린터 or win32print.GetDefaultPrinter()
    h = win32print.OpenPrinter(프린터)
    try:
        dm = win32print.GetPrinter(h, 2)["pDevMode"]
    finally:
        win32print.ClosePrinter(h)
    dm.PaperSize = win32con.DMPAPER_A4
    dm.Orientation = 2 if 쪽들[0].width > 쪽들[0].height else 1
    dm.Fields |= win32con.DM_PAPERSIZE | win32con.DM_ORIENTATION
    dc = win32ui.CreateDCFromHandle(win32gui.CreateDC("WINSPOOL", 프린터, dm))
    try:
        # 110·111 종이 전체 크기, 112·113 인쇄 못 하는 가장자리
        종이w, 종이h = dc.GetDeviceCaps(110), dc.GetDeviceCaps(111)
        여백x, 여백y = dc.GetDeviceCaps(112), dc.GetDeviceCaps(113)
        dc.StartDoc(이름, 파일) if 파일 else dc.StartDoc(이름)
        for 그림 in 쪽들:
            if (그림.width > 그림.height) != (종이w > 종이h):
                그림 = 그림.rotate(90, expand=True)      # 방향을 안 받는 프린터
            비 = min(종이w / 그림.width, 종이h / 그림.height)
            w, h2 = int(그림.width * 비), int(그림.height * 비)
            x, y = (종이w - w) // 2 - 여백x, (종이h - h2) // 2 - 여백y
            dc.StartPage()
            ImageWin.Dib(그림).draw(dc.GetHandleOutput(), (x, y, x + w, y + h2))
            dc.EndPage()
        dc.EndDoc()
    finally:
        dc.DeleteDC()
    return len(쪽들)


def 피디에프만들기(사본, yard, pdf):
    """사본에서 차고지 칸만 PDF 로. ★ 딴 바탕화면에 띄운 일꾼(--인쇄만들기)만 부른다."""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    wb = ws = None
    excel = win32com.client.DispatchEx("Excel.Application")
    try:
        excel.Visible = False
        excel.DisplayAlerts = False
        wb = excel.Workbooks.Open(사본, ReadOnly=True, UpdateLinks=0)
        ws = wb.Worksheets(SHEET)
        page_setup(excel, ws, yard)
        ws.ExportAsFixedFormat(0, pdf, 0, True, False)     # 0 = PDF, 인쇄 영역대로
    finally:
        ws = None
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
            wb = None
        quit_excel(excel)


def 딴바탕일꾼(인자, 초=90):
    """이 프로그램을 하나 더, 사람이 보는 화면이 아닌 **딴 바탕화면**에 띄워 일을 시킨다.

    거기서 띄운 엑셀은 창을 띄워도 화면에 나올 수 없다. (한 프로세스 안에서 가닥만 옮기면
    엑셀은 원래 화면에 뜬다 — 12-31 재 봄. 그래서 프로세스를 따로 띄운다)
    """
    import win32con
    import win32event
    import win32process
    import win32service
    이름 = "차고지인쇄"
    바탕 = win32service.CreateDesktop(이름, 0, win32con.GENERIC_ALL, None)
    나 = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
    si = win32process.STARTUPINFO()
    si.lpDesktop = "winsta0\\" + 이름
    손, 가닥, pid, _ = win32process.CreateProcess(None, subprocess.list2cmdline(나 + 인자), None, None, False,
                                                win32con.CREATE_NO_WINDOW, None, None, si)
    try:
        if win32event.WaitForSingleObject(손, 초 * 1000) != 0:
            # 멈췄다 — 그 바탕화면에 있는 것(일꾼과 그 엑셀)만 끈다. 사람이 쓰는 엑셀은 거기 없다.
            남은 = {win32process.GetWindowThreadProcessId(h)[1] for h in 바탕.EnumDesktopWindows()} | {pid}
            for p in 남은:
                subprocess.run(["taskkill", "/PID", str(p), "/F"], capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            raise TimeoutError(f"인쇄 준비가 {초}초 안에 안 끝남")
        return win32process.GetExitCodeProcess(손)
    finally:
        가닥.Close()
        손.Close()


def print_hidden(path, yard, log=log, 보내기=바로인쇄):
    """창을 하나도 띄우지 않고 차고지 칸만 한 장 뽑는다.

    ★ [2026-12-31 사용자] 예전엔 사람이 쓰고 있는 그 엑셀에서 뽑아 '인쇄 중' 창이 뜨고 손이 멎었다.
    적은 것의 사본을 이 PC 에 떠서 **딴 바탕화면의 숨은 엑셀**이 PDF 로 만들고, 그것을 프린터에 바로 보낸다.
    숨은 엑셀이라도 PrintOut 은 '인쇄 중', PDF 는 '게시 중' 창이 뜬다 (12-31 재 봄) — 그래서 바탕화면을 가른다.
    사본은 열린 엑셀에서 바로 뜬다 — Z: 의 파일은 옛 내용으로 보일 때가 있다.
    """
    import shutil
    import tempfile
    방 = tempfile.mkdtemp(prefix="차고지인쇄_")
    사본 = os.path.join(방, "인쇄" + os.path.splitext(path)[1])
    pdf = os.path.join(방, "인쇄.pdf")
    try:
        열린 = running_workbook(path)
        if 열린 is not None:
            wait_ready(lambda: 열린.SaveCopyAs(사본), "사본", 30, log)
            열린 = None
        else:
            shutil.copy2(path, 사본)
        코드 = 딴바탕일꾼(["--인쇄만들기", 사본, yard, pdf])
        if 코드 or not os.path.exists(pdf):
            왜 = ""
            if os.path.exists(pdf + ".오류"):
                with io.open(pdf + ".오류", encoding="utf-8") as f:
                    왜 = f.read()
            raise RuntimeError(f"인쇄할 것을 못 만들었습니다 ({코드}) {왜}")
        n = 보내기(pdf)
        log(f"🖨 {'가로' if yard in LANDSCAPE else '세로'}로 {n}장 뽑았습니다 (창 없이)")
    finally:
        shutil.rmtree(방, ignore_errors=True)


def print_block(wb, yard, log=log):
    """그 통합문서에서 차고지 칸만 한 장 뽑는다. (옛 방식 — '인쇄 중' 창이 뜬다)"""
    ws = wb.Worksheets(SHEET)
    page_setup(wb.Application, ws, yard, log)
    ws.PrintOut()
    log(f"🖨 {'가로' if yard in LANDSCAPE else '세로'}로 한 장 뽑았습니다")


FIND_SHEET = "차량및키확인"      # 내일 운행차량이 차고지에 있는지 보는 시트
FIND_FROM, FIND_TO = 4, 137     # C열 차량번호 · D열 "차찾아"
FIND_MARK = "차찾아"


def cars_to_find(wb, log=None):
    """내일 운행인데 차고지에 없는 차들. 없으면 빈 목록, 그 시트가 없으면 None.

    우리가 넣은 값에 딸린 수식이라 먼저 한 번 계산시킨다 (수동으로 쓰고 계실 수 있다).
    """
    try:
        ws = wb.Worksheets(FIND_SHEET)
    except Exception:
        return None
    try:
        wb.Application.Calculate()
    except Exception:
        pass
    try:
        rows = ws.Range(ws.Cells(FIND_FROM, 3), ws.Cells(FIND_TO, 4)).Value
    except Exception as e:
        if log:
            log(f"⚠ 차찾아를 보지 못했습니다 — {type(e).__name__}: {e}")
        return None
    out = []
    for plate, mark in rows:
        if mark and FIND_MARK in str(mark) and plate not in (None, ""):
            out.append(str(int(plate)) if isinstance(plate, float) else str(plate).strip())
    return out


def find_text(cars):
    """폰에 보여 줄 한 마디"""
    if cars is None:
        return ""
    if not cars:
        return " · 차찾아 없음"
    head = ", ".join(cars[:8])
    more = f" 외 {len(cars) - 8}대" if len(cars) > 8 else ""
    return f" · ⚠ 차찾아 {len(cars)}대: {head}{more}"


_warmed = {}


def warm_up(log=log):
    """열어 둔 운영관리 엑셀을 미리 한 번 데운다 (하루에 한 번).

    엑셀은 계산 방식을 처음 바꿀 때 수식 얽힌 것을 통째로 훑는다 — 이 통합문서에서는
    6.4초다. 그 값을 사람이 기다리는 동안 내지 않도록, 조용한 틈에 미리 치러 둔다.
    두 번째부터는 0.3초다.
    """
    today = datetime.date.today().isoformat()
    try:
        path = find_excel(ops_date(datetime.datetime.now()))
    except Exception:
        return False
    if _warmed.get(path) == today:
        return False
    import pythoncom
    pythoncom.CoInitialize()
    wb = running_workbook(path)
    if wb is None:
        return False                      # 열려 있지 않으면 데울 것도 없다
    _warmed[path] = today                 # 되든 안 되든 오늘은 다시 하지 않는다
    try:
        app = wb.Application
        if app.CalculationState != 0:     # 계산 중이면 끼어들지 않는다
            _warmed.pop(path, None)
            return False
        before = app.Calculation
        start = time.time()
        app.Calculation = -4135           # 여기서 그 6.4초를 미리 낸다
        app.Calculation = before
        log(f"🔥 엑셀을 미리 데웠습니다 ({time.time() - start:.1f}초) — 이제 넣기가 빠릅니다")
        return True
    except Exception as e:
        log(f"ⓘ 미리 데우지 못했습니다 — {type(e).__name__}: {e}")
        return False


YARD_NAME = {"old": "구차고지", "new": "신차고지"}


def busy_text(yard):
    """적는 동안 A 컴퓨터에 띄울 한 줄.

    긴 글은 읽지 않는다. 어느 차고지를 건드리는 중인지만 한 줄로 알리고,
    다 적으면 저절로 닫힌다.
    """
    return f"{YARD_NAME.get(yard, '차고지')} 차량입력중 건들지 마세요"


def write_board(board, path, log=log, found=None):
    """판을 그 엑셀에 적고 저장한다. (넣은 대수, 이미 열려 있었는가)

    found 에 목록을 주면 넣은 뒤의 "차찾아" 를 거기에 담아 준다.
    """
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()

    yard = board.get("yard", "new")
    cells = cells_of(board, yard)

    want = {rc: None for rc in cells.values()}
    written = 0
    for spot, e in board["entries"].items():
        rc = cells.get(int(spot))
        if not rc or e.get("status") != "filled" or not e.get("plate"):
            continue             # 공차와 승용차는 빈 칸으로 둔다
        want[rc] = int(e["plate"])
        written += 1

    wb = 붙기(path, log)
    was_open = wb is not None
    if was_open:
        excel = wb.Application          # 열어 둔 사람의 엑셀을 그대로 쓴다
        mine = False
    else:
        excel = win32com.client.DispatchEx("Excel.Application")
        try:
            excel.Visible = False
            excel.DisplayAlerts = False
        except Exception:
            pass
        mine = True
        wb = excel.Workbooks.Open(path, UpdateLinks=0)
        if wb.ReadOnly:
            # 누가 열고 있는데 ROT 에서 못 찾은 경우다. 읽기 전용으로 적으면
            # 저장이 안 되는데도 다 된 것처럼 보이므로, 여기서 분명히 멈춘다.
            wb.Close(SaveChanges=False)
            quit_excel(excel, wb)
            raise PermissionError("엑셀이 읽기 전용으로 열립니다 — 다른 곳에서 쓰고 있는 파일입니다")

    told = None
    if was_open:
        # 누군가 이 엑셀을 보고 있다. 적는 동안 손이 멎도록 안내 창을 띄운다.
        # 긴 글은 읽지 않는다 — 한 줄로, 그리고 다 적으면 저절로 닫힌다.
        # (적는 일 자체는 1~2초라, 30초면 넉넉하고도 남는다.)
        told = notice(busy_text(yard), 30, APP_NAME)

    calc = None
    try:
        # 셀을 편집 중이면 엑셀이 아무 요청도 받지 않는다. 먼저 두드려 보고,
        # 끝내 안 받으면 한 칸도 건드리지 않은 채로 그만둔다 — 반쯤 적는 것이 가장 나쁘다.
        # ★ [2026-11-02] 누가 칸을 편집하던 중이면 엑셀이 요청을 안 받는다 (사용자 결정):
        #    "3초 뒤 입력 중인 칸을 취소하고 넣습니다" 를 띄우고, 3초 안에 안 끝나면 그 칸에만
        #    Esc 를 보내 편집을 끝낸 뒤 넣는다. 작업자가 보던 시트·칸은 옮기지 않는다.
        import pythoncom
        안내 = {"창": None}

        def 곧취소():
            if told:
                told.close()
            안내["창"] = notice("3초 뒤 입력 중인 칸을 취소하고 순찰 내용을 넣습니다\n"
                              "잠시 건들지 마세요", 10, APP_NAME)
        try:
            try:
                wait_ready(lambda: wb.Name, "확인", 3, log, on_busy=곧취소)
            except pythoncom.com_error as e:
                if not is_busy(e) or not 편집끝내기(os.path.basename(path), log):
                    raise
                wait_ready(lambda: wb.Name, "확인", 20, log)
        except Exception:
            raise RuntimeError("A 컴퓨터 엑셀이 다른 창 때문에 바쁩니다 — A 컴퓨터를 확인해 주세요")
        finally:
            if 안내["창"]:
                안내["창"].close()
        if 안내["창"] and was_open:
            told = notice(busy_text(yard), 30, APP_NAME)   # 다시 '건들지 마세요' 안내로
        try:
            calc = excel.Calculation
            excel.Calculation = -4135      # 수식이 많아 한 칸씩 다시 계산하면 몇 분 걸린다
        except Exception:
            calc = None
        # 칸마다 딸려 도는 것(이벤트·화면 고치기)을 멈춘다. 이것 하나로 7초가 1초가 된다.
        events = None
        try:
            events = excel.EnableEvents
            excel.EnableEvents = False
            excel.ScreenUpdating = False
        except Exception:
            events = None
        ws = wb.Worksheets(SHEET)
        for row, col, run in runs(want):
            def put(r=row, c=col, v=run):
                ws.Range(ws.Cells(r, c), ws.Cells(r, c + len(v) - 1)).Value = (tuple(v),)
            wait_ready(put, f"{row}행", 30, log)
        if calc is not None:
            excel.Calculation = calc       # 쓰시던 그대로 되돌린다 (수동이면 수동으로)
            calc = None                    # 되돌렸다 — 저장 뒤에 또 건드리면 "안 저장됨" 이 된다
        if events is not None:
            excel.EnableEvents = events
            excel.ScreenUpdating = True
            events = None
        wait_ready(wb.Save, "저장", 60, log)
        if found is not None:
            cars = cars_to_find(wb, log)
            if cars is not None:
                found[:] = cars
    finally:
        # 바꿔 놓은 것이 남아 있으면 되돌린다 (위에서 끝까지 못 갔을 때).
        # 계산 방식은 통합문서에 함께 저장되는 값이라, 저장을 마친 뒤에는 건드리지 않는다.
        if events is not None:
            for back in (lambda: setattr(excel, "EnableEvents", events),
                         lambda: setattr(excel, "ScreenUpdating", True)):
                try:
                    back()
                except Exception:
                    pass
        if calc is not None:
            try:
                excel.Calculation = calc
            except Exception:
                pass
        if told:
            told.close()                   # 다 적었으니 안내 창도 거둔다
        if mine:
            # 우리가 띄운 엑셀이다. 남겨 두면 보이지 않는 채로 이 파일을 쥐고 있어
            # 사람이 열 때 읽기 전용으로 뜬다 — 확실히 내보낸다.
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
            quit_excel(excel, ws, wb)
    return written, was_open


# ---- 요청 처리 -----------------------------------------------------------

def last_done():
    """이미 한 요청들 (최근 30개). ★ [2026-11-03] 한 개만 쥐면 두 길(GitHub·Z:)의 서로 다른
    요청이 번갈아 들어올 때 이미 한 것을 '새 것' 으로 볼 수 있었다."""
    try:
        with io.open(LAST_FILE, encoding="utf-8") as f:
            return set(f.read().split())
    except Exception:
        return set()


def remember(req_id):
    os.makedirs(os.path.dirname(LAST_FILE), exist_ok=True)
    한것 = [x for x in _한것차례() if x != req_id][-29:] + [req_id]
    with io.open(LAST_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(한것))


def _한것차례():
    try:
        with io.open(LAST_FILE, encoding="utf-8") as f:
            return f.read().split()
    except Exception:
        return []


def decide(req, done, now):
    """'write' 적는다 / 'skip' 이미 했거나 우리 일이 아니다 / 'stale' 너무 오래된 요청

    done 은 이미 한 요청 id 하나(옛 꼴) 또는 그 묶음."""
    한것 = {done} if isinstance(done, str) else set(done or ())
    if not req or req.get("id") in 한것:
        return "skip"
    if req.get("what") in ("check", "pull") and req.get("저장"):
        pass                     # ★ [2026-11-08] 2회차 시작 — B 가 세기 전에 열린 엑셀을 저장한다
    elif req.get("what") not in ("excel", "final", "save"):
        return "skip"            # 종이 인쇄와 가져오기는 B(사무실 PC)가 한다
    if not req.get("at"):
        return "skip"            # 시각 없는 쪽지 하나가 요청 보기를 계속 죽이지 않게
    at = datetime.datetime.fromisoformat(req["at"].replace("Z", "+00:00"))
    return "stale" if now - at > STALE else "write"


def handle(req):
    """엑셀에 적고, 했다/못 했다를 Z: 에 놓는다.

    ★ [2026-11-03] 엑셀 넣기(1차·2차, 구·신 가리지 않고)는 **적은 뒤 그 결과를 여기서 뽑는다**
       (사용자 결정). 엑셀 넣기는 A 만, 종이 인쇄(양식에 차 번호만)는 사무실 PC 만 한다.
    """
    if req.get("what") == "save":
        # 폰에서 차고지 앱을 연 참에 '엑셀 한 번 저장' 만 부탁받은 것이다.
        # 창도 띄우지 않고, Z: 에 쪽지도 놓지 않는다 (아무도 기다리지 않는 일이다).
        try:
            _, msg = save_ops()
            log(f"💾 {msg}")
        except Exception as e:
            log(f"⚠ 저장하지 못했습니다 — {type(e).__name__}: {e}")
        return

    if req.get("what") in ("check", "pull"):
        # ★ [2026-11-08] 2회차를 시작하며 폰이 부탁한다 — 담당 직원이 넣고 저장하지 않은 것까지
        #    파일에 들어가야 B 가 바르게 센다. 칸을 입력 중이라 막히면 그 칸만 Esc 하고 다시.
        하는중("2회차 앞 저장")
        try:
            try:
                _, msg = save_ops()
            except Exception:
                편집끝내기(os.path.basename(find_excel(ops_date(datetime.datetime.now()))))
                _, msg = save_ops()
            log(f"💾 {msg} (2회차 앞)")
            report(req, "done", f"A 컴퓨터: {msg}")
        except Exception as e:
            log(f"⚠ 2회차 앞 저장 못 함 — {type(e).__name__}: {e}")
            report(req, "error", f"A 컴퓨터: 저장 못 함 — {e}")
        return

    yard = req.get("yard", "new")
    try:
        date = datetime.date.fromisoformat(req["date"]) + datetime.timedelta(days=1)
        # 사무실 PC 가 랜으로 건넸으면 판이 함께 들어 있다 — 바깥 망을 타지 않는다.
        board = req.get("board")
        if board is None:
            board = fetch(f"{req['date']}-{yard}.json")
        if board is None:
            _etags.pop(f"{req['date']}-{yard}.json", None)  # 조건부 요청 때문에 비었을 수 있다
            board = fetch(f"{req['date']}-{yard}.json")
        if board is None:
            raise FileNotFoundError(f"{req['date']} {yard} 판을 못 받았습니다")
        path = find_excel(date)
        found = []
        하는중(f"엑셀에 적기 ({yard})")
        n, was_open = write_board(board, path, found=found)
        printed = False
        인쇄실패 = ""
        if req.get("what") in ("excel", "final"):
            # 적은 결과를 여기서 바로 뽑는다. 사무실 PC 가 큰 파일을 또 열지 않아도 된다.
            하는중(f"인쇄 ({yard})")
            try:
                print_hidden(path, yard)
                printed = True
            except Exception as e:
                인쇄실패 = " · ⚠ 인쇄 못 함"
                log(f"⚠ 적기는 했는데 뽑지 못했습니다 — {type(e).__name__}: {e}")
    except Exception as e:
        log(f"⚠ {type(e).__name__}: {e}")
        try:
            report(req, "error", f"A 컴퓨터: {e}")
        except Exception as e2:
            log(f"⚠ 결과를 놓지 못했습니다 — {type(e2).__name__}: {e2}")
        return

    tail = find_text(found)
    mark = " · 인쇄까지 함" if printed else 인쇄실패
    log(f"✅ {date:%m/%d} {'열려 있던 ' if was_open else ''}엑셀에 {n}대 적고 저장했습니다{mark}{tail}")
    try:
        report(req, "done",
               f"A 컴퓨터가 {'열어 둔 ' if was_open else ''}엑셀에 {n}대 적음{mark}{tail}",
               printed=printed)
    except Exception as e:
        log(f"⚠ 적기는 했는데 결과를 놓지 못했습니다 — {type(e).__name__}: {e}")


# ---- 2시 5분, 저장하고 닫기 -----------------------------------------------

def ops_date(now):
    """그 시각에 쓰고 있는 운영관리 엑셀의 날짜 (순찰한 근무일 + 1)"""
    day = now.date() - datetime.timedelta(days=1) if now.hour < 9 else now.date()
    return day + datetime.timedelta(days=1)


def duty_dates():
    """내가 출근하는 날들. 사무실 PC(sctc-copy)가 공유 폴더에 적어 둔 것을 읽는다.

    알 수 없으면 빈 set 을 준다 — 모르면 닫지 않는다. 내가 없는 밤에 남이 보고
    있는 엑셀을 함부로 닫는 것보다, 안 닫고 마는 편이 낫다.
    """
    try:
        with io.open(os.path.join(result_dir(), "근무일.json"), encoding="utf-8") as f:
            return set(json.load(f).get("dates", []))
    except Exception:
        return set()


def attend_at():
    """B 의 출퇴근 관리가 운영관리 엑셀을 여는 시각 (시·분). B 가 근무일.json 에 적어 준다."""
    try:
        with io.open(os.path.join(result_dir(), "근무일.json"), encoding="utf-8") as f:
            시, 분 = json.load(f)["출퇴근"].split(":")
        return int(시), int(분)
    except Exception:
        return ATTEND_AT


def close_at():
    """닫는 시각 — 출퇴근 관리보다 CLOSE_BEFORE 분 먼저"""
    시, 분 = attend_at()
    m = 시 * 60 + 분 - CLOSE_BEFORE
    return m // 60, m % 60


def shift_day(now):
    """그 시각이 속한 근무일. 새벽은 전날 밤 근무다 (sctc-copy 와 같은 6시 경계)."""
    return now.date() - datetime.timedelta(days=1) if now.hour < 6 else now.date()


def closed_day():
    try:
        with io.open(CLOSED_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def due_to_close(now, dates=None):
    """닫을 때가 되었는가. 늦게 켜도(2시 20분에 켜도) 그날 것은 한 번 닫는다.

    내가 출근한 밤에만 닫는다 — 2시 10분에 출퇴근 관리 프로그램을 여는 것도
    그 밤의 일이기 때문이다.

    2026-10-26: 예전에는 2시대에만 봤다(2:05~2:59). 그날 2:05 에는 차찾아가 남아
    있었고 2:07 에 0 이 됐는데, 그 사이 '그날 닫음' 표시를 찍어 버려 다시 보지
    않았다 — 3시가 넘자 시간까지 끝나, 사람이 한 시간 넘게 퇴근하지 못했다.
    표시를 찍지 않게 고쳤지만, 시간 자체도 **근무가 끝날 때까지**로 넓힌다.
    늦게 풀려도 결국은 닫히게 — 사람이 기다리는 일이 없게 한다.
    """
    지금분 = now.hour * 60 + now.minute
    닫을 = close_at()
    if not (닫을[0] * 60 + 닫을[1] <= 지금분 < CLOSE_UNTIL * 60):
        return False
    if closed_day() == now.date().isoformat():
        return False
    known = duty_dates() if dates is None else dates
    return shift_day(now).isoformat() in known


def ask_close(name, secs=CLOSE_ASK_SEC):
    """[확인]/[취소] 를 묻는다. 1분 동안 아무도 누르지 않으면 닫는 것으로 본다.

    창을 띄우지 못하는 때에도 닫는다 — 2시 10분에 저쪽이 열려야 하는 쪽이 더 중하다.
    """
    text = (f"{name}\n\n"
            "잠시 뒤 출퇴근 관리 프로그램이 이 엑셀을 열어야 합니다.\n"
            "여기서 열어 두고 있으면 그쪽은 읽기 전용으로만 열립니다.\n\n"
            "[확인] 지금 저장하고 닫기\n"
            "[취소] 그냥 열어 두기\n\n"
            f"{secs}초 뒤에는 저절로 저장하고 닫습니다.")
    try:
        import ctypes
        box = ctypes.windll.user32.MessageBoxTimeoutW
        box.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                        ctypes.c_uint, ctypes.c_ushort, ctypes.c_uint]
        flags = 0x1 | 0x30 | 0x1000 | 0x10000 | 0x40000   # 확인/취소 · 경고음 · 맨 앞으로
        answer = box(None, text, f"{APP_NAME} — 저장하고 닫습니다", flags, 0, secs * 1000)
        return answer != 2                                 # 2 = 취소. 확인(1)·시간지남(32000)은 닫는다
    except Exception:
        return True


def save_ops(now=None):
    """열어 둔 운영관리 엑셀을 조용히 한 번 저장한다. (저장했나, 한 마디)

    폰에서 차고지 앱을 열면 뒤에서 이것을 한 번 부른다. 사람이 엑셀을 열어 두고
    손으로 고친 것이 아직 저장돼 있지 않으면, 사무실 PC 가 그 파일을 읽을 때 옛 값을
    본다 — openpyxl 은 저장될 때 함께 적히는 '수식 결과' 를 읽기 때문이다.
    차찾아·점검 대상이 그 값을 쓰므로, 순찰을 시작하는 참에 한 번 맞춰 둔다.

    **아무 창도 띄우지 않는다.** A 컴퓨터는 사람이 쓰고 있는 자리라, 알림이 앞으로
    나오면 자판이 그리로 가 엑셀 칸에 글자가 잘못 들어간다.
    고친 것이 없으면 저장하지도 않는다 — 공연히 파일 시각만 바꾸지 않게.
    """
    now = now or datetime.datetime.now()
    path = find_excel(ops_date(now))

    import pythoncom
    pythoncom.CoInitialize()
    wb = 붙기(path)
    if wb is None:
        # 왜 못 찾았는지 B 에서 보이게, A 화면의 엑셀 창 제목을 함께 적는다
        try:
            창 = ", ".join(t for t, _ in excel_windows()) or "없음"
        except Exception as e:
            창 = f"못 봄 ({type(e).__name__})"
        return False, f"열려 있지 않아 저장할 것이 없음 (A 의 엑셀 창: {창})"
    if wb.ReadOnly:
        return False, "읽기 전용으로 열려 있어 저장하지 않음"
    if wb.Saved:
        return False, "고친 것이 없어 그대로 둠"
    wb.Save()
    return True, f"{os.path.basename(path)} 저장함"


_told_find = [0.0]          # 차찾아가 남았다고 마지막으로 알린 때
FIND_TELL_EVERY = 600       # 10분에 한 번만 알린다 (3초마다 보므로)


def close_ops(now=None, ask=ask_close):
    """열어 둔 운영관리 엑셀을 저장하고 닫는다. 통합문서만 닫고 엑셀은 두어,
    그 창에서 보던 다른 문서는 그대로 남는다."""
    now = now or datetime.datetime.now()
    mark = lambda: io.open(CLOSED_FILE, "w", encoding="utf-8").write(now.date().isoformat())
    try:
        path = find_excel(ops_date(now))
    except FileNotFoundError as e:
        log(f"⏭ 닫을 엑셀을 찾지 못했습니다 — {e}")
        mark()
        return False

    import pythoncom
    pythoncom.CoInitialize()
    try:
        wb = 붙기(path)
    except Exception as e:
        log_once(f"⚠ 닫으려 했으나 붙지 못했습니다 — {e}")
        return False                       # 닫았다고 적지 않는다 — 다음 번에 다시 해 본다
    if wb is None:
        mark()
        return False                       # 열려 있지 않다 — 할 일이 없다

    # ★ 2026-10-27: 02:09 이 되면 **묻지 않고 그냥 저장하고 닫는다.**
    # 1분 뒤 B 컴퓨터가 출퇴근 관리로 이 파일을 열어야 하기 때문이다.
    # 예전에는 (1) 차찾아가 남으면 안 닫고 (2) 확인창을 띄워 1분을 기다렸다.
    # 그 둘 때문에 02:10 에 B 가 파일을 못 잡는 일이 거듭됐다. 둘 다 걷어낸다.
    # 차찾아는 기록에만 남긴다 — 닫는 것을 막지 않는다.
    cars = cars_to_find(wb, log)
    if cars:
        log(f"ℹ 차찾아 {len(cars)}대({', '.join(cars)}) — 그래도 닫습니다 (02:10 에 B 가 열어야 함)")

    try:
        if not wb.ReadOnly:
            wb.Save()
        wb.Close(SaveChanges=False)        # 방금 저장했다
        log(f"🔒 {os.path.basename(path)} 저장하고 닫았습니다")
    except Exception as e:
        log(f"⚠ 닫지 못했습니다 — {type(e).__name__}: {e}")
        return False

    # ★ [2026-10-28] **닫힌 것을 눈으로 확인한다.** 닫았다고 적고도 저쪽이 못 잡는 일이
    #    있었다. Close() 가 돌아왔어도 엑셀이 아직 물고 있을 수 있으니 세 번까지 본다.
    for 번 in range(3):
        time.sleep(1.0)
        if running_workbook(path) is None:
            log("✅ 닫힌 것까지 확인했습니다")
            mark()
            return True
        log(f"⚠ 아직 열려 있습니다 ({번 + 1}/3) — 다시 닫습니다")
        try:
            다시 = running_workbook(path)
            if 다시 is not None:
                다시.Close(SaveChanges=False)
        except Exception as e:
            log(f"⚠ 다시 닫기 실패 — {type(e).__name__}: {e}")
    log("🚨 끝내 닫히지 않았습니다 — B 컴퓨터가 읽기 전용으로만 열 수 있습니다")
    mark()
    return False


def watch_closed(now=None):
    """닫은 뒤 출퇴근 관리가 열 때까지, 그 엑셀이 **다시 열렸는지 지켜본다.**

    ★ [2026-10-28] 사용자 요청. 02:08 에 닫아도 누군가(또는 다른 프로그램이) 다시 열면
    02:10 에 B 컴퓨터가 읽기 전용으로만 열린다. 닫은 날이라도 이 시간 안에는 계속 본다.
    """
    now = now or datetime.datetime.now()
    지금분 = now.hour * 60 + now.minute
    닫을, 열 = close_at(), attend_at()
    if not (닫을[0] * 60 + 닫을[1] <= 지금분 <= 열[0] * 60 + 열[1]):
        return False
    if closed_day() != now.date().isoformat():
        return False                       # 아직 닫지도 않았다 — close_ops 가 할 일이다
    try:
        path = find_excel(ops_date(now))
    except FileNotFoundError:
        return False
    import pythoncom
    pythoncom.CoInitialize()
    wb = running_workbook(path)
    if wb is None:
        return False                       # 닫힌 채다 — 조용히 있는다
    log("⚠ 닫아 둔 엑셀이 다시 열려 있습니다 — 또 닫습니다")
    try:
        if not wb.ReadOnly:
            wb.Save()
        wb.Close(SaveChanges=False)
        log("🔒 다시 닫았습니다")
        return True
    except Exception as e:
        log(f"⚠ 다시 닫지 못했습니다 — {type(e).__name__}: {e}")
        return False


# ── 스스로 판올림 ───────────────────────────────────────────────────────────

TRIES_FILE = os.path.join(HOME, "판올림시도.json")
_판본때 = [0.0]


def 판숫자(text):
    """'1.6.0' → (1, 6, 0). 못 읽으면 (0, 0, 0)."""
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", (text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def 새설치본(folder=None):
    """그 자리의 설치본 가운데 **가장 높은 판** → (경로, (1,6,0)) 또는 (None, None)"""
    folder = folder or setup_dir()
    길, 판 = None, None
    try:
        이름들 = os.listdir(folder)
    except OSError:
        return None, None
    for name in 이름들:
        m = SETUP_RE.match(name)
        if not m:
            continue
        이판 = tuple(int(x) for x in m.groups())
        if 판 is None or 이판 > 판:
            길, 판 = os.path.join(folder, name), 이판
    return 길, 판


def _시도기록():
    try:
        with io.open(TRIES_FILE, encoding="utf-8") as f:
            것 = json.load(f)
        return 것 if isinstance(것, dict) else {}
    except Exception:
        return {}


def _시도적기(글, 몇번):
    try:
        os.makedirs(HOME, exist_ok=True)
        with io.open(TRIES_FILE, "w", encoding="utf-8") as f:
            json.dump({글: 몇번}, f, ensure_ascii=False)       # 지난 판 기록은 둘 필요가 없다
    except Exception:
        pass


def 기본깔기(setup):
    """설치본을 묻는 것 없이 돌린다.

    공유 폴더의 파일을 그대로 돌리면 깔리는 동안 네트워크가 끊길 수 있으니
    **먼저 이 PC 로 옮겨 놓고** 깐다. 설치본은 돌고 있는 우리를 스스로 끄고
    (installer.iss 의 InitializeSetup), 다 깔면 새것을 띄운다.
    """
    import shutil
    집 = os.path.join(HOME, "받은설치본.exe")
    os.makedirs(HOME, exist_ok=True)
    shutil.copy2(setup, 집)
    subprocess.Popen([집, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                     close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


def 판올림(now=None, 지금판=None, 깔기=None, folder=None, every=UPDATE_EVERY):
    """공유 폴더에 더 높은 판이 올라와 있으면 **스스로 깐다.**

    ★ [2026-10-28] 고칠 때마다 A 컴퓨터 자리로 가서 설치하는 것이 번거롭다는 말에
    따라 만들었다. 사무실 PC 에서 `배포.ps1` 을 돌리면 공유 폴더에 새 설치본이
    놓이고, A 는 2분 안에 그것을 보고 스스로 깐다.

    조심한 것
      · 02:00~02:20 에는 깔지 않는다 — 엑셀을 닫고 B 가 그것을 여는 참이다.
      · 같은 판으로 두 번 실패하면 더 매달리지 않는다 (2분마다 영원히 깔려 들지 않게).
      · 공유 폴더 파일을 바로 돌리지 않고 이 PC 로 옮겨 놓고 깐다.
    """
    now = now or datetime.datetime.now()
    깔기 = 깔기 or 기본깔기
    if time.time() - _판본때[0] < every:
        return False
    _판본때[0] = time.time()

    지금분 = now.hour * 60 + now.minute
    if (NO_UPDATE_FROM[0] * 60 + NO_UPDATE_FROM[1]
            <= 지금분 < NO_UPDATE_TO[0] * 60 + NO_UPDATE_TO[1]):
        return False

    길, 판 = 새설치본(folder)
    내판 = 판숫자(지금판 or VERSION)
    if 판 is None or 판 <= 내판:
        return False

    글 = ".".join(str(x) for x in 판)
    몇번 = _시도기록().get(글, 0)
    if 몇번 >= UPDATE_TRIES:
        return False
    _시도적기(글, 몇번 + 1)
    log(f"⬆ 새 판 {글} 을 보았습니다 (지금 {지금판 or VERSION}) — 묻지 않고 깝니다")
    try:
        깔기(길)
    except Exception as e:
        log(f"⚠ 판올림 실패 — {type(e).__name__}: {e}")
        return False
    return True


def request_file():
    """사무실 PC 가 우리에게 바로 건네 놓는 자리 (같은 랜의 Z:)."""
    return os.path.join(result_dir(), "요청.json")


def local_request():
    """사무실 PC 가 Z: 에 놓아 둔 요청. 없으면 None.

    폰이 올린 것을 raw.githubusercontent.com 에서 보기까지 실제로 244초가 걸렸다 —
    CDN 이 옛 것을 그대로 내주기 때문이고, 3초마다 두드려도 소용이 없었다.
    사무실 PC 는 git 으로 받으므로 몇 초면 보고, 그것을 이 자리에 놓아 준다.
    판까지 함께 담겨 있어 우리는 바깥 망을 타지 않는다. (2026-10-22)
    """
    # ★ [2026-12-13] 같은 이름(요청.json)은 이 PC 의 Z: 가 옛 내용을 보여 줄 때가 있다. GitHub 에
    #    닿지 않던 밤(인증서 오류) 2회차가 한 번도 안 들어갔다. B 가 요청마다 새 이름
    #    (요청_<id>.json)으로도 놓으므로 그것을 먼저 본다 — 새 이름은 옛 내용으로 보일 수 없다.
    try:
        한것 = last_done()
        d = result_dir()
        이름들 = sorted((n for n in os.listdir(d) if n.startswith("요청_") and n.endswith(".json")),
                        key=lambda n: os.path.getmtime(os.path.join(d, n)), reverse=True)[:5]
        for n in 이름들:
            try:
                with io.open(os.path.join(d, n), encoding="utf-8") as f:
                    r = json.load(f)
            except Exception:
                continue
            if r.get("id") not in 한것:
                return r
    except Exception as e:
        log_once(f"요청_*.json 을 보지 못했습니다 — {type(e).__name__}: {e}")
    try:
        with io.open(request_file(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


B기다림 = 30      # 초. B(사무실 PC)가 켜져 있으면 보통 4~15초에 건넨다
_깃요청 = {}      # 요청 id → (요청, GitHub 에서 처음 본 때)


def 할요청(done):
    """지금 할 요청 하나. 없으면 None.

    ★ [2026-12-31 사용자] **B 가 켜져 있으면 B 가 건넨 것을 하고, B 가 꺼져 있을 때만 직접 받아서 한다.**
    GitHub 에서 본 요청을 30초 쥐고 있다가, 그 사이 B 가 건네지 않으면 B 가 꺼진 것으로 보고 한다.
    한 요청은 id 로 한 번만 하므로 B 가 늦게 건네도 두 번 적지 않는다.
    """
    지금 = datetime.datetime.now(datetime.timezone.utc)
    try:
        새것 = fetch("print.json")
        if decide(새것, done, 지금) != "skip":
            _깃요청.setdefault(새것["id"], (새것, time.monotonic()))
    except Exception as e:
        log_once(f"GitHub 에 닿지 않아 Z: 로 건네받은 것을 봅니다 — {type(e).__name__}: {e}")
    건넨것 = local_request()
    if decide(건넨것, done, 지금) != "skip":
        _깃요청.pop(건넨것["id"], None)
        return 건넨것
    for i, (req, 본때) in list(_깃요청.items()):
        if i in done:
            del _깃요청[i]
        elif time.monotonic() - 본때 >= B기다림:
            del _깃요청[i]
            log(f"📥 B 컴퓨터가 {B기다림}초 안에 건네지 않아 직접 받은 요청을 합니다")
            return req
    return None


def tick():
    done = last_done()
    req = 할요청(done)
    if req is None:
        return
    what = decide(req, done, datetime.datetime.now(datetime.timezone.utc))
    if what == "skip":
        return
    remember(req["id"])          # 적다가 죽어도 같은 요청을 두 번 적지 않게 먼저 적는다
    if what == "stale":
        log(f"⏭ {req['at']} 요청은 10분이 지나 건너뜁니다")
        return
    # ★ [2026-11-01] **집었다고 먼저 알린다.**
    #   사무실 PC 는 우리 쪽지를 30초까지만 기다렸다. 2026-11-01 01:05 에 우리가 72대를
    #   적는 데 59초가 걸렸고, PC 는 32초에 포기해 같은 일을 또 해서 쓸모없는
    #   복사본(차고지입력_1101.xlsx)을 하나 더 만들었다.
    #   기다리는 시간만 늘리면 우리가 죽은 날 PC 가 또 서서 기다린다. 그래서
    #   **집었다는 것부터 알린다** — PC 는 집은 것을 보았을 때만 길게 기다린다.
    # 쪽지는 Z: 에 놓는다 — Z: 가 막혀도 엑셀 넣기를 붙잡지 않게 뒤에서 놓는다.
    def 쪽지():
        try:
            report(req, "working", "집었습니다 — 적는 중입니다")
        except Exception as e:
            log(f"⚠ 집었다는 쪽지를 놓지 못했습니다 — {type(e).__name__}: {e}")
    threading.Thread(target=쪽지, daemon=True, name="쪽지").start()
    하는중(f"집은 요청 {req['id']}")
    handle(req)


def 부품보기():
    """켜질 때 한 번: 인쇄 부품과 GitHub 길이 살아 있는지 기록에 남긴다 (사무실 PC 가 멀리서 본다)."""
    for 이름, 일 in (("창 없는 인쇄 부품", lambda: __import__("pypdfium2") and __import__("win32ui")),
                   ("GitHub 직접 받기", _inbox_sha)):
        try:
            log(f"점검 · {이름} {'정상' if 일() else '이상'}")
        except Exception as e:
            log(f"점검 · ⚠ {이름} 안 됨 — {type(e).__name__}: {e}")


def loop(stop):
    log(f"{APP_NAME} 시작 — 밤에는 {POLL_BUSY}초, 낮에는 {POLL_IDLE // 60}분마다 확인합니다")
    로컬기록올리기()          # 공유 폴더에 못 남긴 지난 일도 사무실 PC 에서 보이게
    부품보기()

    # ★ [2026-11-02] 엑셀에 넣는 동안에도 '살아 있다' 를 남긴다. 한 가닥에서 1분에 한 번만
    #    남기던 때는, 일이 길어지면 사무실 PC 가 '멎었다' 로 보고 손을 댔다.
    def 심장():
        while not stop.is_set():
            try:
                tell_alive(every=0)
            except Exception:
                pass
            stop.wait(20)
    threading.Thread(target=심장, daemon=True, name="심장").start()
    last_err = None
    while not stop.is_set():
        try:
            tell_alive()
            if poll_sec() == POLL_BUSY:      # 순찰하는 밤에만 미리 데워 둔다
                하는중("엑셀 데우기")
                warm_up()
            if due_to_close(datetime.datetime.now()):
                close_ops()
            else:
                watch_closed()            # 닫은 뒤 02:12 까지 다시 열렸는지 본다
            하는중("요청 보기")
            tick()
            하는중("판올림 보기")
            판올림()                      # 공유 폴더에 새 설치본이 올라왔으면 스스로 깐다
            하는중("쉼")
            last_err = None
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            if msg != last_err:          # 같은 오류(인터넷 끊김 등)를 도배하지 않는다
                log(f"⚠ {msg}")
                last_err = msg
            if os.environ.get("BUSYARD_DEBUG"):
                traceback.print_exc()
        stop.wait(poll_sec())


def selftest():
    """설치한 뒤 제대로 돌아가는지 보는 점검. 결과를 기록 파일에 적고 끝낸다.
    창이 없는 프로그램이라 화면에 띄울 수 없으므로 기록으로 남긴다."""
    bad = 0
    for yard, want in (("new", 196), ("old", 90)):
        n = len(block_cells(yard))
        log(f"점검 · {yard} 자리표 {n}칸 ({'정상' if n == want else '이상, ' + str(want) + '칸이어야 한다'})")
        bad += n != want
    try:
        fetch("print.json")
        log("점검 · 우편함 읽기 정상")
    except Exception as e:
        bad += 1
        log(f"점검 · 우편함 읽기 실패 — {type(e).__name__}: {e}")
    try:
        os.makedirs(result_dir(), exist_ok=True)
        probe = os.path.join(result_dir(), "점검.tmp")
        with io.open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        log(f"점검 · 결과를 놓을 자리 정상 ({result_dir()})")
    except Exception as e:
        bad += 1
        log(f"점검 · 결과를 놓을 수 없다 — {type(e).__name__}: {e}")
    try:
        import win32com.client
        import pythoncom
        pythoncom.CoInitialize()
        excel = win32com.client.DispatchEx("Excel.Application")
        ver = excel.Version
        excel.Quit()
        log(f"점검 · 엑셀 {ver} 정상")
    except Exception as e:
        bad += 1
        log(f"점검 · 엑셀을 열 수 없다 — {type(e).__name__}: {e}")
    log(f"점검 · {'모두 정상' if not bad else str(bad) + '가지 이상'}")
    return 1 if bad else 0


def main():
    """창도 트레이 아이콘도 없다. 보이지 않게 돌면서 엑셀만 고친다.
    무엇을 적었는지는 기록 파일에만 남는다. 끄려면 시작 메뉴의 [끄기]."""
    if "--인쇄만들기" in sys.argv:
        i = sys.argv.index("--인쇄만들기")
        try:
            피디에프만들기(*sys.argv[i + 1:i + 4])
        except Exception as e:
            with io.open(sys.argv[i + 3] + ".오류", "w", encoding="utf-8") as f:
                f.write(f"{type(e).__name__}: {e}")
            sys.exit(1)
        sys.exit(0)
    if "--부품점검" in sys.argv:      # 만든 뒤 한 번: 묶음에 빠진 것이 없는가 (0 이면 정상)
        i = sys.argv.index("--부품점검")
        바로인쇄(sys.argv[i + 1], 프린터="Microsoft Print to PDF", 파일=sys.argv[i + 2])
        sys.exit(0 if _inbox_sha() else 1)
    if "--점검" in sys.argv or "--selftest" in sys.argv:
        sys.exit(selftest())
    loop(threading.Event())


if __name__ == "__main__":
    main()
