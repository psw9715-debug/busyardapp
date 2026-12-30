# -*- coding: utf-8 -*-
"""tools/inbox.py 검사 — 폰이 올린 판을 인쇄용 엑셀에 제대로 채우는가

    python -m unittest tools/test_inbox.py
"""
import datetime
import os
import sys
import tempfile
import unittest

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json
import inbox  # noqa: E402

GREY = "FF8F8F8F"


def board(entries):
    return {"date": "2026-09-21", "yard": "new", "layout": inbox.current_layout(),
            "updatedAt": "2026-09-21T01:02:03.000Z", "entries": entries}


class WorkDate(unittest.TestCase):
    def test_before_nine_is_previous_day(self):
        self.assertEqual(inbox.work_date(datetime.datetime(2026, 9, 21, 8, 59)), "2026-09-20")

    def test_from_nine_is_same_day(self):
        self.assertEqual(inbox.work_date(datetime.datetime(2026, 9, 21, 9, 0)), "2026-09-21")


class Decide(unittest.TestCase):
    """폰이 보낸 인쇄 요청을 PC 가 어떻게 다룰지"""
    NOW = datetime.datetime(2026, 9, 21, 13, 0, 0, tzinfo=datetime.timezone.utc)

    def req(self, id_, minutes_ago):
        at = (self.NOW - datetime.timedelta(minutes=minutes_ago)).isoformat().replace("+00:00", "Z")
        return {"id": id_, "date": "2026-09-21", "at": at}

    def test_new_fresh_request_prints(self):
        self.assertEqual(inbox.decide(self.req("a", 0.1), "old", self.NOW), "print")

    def test_same_request_is_not_printed_twice(self):
        self.assertEqual(inbox.decide(self.req("a", 0.1), "a", self.NOW), "skip")

    def test_old_request_is_not_printed(self):
        # PC 가 꺼져 있던 동안 쌓인 요청이 나중에 켜질 때 느닷없이 뽑히면 안 된다
        self.assertEqual(inbox.decide(self.req("a", 11), None, self.NOW), "stale")

    def test_no_request(self):
        self.assertEqual(inbox.decide(None, None, self.NOW), "skip")


class Fill(unittest.TestCase):
    def setUp(self):
        self.cells = inbox.spot_cells()
        self.out = os.path.join(tempfile.mkdtemp(), "out.xlsx")

    def sheet(self):
        wb = openpyxl.load_workbook(self.out)
        self.assertEqual(wb.sheetnames, [inbox.SHEET], "인쇄할 시트만 남긴다")
        return wb[inbox.SHEET]

    def test_spot_cells_cover_route_and_extras(self):
        self.assertEqual(len(self.cells), 196)
        self.assertEqual(self.cells[1], "N3")        # B5-1

    def test_plates_written_vacant_blank(self):
        n = inbox.fill(board({
            "1": {"plate": "1001", "status": "filled", "round": 1},
            "2": {"plate": None, "status": "vacant", "round": 1},
        }), self.out)
        ws = self.sheet()
        self.assertEqual(n, 1)
        self.assertEqual(ws[self.cells[1]].value, "1001")
        self.assertIsNone(ws[self.cells[2]].value, "공차는 종이에서 빈 칸")

    def test_round1_grey_only_when_round2_exists(self):
        inbox.fill(board({"1": {"plate": "1001", "status": "filled", "round": 1}}), self.out)
        font = self.sheet()[self.cells[1]].font
        self.assertNotEqual(font.color.rgb if font.color else None, GREY, "1회차뿐이면 흐리게 하지 않는다")

        inbox.fill(board({
            "1": {"plate": "1001", "status": "filled", "round": 1},
            "3": {"plate": "1503", "status": "filled", "round": 2},
        }), self.out)
        ws = self.sheet()
        self.assertEqual(ws[self.cells[1]].font.color.rgb, GREY)
        self.assertFalse(ws[self.cells[1]].font.b)
        self.assertTrue(ws[self.cells[3]].font.b)
        self.assertNotEqual(ws[self.cells[3]].font.color.rgb if ws[self.cells[3]].font.color else None, GREY)

    def test_layout_mismatch_refused(self):
        b = board({"1": {"plate": "1001", "status": "filled", "round": 1}})
        b["layout"] = inbox.current_layout() - 1
        with self.assertRaises(ValueError):
            inbox.fill(b, self.out)


