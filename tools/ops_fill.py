# -*- coding: utf-8 -*-
"""순찰 판을 그날 "입출차 운영관리" 엑셀의 6차고지 칸에 그대로 써 넣는다.

지금까지는 인쇄물을 옆자리 직원에게 건네주고 손으로 옮겨 적었다. 폰이 올린 판이
이미 PC 에 오므로(tools/inbox.py), 그 판을 원본 엑셀에 직접 넣는다.

넣는 곳: `고정차고지_입력` 시트의 **38~97행**. 이 블록이 6차고지다
(1~21행 2차고지, 23~34행 1차고지 — `차량및키확인` 시트의 수식이 이 범위로 차고지를 가른다).
한 자리가 세 줄(차량번호 / 이름 / 시각)인 격자가 인쇄 양식과 똑같고 **행만 35줄** 밀려 있다.
이름과 시각은 수식이라 **차량번호만** 넣으면 저절로 채워진다.

파일 찾기는 "출퇴근 관리" 프로그램(main.py find_todays_excel_path)과 같은 방식이다.
날짜는 **근무일 + 1** — 밤에 세워 둔 차는 다음 날 아침 나가는 차라서다.

쓰기는 엑셀 자체(COM)로 한다. 파이썬으로 직접 쓰면 그림과 프린터 설정이 날아간다.
다른 사람이 열어 두었으면 읽기 전용으로 열리므로, 건드리지 않고 누가 열었는지 알린다.

    python tools/ops_fill.py            # 오늘 판을 내일 파일에 넣는다
    python tools/ops_fill.py 2026-09-26 # 넣을 엑셀 날짜를 직접
"""
# 2026-12-11 절대규칙: 내 근무 시간이 아니면 안 돈다 (D:/업무관리/공용/문지기.py). 판단이 안 서면 닫는다.
if __name__ == "__main__":
    import os as _os, sys as _sys
    try:
        _sys.path.append("D:/업무관리/공용")
        import 문지기 as _문지기
        _문지기.지키기(getattr(_sys, "orig_argv", []), _os.getcwd())
    except Exception:
        _os._exit(0)

import datetime
import json
import os
import gc
import re
import shutil
import subprocess
import time
import sys

import openpyxl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 공유 폴더는 업무관리\설정.json 하나에서 본다 (새 PC 로 옮길 때 고칠 곳이 한 군데이게).
# 설정을 못 읽으면 아래 예비 값으로 돈다.
BASE = r"Z:\교통사업처_버스운영센터\상황실"
try:
    import sys as _sys
    if r"D:\\업무관리\\공용" not in _sys.path:
        _sys.path.insert(0, r"D:\\업무관리\\공용")
    import 설정 as _설정
    BASE = _설정.상황실()
except Exception:
    pass
KEYWORD = "입출차 운영관리"          # 그날 폴더에 있는 다른 엑셀과 가르는 말
# A 컴퓨터가 "적었다/못 적었다" 를 놓아 두는 쪽지 (agent/agent.py 가 쓴다)
AGENT_RESULT = os.path.join(BASE, "받아쓰기", "결과.json")
# A 컴퓨터가 1분에 한 번 "나 돌고 있다" 를 남기는 자리
AGENT_ALIVE = os.path.join(BASE, "받아쓰기", "살아있음.json")
# 이 PC 가 폰의 요청을 A 컴퓨터에 **바로** 건네는 자리.
#   raw.githubusercontent.com 은 CDN 이라 폰이 올린 것이 A 에게 보이기까지
#   실제로 244초가 걸렸다 (3초마다 76번 확인하고서야). 반면 이 PC 는 git 으로
#   받으므로 몇 초면 본다. 그래서 이 PC 가 본 것을 같은 랜의 Z: 에 그대로 놓아 준다.
#   판까지 함께 담으므로 A 는 바깥 망을 한 번도 타지 않는다. (2026-10-22)
AGENT_REQUEST = os.path.join(BASE, "받아쓰기", "요청.json")
SHEET = "고정차고지_입력"
# 차고지마다 이 시트 안의 자리가 다르다.
#   신차고지(6차고지)   : 38~97행 — 인쇄 양식 3행이 38행이라 35줄 아래
#   구차고지(1·2차고지) : 1~34행 — 인쇄 양식과 행이 그대로 겹친다
YARDS = {
    "new": {"data": "yard-data.js", "first": 38, "last": 97, "offset": 35},
    "old": {"data": "yard-old-data.js", "first": 1, "last": 34, "offset": 0},
}
FIRST_ROW, LAST_ROW = YARDS["new"]["first"], YARDS["new"]["last"]
ROW_OFFSET = YARDS["new"]["offset"]

