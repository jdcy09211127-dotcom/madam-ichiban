#!/usr/bin/env python3
"""새 수집 조건(① 올리브영 Japan · ② 롯데/신라 면세점 Japan) 파싱 단위 테스트.

네트워크 없이 작은 HTML 조각으로 파싱·분류·검색어 만들기만 검사한다.

실행: python3 -m unittest discover -s jp-market -p 'test_*.py' -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import collect  # noqa: E402


LOTTE_CARD = """
<li>
  <input type="hidden" class="prdNoHidden" value="20000939709" />
  <a href="javascript:ga_adltCheckPrdDtlMove(20000939709,&#39;&#39;,&#39;RK101&#39;,&#39;N&#39;);" class="unit_link">
    <span class="unit_no">2</span>
    <div class="unit_img"><img class="Layzimg" src="https://static.lottedfs.com/prod/1.jpg" alt=""></div>
    <div class="unit_info">
      <span class="brand"><i class="kor">ヘラ</i></span>
      <span class="name">ブラック クッション ファンデーション デラックスエディション 本品1+リフィル2</span>
    </div>
    <div class="unit_price">
      <strong class="price02">&#x0024;62</strong>
      <span class="price03">&#x7D04;&#x00A5;10,041</span>
      <div class="unit_review"><span class="total">(14)</span></div>
    </div>
  </a>
</li>
"""

LOTTE_FOREIGN = """
<li>
  <input type="hidden" class="prdNoHidden" value="20000895562" />
  <span class="unit_no">1</span>
  <span class="brand"><i class="kor">コスメデコルテ</i></span>
  <span class="name">リポソーム アドバンスト リペアセラム 100ML デュオ</span>
  <strong class="price02">$294</strong>
  <span class="price03">約¥47,616</span>
</li>
"""

SHILLA_CARD = """
<li>
  <a href="/estore/kr/ja/p/5472751" target="_blank">
    <div class="product_off">
      <span class="number ">03</span>
      <p class="img"><img class="lazy" data-original="https://image2.shilladfs.com/files/1.JPG" src=""></p>
      <ul class="price">
        <li class="tit">メディヒール/MEDIHEAL</li>
        <li>マデカソサイド スポット リペア マスク 10枚*3_30枚</li>
        <li class="mar"><em class="sale">$26</em></li>
        <li class="won">(約 ¥4,211)</li>
      </ul>
    </div>
  </a>
</li>
"""


class NewSourcesParseTest(unittest.TestCase):
    def test_oy_cat_brush_not_foundation(self):
        """ファンデーションブラシ는 파운데이션이 아니라 메이크업 소품."""
        self.assertEqual(collect.oy_jp_cat("PICCASSO FB20 ファンデーションブラシ"), "메이크업 소품")

    def test_oy_cat_non_cosmetics_is_other(self):
        self.assertEqual(collect.oy_jp_cat("Isaac Toast ソース 260g"), "기타")
        self.assertEqual(collect.oy_jp_cat("★2026 アワード★ DELIGHT PROJECT ベーグルチップ"), "기타")

    def test_oy_cat_beauty_extra(self):
        self.assertEqual(collect.oy_jp_cat("★2026 アワード★MEDIHEAL エッセンシャルマスク10枚"), "마스크팩")
        self.assertEqual(collect.oy_jp_cat("OHIR カメリアコアフォームクレンザー 200ml"), "클렌저")
        self.assertEqual(collect.oy_jp_cat("so natural オールデイタイトメイクセッティングフィクサー 120ml"), "픽서·미스트")

    def test_df_size_match(self):
        self.assertTrue(collect._df_size_ok("クリーム 50ml", "クリーム 50mL 2個"))
        self.assertFalse(collect._df_size_ok("セラム 90ML", "セラム 50ml"))
        self.assertTrue(collect._df_size_ok("ブラック クッション", "ブラック クッション 15g"))

    def test_parse_lotte_korean_brand(self):
        got = collect._parse_lotte_bestseller(LOTTE_CARD)
        self.assertEqual(len(got), 1)
        it = got[0]
        self.assertEqual(it["id"], "lotte-20000939709")
        self.assertEqual(it["src"], "dutyfree")
        self.assertEqual(it["brand_kr"], "헤라")
        self.assertEqual(it["cat"], "쿠션")
        self.assertEqual(it["reviews"], 14)
        self.assertIn("prdNo=20000939709", it["url"])

    def test_parse_lotte_skips_foreign_brand(self):
        self.assertEqual(collect._parse_lotte_bestseller(LOTTE_FOREIGN), [])

    def test_parse_shilla_korean_brand(self):
        got = collect._parse_shilla_bestseller(SHILLA_CARD, "찜베스트")
        self.assertEqual(len(got), 1)
        it = got[0]
        self.assertEqual(it["id"], "shilla-5472751")
        self.assertEqual(it["brand_kr"], "메디힐")
        self.assertEqual(it["brand_jp"], "メディヒール")
        self.assertEqual(it["cat"], "마스크팩")
        self.assertIn("/estore/kr/ja/p/5472751", it["url"])

    def test_kr_queries_starts_with_korean_hint(self):
        it = {
            "brand_kr": "메디힐", "type_kr": "마스크팩",
            "name": "★2026 アワード★MEDIHEAL エッセンシャルマスク10枚 企画 (+1枚)",
            "kr_hint": "메디힐 마데카소사이드 에센셜 마스크 10매 (+1매 증정기획) (OY단독)",
        }
        qs = collect.kr_queries(it)
        self.assertEqual(qs[0], "메디힐 마데카소사이드 에센셜 마스크 10매")
        self.assertEqual(qs[1], "메디힐 마데카소사이드 에센셜")


if __name__ == "__main__":
    unittest.main()