class SecondRound(unittest.TestCase):
    """2026-12-09 2회차 가져오기가 '다시 세기' 뒤에 줄 서서 56초 걸렸다"""

    def setUp(self):
        self.saved = {n: getattr(inbox, n) for n in
                      ("wait_for_agent", "write_status", "순찰로그", "push_checklist", "_저장한때", "hand_to_agent")}
        self.waited, self.counted = [], []
        inbox.wait_for_agent = lambda i, log, secs=360: self.waited.append(i) or {"state": "done", "msg": "저장함"}
        inbox.write_status = lambda s: None
        inbox.순찰로그 = lambda *a, **k: None
        inbox.push_checklist = lambda req, log: self.counted.append(req["id"])
        inbox._저장한때 = [0.0]
        inbox.hand_to_agent = lambda req, log: None   # 진짜 Z: 에 시험 쪽지를 남기지 않는다

    def tearDown(self):
        for n, v in self.saved.items():
            setattr(inbox, n, v)

    def req(self, id_, what):
        return {"id": id_, "what": what, "date": "2026-12-08", "yard": "old", "저장": True}

    def test_pull_goes_before_check(self):
        got = inbox.급한것먼저([self.req("c", "check"), self.req("p", "pull"), self.req("x", "paper")])
        self.assertEqual([r["id"] for r in got], ["p", "x", "c"])

    def test_check_right_after_a_save_does_not_wait_again(self):
        inbox.handle(self.req("a", "check"), lambda m: None)
        inbox.handle(self.req("b", "check"), lambda m: None)
        inbox.세기끝날때까지()
        self.assertEqual(self.waited, ["a"])
        self.assertEqual(self.counted, ["a", "b"])

    def test_counting_does_not_hold_the_next_request(self):
        import threading
        gate = threading.Event()
        inbox.push_checklist = lambda req, log: gate.wait(5) and self.counted.append(req["id"])
        inbox.handle(self.req("a", "check"), lambda m: None)
        self.assertEqual(self.counted, [], "세기를 기다리지 않고 돌아온다")
        gate.set()
        inbox.세기끝날때까지()
        self.assertEqual(self.counted, ["a"])


class OnePush(unittest.TestCase):
    """2026-12-27 가져온 판과 결과를 따로 올려 GitHub 를 두 번 오갔다 — 가짜 저장소로 본다"""

    def test_pulled_and_status_land_in_one_commit(self):
        import subprocess
        d = tempfile.mkdtemp(prefix="inbox-")
        def g(*a, cwd=d):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd,
                                  capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()
        먼곳, 일터 = os.path.join(d, "먼곳.git"), os.path.join(d, "일터")
        g("init", "-q", "--bare", 먼곳)
        g("init", "-q", 일터)
        g("commit", "-q", "--allow-empty", "-m", "처음", cwd=일터)
        g("remote", "add", "origin", 먼곳, cwd=일터)
        g("push", "-q", "origin", "HEAD:refs/heads/inbox", cwd=일터)
        g("config", "user.name", "t", cwd=일터)
        g("config", "user.email", "t@t", cwd=일터)
        원래 = inbox.ROOT, inbox._받은때[0]
        inbox.ROOT = 일터
        try:
            inbox._함께["inbox/pulled.json"] = {"id": "p1", "entries": ["1001"]}
            inbox.write_status({"id": "p1", "state": "done", "msg": "1대 가져옴"})
            self.assertEqual(g("rev-list", "--count", "inbox", cwd=먼곳), "2")
            self.assertEqual(json.loads(g("show", "inbox:inbox/pulled.json", cwd=먼곳))["entries"], ["1001"])
            self.assertEqual(json.loads(g("show", "inbox:inbox/status.json", cwd=먼곳))["id"], "p1")
            inbox.write_status({"id": "p2", "state": "done", "msg": "다음"})      # 앞 판이 딸려 가지 않는다
            self.assertEqual(json.loads(g("show", "inbox:inbox/status.json", cwd=먼곳))["최근"][1]["id"], "p1")
            self.assertEqual(json.loads(g("show", "inbox:inbox/pulled.json", cwd=먼곳))["id"], "p1")
        finally:
            inbox.ROOT, inbox._받은때[0] = 원래


class A꺼짐알림(unittest.TestCase):
    """2026-12-31: 1회차를 넣은 뒤 A 가 꺼지면 2회차를 끝내기 전에 폰에 알린다"""
    def setUp(self):
        inbox._A지킴.update(보는중=True, 알렸나=False, 본때=0.0)
        self.글 = []

    def 보기(self, 때, 살아, 폴더=True):
        inbox.A지키기(self.글.append, log=lambda *_: None, 살아=살아, 폴더있나=폴더, 지금=때)

    def test_꺼지면_한번_켜지면_한번(self):
        for 때, 살아 in ((100, True), (140, False), (180, False), (220, False), (260, True), (300, True)):
            self.보기(때, 살아)
        self.assertEqual(self.글, [inbox.A꺼짐글, "A 컴퓨터가 다시 켜졌습니다"])

    def test_넣을것이_없으면_안본다(self):
        inbox._A지킴["보는중"] = False
        self.보기(100, False)
        self.assertEqual(self.글, [])

    def test_NAS가_안보이는것은_A탓이_아니다(self):
        self.보기(100, False, 폴더=False)
        self.assertEqual(self.글, [])

    def test_30초에_한번만_본다(self):
        self.보기(100, True); self.보기(110, False)
        self.assertEqual(self.글, [])


if __name__ == "__main__":
    unittest.main()