# 한 자리는 세 줄이다 — 1행 차량번호(수식 없음), 2행 이름, 3행 출근시각.
# 2·3행은 차량번호를 보고 끌어오는 수식이라 절대 건드리지 않는다. 우리는 1행만 쓴다.
#
# 넣을 때마다 원본 옆에 보기용 복사본을 새로 뜬다 — 이름은 차고지입력_MMDD.xlsx.
# 원본이 열려 있어 손을 못 댈 때도 이 복사본은 늘 남는다.
COPY_NAME = "차고지입력_{:%m%d}.xlsx"

# "최종 인쇄" 는 이 시트를 그대로 뽑는다 — 사무실에서 손으로 뽑던 바로 그 모양이다.
# 차량번호 밑에 이름과 출근시각이 수식으로 따라 붙어 있어 순찰용 양식보다 쓸모가 많다.
PRINT_AREA = {"new": "A36:O97", "old": "A1:O34"}
LANDSCAPE = {"old"}                  # 1차고지는 가로 한 장


def target_date(now=None):
    """넣을 엑셀의 날짜 = 근무일 + 1 (근무일은 오전 9시에 넘어간다)"""
    now = now or datetime.datetime.now()
    day = now.date() - datetime.timedelta(days=1) if now.hour < 9 else now.date()
    return day + datetime.timedelta(days=1)


def 월폴더(root, date):
    """'00 YYYYMM' 폴더. ★ [2026-12-31] 2027년 1월은 상황실이 '00 2027 01' 로 띄어 써서 아무도 대장을 못 찾았다 —
    숫자만 보고 찾는다. 둘 다 있으면 그날 폴더가 든 쪽. 없으면 None."""
    숫자 = f"00{date:%Y%m}"
    들 = [os.path.join(root, d) for d in sorted(os.listdir(root), key=len)
         if "".join(c for c in d if c.isdigit()) == 숫자 and os.path.isdir(os.path.join(root, d))]
    return next((m for m in 들 if any(x.startswith(f"{date:%m%d}") for x in os.listdir(m))), 들[0] if 들 else None)


def find_excel(date, base=BASE):
    """연도 'NN YYYY' / 월 '00 YYYYMM' / 일 'MMDD*' 폴더를 따라가 그날 파일을 찾는다"""
    year = str(date.year)
    root = next((os.path.join(base, d) for d in sorted(os.listdir(base))
                 if d.split()[-1:] == [year] and os.path.isdir(os.path.join(base, d))), None)
    if not root:
        raise FileNotFoundError(f"{year} 연도 폴더 없음 — {base}")

    month = 월폴더(root, date)
    if not month:
        raise FileNotFoundError(f"{date:%Y%m} 월 폴더 없음 — {root}")

    day = next((os.path.join(month, d) for d in sorted(os.listdir(month))
                if d.startswith(f"{date:%m%d}") and os.path.isdir(os.path.join(month, d))), None)
    if not day:
        raise FileNotFoundError(f"{date:%m%d} 날짜 폴더 없음 — {month}")

    hits = [f for f in sorted(os.listdir(day))
            if KEYWORD in f and f.endswith(('.xlsx', '.xlsm', '.xls')) and not f.startswith('~$')]
    if not hits:
        raise FileNotFoundError(f"{KEYWORD} 파일 없음 — {day}")
    # '복사본 …' 같은 것보다 그날 날짜로 시작하는 파일을 먼저 본다
    hits.sort(key=lambda f: (not f.startswith(f"{date:%m%d}"), f))
    return os.path.join(day, hits[0])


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


