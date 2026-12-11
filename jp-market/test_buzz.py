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

    def test_buzz_query_uses_product_line(self):
        """같은 브랜드라도 제품 고유어가 다르면 검색어가 갈린다(검색 수요를 상품 단위로)."""
        it = {"brand_kr": "아누아", "brand_jp": "Anua", "name": "ヒアルロン酸セラム", "cat": "세럼·앰플"}
        self.assertEqual(collect.buzz_query(it), ("アヌア ヒアルロン酸", "アヌア"))
        other = {"brand_kr": "아누아", "brand_jp": "Anua", "name": "ピーチセラム", "cat": "세럼·앰플"}
        self.assertNotEqual(collect.buzz_query(it)[0], collect.buzz_query(other)[0])

    def test_buzz_query_falls_back_to_type(self):
        it = {"brand_kr": "롬앤", "brand_jp": "rom&nd", "name": "リップ", "cat": "립"}
        self.assertEqual(collect.buzz_query(it), ("ロムアンド リップ", "ロムアンド"))

    def test_line_skips_brand_and_generic_words(self):
        it = {"brand_kr": "롬앤", "brand_jp": "rom&nd", "name": "ロムアンド セット 限定 デューイ", "cat": "립"}
        self.assertEqual(collect.jp_line_of(it), "デューイ")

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


class SuggestDemandTest(unittest.TestCase):
    ITEM = {"brand_kr": "아누아", "brand_jp": "Anua", "name": "ヒアルロン酸セラム", "cat": "세럼·앰플"}

    def test_exact_query_is_strongest(self):
        self.assertEqual(collect.suggest_demand(["ペリペラ チーク", "ペリペラ チーク 色"],
                                                "ペリペラ チーク"), 1.0)

    def test_extension_still_counts(self):
        self.assertGreater(collect.suggest_demand(["ペリペラ チーク 色"], "ペリペラ チーク"), 0.5)

    def test_no_answer_is_zero(self):
        self.assertEqual(collect.suggest_demand([], "ペリペラ チーク"), 0.0)

    def test_product_query_demand_lifts_the_score(self):
        it = dict(self.ITEM)
        base = collect.item_buzz(it, {"n": 2, "e": []}, "アヌア セラム")
        lifted = collect.item_buzz(it, {"n": 0, "e": []}, "アヌア セラム",
                                   sug={"アヌア セラム": ["アヌア セラム"]})
        self.assertGreater(lifted["bz"], base["bz"])


class CollectBuzzRotationTest(unittest.TestCase):
    """실행당 상한이 있어도 아직 점수 없는 상품 → 오래된 상품 순으로 돌고, 못 본 상품은 직전 점수를 잃지 않는다."""

    def _run(self, items, prev_items, max_queries=6):
        seen = {}

        def fake_rt(queries, gap=0, verbose=False):
            seen["queries"] = list(queries)
            return {q: {"n": 5, "e": []} for q in queries}, ""

        orig = (collect.collect_yahoo_realtime, collect.collect_google_suggest,
                collect.collect_google_trends, collect.collect_yahoo_web,
                collect.collect_insta_counts)
        collect.collect_yahoo_realtime = fake_rt
        collect.collect_google_suggest = lambda q, gap=0, verbose=False: ({}, "")
        collect.collect_google_trends = lambda timeout=20: ([], "")
        collect.collect_yahoo_web = lambda q, gap=0, verbose=False: ([], "")
        collect.collect_insta_counts = lambda b, gap=0, verbose=False: ({}, "")
        try:
            collect.collect_buzz(items, [], max_queries=max_queries,
                                 prev_items=prev_items, started="2026-12-11T14:00:00+09:00")
        finally:
            (collect.collect_yahoo_realtime, collect.collect_google_suggest,
             collect.collect_google_trends, collect.collect_yahoo_web,
             collect.collect_insta_counts) = orig
        return seen

    def _item(self, i, brand, typ, cat):
        return {"id": f"lips-{i}", "src": "lips", "rank": i + 1, "brand_kr": brand,
                "brand_jp": brand, "name": typ, "cat": cat}

    def test_unscored_items_are_queried_first(self):
        items = [self._item(0, "롬앤", "ハンオール", "아이섀도"),
                 self._item(1, "아누아", "セラム", "세럼·앰플")]
        prev = {"lips-0": {"bz": 70, "buzz_at": "2026-12-11T13:00:00+09:00"},
                "lips-1": {"bz": 50, "buzz_at": "2026-12-08T13:00:00+09:00"}}
        seen = self._run(items, prev, max_queries=4)
        self.assertIn("アヌア セラム", seen["queries"])
        self.assertNotIn("ロムアンド ハンオール", seen["queries"])

    def test_previous_score_survives_when_not_queried(self):
        items = [self._item(0, "롬앤", "ハンオール", "아이섀도"),
                 self._item(1, "아누아", "セラム", "세럼·앰플")]
        prev = {"lips-0": {"bz": 70, "bx": 12, "bq": "ロムアンド",
                           "buzz_at": "2026-12-11T13:00:00+09:00"}}
        self._run(items, prev, max_queries=4)
        self.assertEqual(items[0].get("bz"), 70)
        self.assertEqual(items[0].get("bx"), 12)

    def test_fresh_score_gets_a_timestamp(self):
        items = [self._item(0, "아누아", "セラム", "세럼·앰플")]
        self._run(items, {}, max_queries=4)
        self.assertTrue(items[0].get("bz"))
        self.assertEqual(items[0].get("buzz_at"), "2026-12-11T14:00:00+09:00")



if __name__ == "__main__":
    unittest.main()
