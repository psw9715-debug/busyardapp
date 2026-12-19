# -*- coding: utf-8 -*-
"""A 받아쓰기가 '열려 있는 그 엑셀' 을 알아보는가. 배포 전에 반드시 돌린다.

12-14~12-19 에 엑셀이 같은 파일을 부르는 모양이 달라져 네 번 막혔다. 그때 본 모양을 모두 적어 둔다.
    python tools/test_agent_path.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "agent"))
import agent

폴더 = r"\교통사업처_버스운영센터\상황실\08 2026\00 202612\1220(일)"
이름 = r"\1220 [임시]입출차 운영관리 (일휴일) v.261101(부강X).xlsx"
찾는것 = r"\\192.168.35.22\sctc17" + 폴더 + 이름


class SameFile(unittest.TestCase):
    def test_same(self):
        for 머리 in ("Y:", "Z:", r"\\192.168.35.22\sctc17", r"\\NAS\sctc17"):
            for n in (이름, 이름.replace("[임시]", "(임시)"), 이름.replace("XLSX", "xlsx").upper()):
                self.assertTrue(agent.같은자리(머리 + 폴더 + n, 찾는것), 머리 + n)

    def test_other(self):
        for p in (r"C:\Users\user\Desktop" + 이름,                       # 바탕화면 복사본
                  "Y:" + 폴더.replace("1220(일)", "1219(토)") + 이름,    # 다른 날
                  "Y:" + 폴더 + 이름.replace("1220", "1219"),
                  "1220.xlsx", ""):
            self.assertFalse(agent.같은자리(p, 찾는것), p)


if __name__ == "__main__":
    unittest.main()