def copy_path(orig, date):
    """원본 옆 복사본의 경로 (만들지는 않는다)"""
    return os.path.join(os.path.dirname(orig), COPY_NAME.format(date))


def make_copy(orig, date):
    """원본 옆에 차고지입력_MMDD.xlsx 를 새로 뜬다.

    시트를 덜어내지 않고 통째로 복사한다 — 이름·시각 수식이 `출근순서`, `일요일DATA`
    시트를 보고 있어서, 차고지 시트만 떼면 이름과 시각이 #REF! 로 깨진다.
    대신 열었을 때 차고지 시트가 바로 보이도록 맨 뒤로 옮겨 놓는다(fill 에서).
    """
    dst = copy_path(orig, date)
    shutil.copy2(orig, dst)
    return dst


def block_cells(yard="new"):
    """순회 자리 이름 -> 이 시트의 (행, 열). 인쇄 양식 칸을 차고지만큼 내린 것이다."""
    cfg = YARDS.get(yard, YARDS["new"])
    with open(os.path.join(ROOT, "src", cfg["data"]), encoding="utf-8") as f:
        text = f.read()
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])
    cells = {}
    for c in data["cells"]:
        if c["kind"] != "spot":
            continue
        m = re.match(r"([A-Z]+)(\d+)", c["xl"])
        col = 0
        for ch in m.group(1):
            col = col * 26 + (ord(ch) - 64)
        cells[c["label"]] = (int(m.group(2)) + cfg["offset"], col)
    return cells


def _runs(want):
    """{(행, 열): 값} 을 가로로 이어진 토막으로 묶는다. (행, 첫 열, [값...]) 을 준다."""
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


def opened_by(path):
    """열어 둔 사람의 이름. 엑셀이 옆에 남기는 '~$' 파일에 적혀 있다.

    그 파일은 엑셀이 붙들고 있어 그냥은 못 연다. 공유 모드로 열어 읽는다.
    이름을 못 읽으면 "다른 사람" 이라고만 한다 — 닫아 달라고 말하는 데는 그걸로 족하다.
    """
    lock = os.path.join(os.path.dirname(path), "~$" + os.path.basename(path))
    if not os.path.exists(lock):
        return None
    try:
        import win32con
        import win32file
        h = win32file.CreateFile(
            lock, win32con.GENERIC_READ,
            win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
            None, win32con.OPEN_EXISTING, 0, None)
        try:
            raw = win32file.ReadFile(h, 128)[1]
        finally:
            win32file.CloseHandle(h)
        return _name_in(raw) or "다른 사람"
    except Exception:
        return "다른 사람"


def _name_in(raw):
    """잠금 파일에 적힌 이름.

    첫 바이트가 글자 수이고 그다음이 이름이다 (04 'user'). 엑셀 판에 따라 두 바이트
    문자로 적히기도 해서 둘 다 본다. 글자가 깨지면 이름이 아니라고 보고 넘긴다.
    """
    if not raw:
        return None
    n = raw[0]
    if not 1 <= n <= 20:
        return None
    for text in (raw[1:1 + n].decode("cp949", "ignore"),
                 raw[1:1 + n * 2].decode("utf-16-le", "ignore")):
        name = "".join(ch for ch in text if ch.isprintable()).strip()
        # 글자 수가 앞에 적힌 수와 맞아야 제대로 읽은 것이다. 아니면 "다른 사람" 으로 둔다 —
        # 닫아 달라고 말하는 데에 이름이 꼭 필요한 것은 아니다.
        if len(name) == n and any(ch.isalnum() for ch in name):
            return name
    return None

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


