#!/usr/bin/env python3
"""일본 현지 버즈(Yahoo! JAPAN 실시간 검색 · Google Japan) 계산부 단위 테스트.

네트워크 없이 계산만 검사한다:
  * 상품 → 일본어 검색어 만들기(브랜드 표기·유형어)
  * Google 자동완성 안에서의 순위 점수
  * 버즈 점수 구성(0~100)
  * item_buzz() 가 남기는 근거 필드(bz·bx·bl·bi·bg·bq)

실행: python3 -m unittest discover -s jp-market -p 'test_*.py' -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import collect  # noqa: E402


class BrandTypeTest(unittest.TestCase):
    def test_latin_brand_maps_to_katakana(self):
        """LIPS·Qoo10이 영문으로 준 브랜드명도 실시간 검색에 쓰이는 가타카나로 옮긴다."""
        it = {"brand_kr": "롬앤", "brand_jp": "rom&nd", "name": "ハンオールブロウカラ"}
        self.assertEqual(collect.jp_brand_of(it), "ロムアンド")

    def test_brand_with_parenthetical_is_cleaned(self):
        """대응표에 없는 브랜드는 괄호를 떼고 쓴다."""
        it = {"brand_kr": "무명브랜드", "brand_jp": "TIRTIR(ティルティル)"}
        self.assertEqual(collect.jp_brand_of(it), "TIRTIR")

    def test_known_brand_wins_over_parenthetical(self):
        it = {"brand_kr": "티르티르", "brand_jp": "TIRTIR(ティルティル)"}
        self.assertEqual(collect.jp_brand_of(it), "ティルティル")

    def test_type_word_from_name(self):
        """이름에 들어 있는 일본어 유형어를 쓴다(없으면 카테고리 대표어)."""
        self.assertEqual(collect.jp_type_of({"name": "PDRN100ヒアルロン酸セラムマスク", "cat": "마스크팩"}),
                         "セラム")
        self.assertEqual(collect.jp_type_of({"name": "ノーセバム ミネラルパウダー", "cat": "기타"}), "パウダー")
        self.assertEqual(collect.jp_type_of({"name": "○○ 1+1 기획", "cat": "립"}), "リップ")

    def test_buzz_query_pairs_brand_and_type(self):
        it = {"brand_kr": "아누아", "brand_jp": "Anua", "name": "ヒアルロン酸セラム", "cat": "세럼·앰플"}
        self.assertEqual(collect.buzz_query(it), ("アヌア セラム", "アヌア"))

    def test_no_brand_no_query(self):
        self.assertEqual(collect.buzz_query({"name": "セラム", "cat": "세럼·앰플"}), ("", ""))


class SuggestStrengthTest(unittest.TestCase):
    def test_earlier_suggestion_scores_higher(self):
        sug = ["アヌア", "アヌア 美容液", "アヌア パック", "アヌア 化粧水"]
        self.assertGreater(collect.suggest_strength(sug, "美容液"),
                           collect.suggest_strength(sug, "化粧水"))

    def test_missing_type_is_zero(self):
        self.assertEqual(collect.suggest_strength(["アヌア", "アヌア パック"], "リップ"), 0.0)
        self.assertEqual(collect.suggest_strength([], "リップ"), 0.0)


class BuzzScoreTest(unittest.TestCase):
    def test_more_posts_score_higher(self):
        self.assertGreater(collect.buzz_score(x=300), collect.buzz_score(x=30))
        self.assertGreater(collect.buzz_score(x=30), collect.buzz_score(x=0))

    def test_signals_add_up_and_cap_at_100(self):
        base = collect.buzz_score(x=100)
        self.assertGreater(collect.buzz_score(x=100, likes=500), base)
        self.assertGreater(collect.buzz_score(x=100, sug=1.0), base)
        self.assertGreater(collect.buzz_score(x=100, insta=1.0), base)
        self.assertLessEqual(collect.buzz_score(x=99999, likes=99999, sug=1.0,
                                                insta=1.0, trend=1, web=9), 100)

    def test_zero_everything_is_zero(self):
        self.assertEqual(collect.buzz_score(), 0)


class ItemBuzzTest(unittest.TestCase):
    ITEM = {"brand_kr": "아누아", "brand_jp": "Anua", "name": "ヒアルロン酸セラム", "cat": "세럼·앰플"}

    def test_fields_carry_the_evidence(self):
        rec = {"n": 120, "e": [{"likesCount": 40}, {"likesCount": 2}, {"likesCount": None}]}
        got = collect.item_buzz(self.ITEM, rec, "アヌア セラム",
                                sug={"アヌア": ["アヌア", "アヌア セラム"]},
                                insta={"アヌア": (24900, 1.0)})
        self.assertGreater(got["bz"], 0)
        self.assertEqual(got["bx"], 120)
        self.assertEqual(got["bl"], 42)
        self.assertEqual(got["bi"], 24900)
        self.assertEqual(got["bq"], "アヌア セラム")
        self.assertGreater(got["bg"], 0)

    def test_no_record_no_fields(self):
        self.assertEqual(collect.item_buzz(self.ITEM, None, ""), {})

    def test_brand_level_fallback_query_is_kept(self):
        """유형 검색어가 상한에 잘려 브랜드 값으로 대신했을 때도 그 사실이 bq 에 남는다."""
        got = collect.item_buzz(self.ITEM, {"n": 3, "e": []}, "アヌア")
        self.assertEqual(got["bq"], "アヌア")
        self.assertEqual(got["bx"], 3)

    def test_zero_posts_still_scores_on_google(self):
        got = collect.item_buzz(self.ITEM, {"n": 0, "e": []}, "アヌア セラム",
                                sug={"アヌア": ["アヌア", "アヌア セラム"]})
        self.assertEqual(got.get("bx"), None)
        self.assertGreater(got["bz"], 0)


if __name__ == "__main__":
    unittest.main()
