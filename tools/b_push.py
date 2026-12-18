# -*- coding: utf-8 -*-
"""B 컴퓨터에서 이미 열려 있는 운영관리 엑셀에 순찰 판을 밀어 넣고 저장한다 (2026-12-13).

A 가 엑셀을 못 넣었는데 02:15 에 B 의 출퇴근 관리가 그 파일을 열어 버렸을 때를 위한 것이다.
출퇴근 관리가 관리자 권한이라 그 엑셀도 관리자 권한 — 이 스크립트도 **가장 높은 권한**으로
돌아야 붙는다 (예약 작업 'B밀어넣기', 등록은 B밀어넣기_등록.ps1).

  1) 열려 있으면 그 통합문서에 직접 쓰고 저장한다 (프로그램을 끄지 않는다)
  2) 안 열려 있으면 NAS 의 파일을 따로 열어 쓰고 저장한다
판은 Z: 받아쓰기\\요청.json(가장 새 것)에 든 것을 쓴다. 칸 주소는 판이 실어 온 cells 만 믿는다.

    python tools/b_push.py              # 쓰고 저장한다
    python tools/b_push.py --보기       # 쓰지 않고 지금 몇 대인지만 본다
"""
import datetime
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ops_fill

LOG = r"D:\업무관리\자료\B밀어넣기.log"
SHEET = ops_fill.SHEET


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def newest_request():
    d = os.path.join(ops_fill.BASE, "받아쓰기")
    cands = glob.glob(os.path.join(d, "요청_*.json")) + [os.path.join(d, "요청.json")]
    cands = [c for c in cands if os.path.exists(c)]
    best = None
    for c in sorted(cands, key=os.path.getmtime, reverse=True):
        try:
            with open(c, encoding="utf-8") as f:
                r = json.load(f)
        except Exception:
            continue
        if isinstance(r.get("board"), dict) and r["board"].get("entries"):
            best = r
            break
    return best


def cells_of(board):
    """판이 실어 온 칸 주소만 믿는다 (agent.cells_of 와 같다)."""
    xl = board.get("cells")
    yard = board.get("yard", "new")
    if not isinstance(xl, dict) or not xl:
        return ops_fill.block_cells(yard)
    offset = ops_fill.YARDS.get(yard, ops_fill.YARDS["new"])["offset"] if hasattr(ops_fill, "YARDS") else 35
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


def wanted(board):
    cells = cells_of(board)
    want = {rc: None for rc in cells.values()}
    n = 0
    for spot, e in board["entries"].items():
        rc = cells.get(int(spot))
        if not rc or e.get("status") != "filled" or not e.get("plate"):
            continue
        want[rc] = int(e["plate"])
        n += 1
    return want, n


def in_rot(path):
    """이 PC 의 엑셀에 그 문서가 열려 있는가. GetObject 는 안 열려 있으면 **새로 열려고 해서**
    A 가 쥐고 있을 때 '읽기 전용' 창이 뜨고 멎었다 (2026-12-15, 12-19). 먼저 이것으로 본다."""
    import pythoncom
    ctx = pythoncom.CreateBindCtx(0)
    고른 = lambda t: os.path.basename(t).lower().replace("[", "(").replace("]", ")")   # 엑셀은 [ ] 를 ( ) 로 부른다
    for m in pythoncom.GetRunningObjectTable():
        try:
            if 고른(m.GetDisplayName(ctx, None)) == 고른(path):
                return True
        except Exception:
            continue
    return False


def count_filled(ws, want):
    return sum(1 for (r, c) in want if isinstance(ws.Cells(r, c).Value2, (int, float)))


def main(argv):
    only_look = "--보기" in argv
    req = newest_request()
    if not req:
        log("⚠ Z: 에서 판이 든 요청을 찾지 못했습니다")
        return 1
    board = req["board"]
    date = datetime.date.fromisoformat(board["date"]) + datetime.timedelta(days=1)
    path = ops_fill.find_excel(date)
    want, n = wanted(board)
    log(f"📋 요청 {req.get('id')} · 판 {board['date']} {n}대 · 엑셀 {os.path.basename(path)}")

    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    opened = True
    own = None
    try:
        if not in_rot(path):
            raise LookupError("B 에 열려 있지 않음")
        wb = win32com.client.GetObject(path)      # 열려 있는 그 통합문서에 붙는다
        excel = wb.Application
        log("🔗 B 에서 열려 있는 통합문서에 붙었습니다")
    except Exception:
        opened = False
        who = ops_fill.opened_by(path)
        if who:
            log(f"⚠ 열려 있다고 나오지만({who}) B 컴퓨터가 아닙니다 — A 컴퓨터 엑셀을 저장하고 닫은 뒤 다시 보내 주세요")
            return 1
        own = excel = win32com.client.DispatchEx("Excel.Application")
        excel.DisplayAlerts = False
        wb = excel.Workbooks.Open(path, UpdateLinks=0)
        log("📂 열려 있지 않아 따로 열었습니다")
    try:
        if wb.ReadOnly:
            log("⚠ 읽기 전용으로 열려 있어 저장할 수 없습니다")
            return 1
        ws = wb.Worksheets(SHEET)
        log(f"지금 {count_filled(ws, want)}대 들어 있음 (판은 {n}대)")
        if only_look:
            return 0
        calc, ev = excel.Calculation, excel.EnableEvents
        try:
            excel.Calculation = -4135
            excel.EnableEvents = False
            for row, col, run in ops_fill._runs(want):
                ws.Range(ws.Cells(row, col), ws.Cells(row, col + len(run) - 1)).Value = (tuple(run),)
        finally:
            excel.EnableEvents = ev
            excel.Calculation = calc if calc in (-4105, -4135, 2) else -4105
        excel.Calculation = -4105
        wb.Save()
        log(f"✅ {count_filled(ws, want)}대로 저장했습니다 ({'열려 있던 통합문서' if opened else '따로 연 파일'})")
        if opened:
            try:        # 출퇴근 관리가 스스로 다시 읽게 신호를 놓는다
                with open(r"D:\업무관리\자료\엑셀바뀜.txt", "w", encoding="utf-8") as f:
                    f.write(str(time.time()))
                log("🔔 출퇴근 관리에 다시 읽으라는 신호를 놓았습니다")
            except Exception as e:
                log(f"⚠ 신호를 놓지 못했습니다 — {e}")
        return 0
    finally:
        if own is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
            try:
                own.Quit()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:
        log(f"⚠ {type(e).__name__}: {e}")
        sys.exit(1)