def fill(path, board, cells=None, show_sheet=False, found=None):
    """그 차고지 칸을 싹 비우고 판대로 써 넣는다. (넣은 대수, 빈 칸 수) 를 돌려준다.

    승용차는 넣지 않는다 — 2차 순찰 전에 빠질 차라 운영관리에 남길 것이 아니다.
    """
    cells = cells or block_cells(board.get("yard", "new"))
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()

    # DispatchEx — 사장님이 열어 둔 엑셀에 붙지 않고 우리 것만 따로 띄운다.
    # 붙으면 우리가 끝내며 Quit 할 때 열어 두신 문서까지 닫아 버린다.
    excel = win32com.client.DispatchEx("Excel.Application")
    excel.DisplayAlerts = False
    try:
        excel.Visible = False
        excel.ScreenUpdating = False
    except Exception:
        pass                          # 갓 띄운 엑셀이 아직 못 받는 때가 있다 — 그냥 진행
    wb = excel.Workbooks.Open(path, UpdateLinks=0)
    try:
        # 이 통합문서는 VLOOKUP 이 많아, 한 칸 쓸 때마다 다시 계산하면 몇 분씩 걸린다.
        # 다 쓰고 나서 한 번만 계산한다 (통합문서를 연 뒤에야 바꿀 수 있는 설정이다).
        excel.Calculation = -4135      # xlCalculationManual
        try:
            excel.EnableEvents = False     # 칸마다 딸려 도는 것을 멈춘다 (7초 → 1초)
        except Exception:
            pass
        if wb.ReadOnly:
            who = opened_by(path) or "누군가"
            raise PermissionError(f"{who} 님이 엑셀을 열어 두어 쓸 수 없습니다 — 닫은 뒤 다시 눌러 주세요")
        ws = wb.Worksheets(SHEET)

        # 1회차를 돌기 전까지 이 블록은 어차피 비어 있다. 통째로 지우고 판대로 새로 쓴다.
        want = {}                             # (행, 열) -> 넣을 번호 (없으면 None = 빈 칸)
        for rc in cells.values():
            want[rc] = None
        written = 0
        for spot, e in board["entries"].items():
            rc = cells.get(_label_of(int(spot), board.get("yard", "new")))
            if not rc or e.get("status") != "filled" or not e.get("plate"):
                continue                      # 공차와 승용차는 빈 칸으로 둔다
            want[rc] = int(e["plate"])
            written += 1

        # 한 칸씩 건드리면 엑셀이 칸마다 수식 관계를 다시 훑어 몇 분이 걸린다.
        # 가로로 이어진 칸은 한 번에 넘긴다 (자리 칸은 병합된 적이 없어 안전하다).
        for row, col, run in _runs(want):
            ws.Range(ws.Cells(row, col), ws.Cells(row, col + len(run) - 1)).Value = (tuple(run),)
        if show_sheet:
            # 열었을 때 차고지 칸이 바로 보이게 이 시트를 펴 둔 채로 저장한다.
            # (시트를 '옮기면' 엑셀이 다른 통합문서로 떼어 내 버린다 — 옮기지 않는다.)
            try:
                excel.Visible = True      # 우리 전용 엑셀이라 남의 문서에 영향이 없다
                ws.Activate()
            except Exception:
                pass
        excel.Calculation = -4105  # xlCalculationAutomatic — 저장 전에 수식을 채운다
        wb.Save()
        if found is not None:
            cars = cars_to_find(wb)
            if cars is not None:
                found[:] = cars
    finally:
        try:
            wb.Close(SaveChanges=False)
        except Exception:
            pass
        try:
            excel.ScreenUpdating = True
            excel.Visible = False
        except Exception:
            pass
        quit_excel(excel, ws, wb)
    return written, len(cells) - written


_LABELS = {}


def _labels(yard="new"):
    """순회 번호 -> 자리 이름"""
    if yard not in _LABELS:
        cfg = YARDS.get(yard, YARDS["new"])
        with open(os.path.join(ROOT, "src", cfg["data"]), encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        _LABELS[yard] = {c["spot"]: c["label"] for c in data["cells"] if c["kind"] == "spot"}
    return _LABELS[yard]


def _label_of(spot, yard="new"):
    return _labels(yard).get(spot)


def run(board_date=None, date=None, log=print, yard="new", out=None):
    """폰이 올린 판을 엑셀에 넣는다. 한 줄 요약을 돌려준다.

    board_date 는 순찰한 근무일, date 는 넣을 엑셀의 날짜(기본 근무일+1)다.
    PC 시계가 아니라 폰이 보낸 판의 날짜를 따라간다 — 자정을 넘겨 눌러도 어긋나지 않는다.
    """
    import inbox
    board_date = board_date or inbox.work_date()
    if date is None:
        date = datetime.date.fromisoformat(board_date) + datetime.timedelta(days=1)
    board = inbox.fetch(board_date, yard)
    if board is None:
        raise FileNotFoundError(f"폰이 올린 {board_date} 판이 없습니다 — 폰 [진단] → PC 전송 확인")

    orig = find_excel(date)
    log(f"📋 [엑셀] {os.path.basename(orig)}")

    # 원본에 바로 적는다. 전에는 복사본에 적고 원본에 또 적어, 같은 값을 두 벌 넣느라
    # 두 배로 걸렸다. 누가 열어 두어 원본을 못 고칠 때만 복사본으로 돌아간다.
    who = opened_by(orig)
    if not who:
        found = []
        written, _ = fill(orig, board, found=found)
        tail = find_text(found)
        log(f"✅ [엑셀] 원본에 {written}대 넣음{tail}")
        if out is not None:
            out["path"] = orig               # 뽑을 것은 이 파일이다
        return f"{date:%m/%d} 원본에 {written}대 넣음{tail}"

    log(f"🔒 [엑셀] 원본은 {who} 님이 열어 두어 복사본에 넣는다")
    dst = make_copy(orig, date)
    written, _ = fill(dst, board, show_sheet=True)
    log(f"📄 [엑셀] {os.path.basename(dst)} — {written}대")
    if out is not None:
        out["path"] = dst
    return (f"{date:%m/%d} {written}대 — {os.path.basename(dst)} "
            f"(원본은 {who} 님이 열어 두어 그대로 둠)")


def fill_original(board, orig=None, date=None, log=print):
    """원본에도 넣는다. 누가 열어 두었으면 건드리지 않고 그 사실만 알린다."""
    orig = orig or find_excel(date or target_date())
    who = opened_by(orig)
    if who:
        log(f"🔒 [엑셀] 원본은 {who} 님이 열어 두어 건너뜀")
        return f"원본은 {who} 님이 열어 두어 그대로 둠 (닫은 뒤 트레이에서 다시)"
    try:
        written, _ = fill(orig, board)
    except PermissionError as e:
        log(f"🔒 [엑셀] {e}")
        return str(e)
    log(f"✅ [엑셀] 원본에 {written}대 넣음")
    return f"원본에 {written}대 넣음"


def read_board(yard="old", date=None, log=print):
    """원본 엑셀에 지금 적혀 있는 자리들을 읽는다 (2차 순찰의 밑바탕).

    읽기만 하므로 다른 사람이 열어 두어도 된다. 1행의 차량번호만 가져온다 —
    2·3행은 그 번호를 보고 끌어오는 수식이라 값이 아니다.
    """
    date = date or target_date()
    path = find_excel(date)
    log(f"📥 [엑셀] {os.path.basename(path)} 에서 읽는 중...")
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        ws = wb[SHEET]
        cells = block_cells(yard)
        spot_of = {label: spot for spot, label in _labels(yard).items()}
        entries = {}
        for label, (row, col) in cells.items():
            v = ws.cell(row, col).value
            if v is None:
                continue
            text = str(v).strip()
            if text.isdigit() and len(text) == 4:
                entries[str(spot_of[label])] = {"plate": text, "status": "filled", "round": 1}
    finally:
        wb.close()
    log(f"📥 [엑셀] {len(entries)}대 읽음")
    return entries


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


def plate_of(v):
    """셀 값에서 네 자리 차량번호만 꺼낸다. 차량번호가 아니면 None."""
    if v in (None, ""):
        return None
    text = str(int(v)) if isinstance(v, float) else str(v).strip()
    return text if text.isdigit() and len(text) == 4 else None


def scheduled_cars(path=None, date=None):
    """내일 운행할 차량 번호들 ('차량및키확인' 시트 C4:C137).

    엑셀을 띄우지 않고 읽는다 — 누가 열어 두고 있어도 되고, 빠르다.
    이것은 '내일 나가는 차 전부' 이지, 오늘 밤 찾아다닐 목록이 아니다.
    찾아다닐 목록은 checklist_cars() 를 쓴다.
    """
    path = path or find_excel(date or target_date())
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if FIND_SHEET not in wb.sheetnames:
            return []
        ws = wb[FIND_SHEET]
        out = []
        for row in range(FIND_FROM, FIND_TO + 1):
            text = plate_of(ws.cell(row, 3).value)
            if text:
                out.append(text)
        return out
    finally:
        wb.close()


REST_SHEET = "차고지참고"              # 차량번호 · 내일 출근시간(수식) · 서 있는 자리
REST_COLS = (2, 5, 8, 11, 14, 17, 20)  # B·E·H·K·N·Q·T 가 차량번호, 바로 옆 칸이 시간 또는 "휴차"
REST_MARK = "휴차"


def resting_cars(path=None, date=None):
    """내일 나가지 않는 차('휴차')들. '차고지참고' 시트에서 읽는다.

    그 시트는 (차량번호, 출근시간, 자리) 가 일곱 벌 가로로 늘어서 있고,
    출근시간 자리에 수식이 "휴차" 를 끌고 오면 내일 안 나가는 차다.
    오늘 밤 찾아다닐 까닭이 없으므로 점검 목록에서 뺀다.
    """
    path = path or find_excel(date or target_date())
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if REST_SHEET not in wb.sheetnames:
            return set()
        ws = wb[REST_SHEET]
        out = set()
        for row in ws.iter_rows(min_col=1, max_col=max(REST_COLS) + 1, values_only=True):
            for col in REST_COLS:
                if len(row) <= col:
                    continue
                plate = plate_of(row[col - 1])
                if plate and REST_MARK in str(row[col] or ""):
                    out.add(plate)
        return out
    finally:
        wb.close()


def pending_cars(path=None, date=None):
    """아직 차고지에서 못 찾은 차들 — '차량및키확인' D열에 "차찾아" 가 선 것.

    그 수식은 `IF(COUNTIF(고정차고지_입력!$A$1:$O$97, 차량번호)=1, "", "차찾아!!")` 다.
    A1:O97 은 **구차고지와 신차고지 두 블록 전부**이므로, 1차고지에서 본 차도
    신차고지 1차에 적은 차도 이미 빠져 있다. 엑셀에 적어 넣은 뒤라야 뜻이 있다.
    """
    path = path or find_excel(date or target_date())
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        if FIND_SHEET not in wb.sheetnames:
            return []
        ws = wb[FIND_SHEET]
        out = []
        for row in range(FIND_FROM, FIND_TO + 1):
            plate = plate_of(ws.cell(row, 3).value)
            if not plate:
                continue
            if FIND_MARK in str(ws.cell(row, 4).value or ""):
                out.append(plate)
        return out
    finally:
        wb.close()


def checklist_cars(path=None, date=None):
    """오늘 밤 아직 찾아다녀야 할 차들. (목록, 헤아린 것) 을 돌려준다.

    바탕은 '차량및키확인' 의 "차찾아" 이고, 거기서 '차고지참고' 의 휴차를 또 뺀다.

    2026-10-20: 전에는 내일 운행차량(C열)을 통째로 내려보냈다. 그래서 2회차 인쇄에서
    '아직 못 본 차' 가 백 대 넘게 떴다 — 1차고지에 서 있는 차도, 신차고지 1차에
    적은 차도, 내일 안 나가는 휴차도 전부 섞여 있었다. 한두 대만 남아야 맞다.
    """
    path = path or find_excel(date or target_date())
    찾을것 = pending_cars(path)
    휴차 = resting_cars(path)
    남은것 = [p for p in 찾을것 if p not in 휴차]
    헤아림 = {
        "운행": len(scheduled_cars(path)),
        "차찾아": len(찾을것),
        "휴차": len(휴차),
        "휴차뺌": len(찾을것) - len(남은것),
        "남은것": len(남은것),
    }
    return 남은것, 헤아림


def print_ops(path, yard="new"):
    """운영관리 엑셀의 고정차고지_입력 시트를 그대로 기본 프린터로 뽑는다.

    사무실에서 손으로 하던 것과 같다 — 파일을 열고 그 시트를 인쇄한다.
    인쇄 영역만 그 차고지 블록으로 맞춘다 (신차고지 A36:O97, 구차고지 A1:O34).
    원본이 아니라 복사본을 뽑으므로 원본의 인쇄 설정은 건드리지 않는다.
    """
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()

    excel = win32com.client.DispatchEx("Excel.Application")   # 남의 엑셀에 붙지 않는다
    excel.DisplayAlerts = False
    try:
        excel.Visible = False
    except Exception:
        pass
    # 뽑기만 할 것이니 읽기 전용으로, 링크도 갱신하지 않고 연다 (6.1초 → 4.1초)
    wb = excel.Workbooks.Open(path, ReadOnly=True, UpdateLinks=0)
    try:
        ws = wb.Worksheets(SHEET)
        page_setup(excel, ws, yard)
        ws.PrintOut()
    finally:
        try:
            wb.Close(SaveChanges=False)
        except Exception:
            pass
        quit_excel(excel, ws, wb)
    return os.path.basename(path)


def run_final(board_date=None, date=None, log=print, yard="new", recorded=None, printed=False):
    """엑셀 양식 그대로 한 장 뽑는다 (2회차를 마친 뒤 쓰는 마무리).

    printed 면 A 컴퓨터가 적고 뽑는 것까지 끝냈다 — 여기서 또 뽑지 않는다.
    recorded 면 A 가 적기는 했으니 적지 않고, 그 원본을 뽑기만 한다.
    둘 다 없으면 여기서 적고, 적은 그 파일을 뽑는다.
    """
    import inbox
    board_date = board_date or inbox.work_date()
    when = date or (datetime.date.fromisoformat(board_date) + datetime.timedelta(days=1))
    if printed:
        log("🖨 [엑셀] A 컴퓨터가 적고 뽑는 것까지 끝냈다")
        return recorded or "A 컴퓨터가 적고 인쇄까지"
    if recorded:
        src = find_excel(when)
        log(f"🖨 [엑셀] {os.path.basename(src)} 를 있는 그대로 인쇄 ({recorded})")
        print_ops(src, yard)
        return f"{recorded} · 엑셀 양식으로 인쇄"
    out = {}
    summary = run(board_date=board_date, date=date, log=log, yard=yard, out=out)
    dst = out.get("path") or find_excel(when)      # 적은 그 파일을 뽑는다
    log(f"🖨 [엑셀] {os.path.basename(dst)} 를 그대로 인쇄")
    print_ops(dst, yard)
    return summary + " · 엑셀 양식으로 인쇄"


def run_original(board_date=None, date=None, log=print, yard="new"):
    """원본에만 넣는다 (트레이에서 나중에 다시 누를 때)."""
    import inbox
    board_date = board_date or inbox.work_date()
    if date is None:
        date = datetime.date.fromisoformat(board_date) + datetime.timedelta(days=1)
    board = inbox.fetch(board_date, yard)
    if board is None:
        raise FileNotFoundError(f"폰이 올린 {board_date} 판이 없습니다")
    return f"{date:%m/%d} " + fill_original(board, date=date, log=log)


def main(argv):
    date = datetime.date.fromisoformat(argv[0]) if argv else None
    try:
        print(run(date=date))
    except Exception as e:
        print(f"실패: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main([a for a in sys.argv[1:] if not a.startswith("--")]))
