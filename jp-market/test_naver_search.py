#!/usr/bin/env python3
"""naver_search()의 상품 링크(kr_url) 추출 단위 테스트.

네이버 모바일 쇼핑 카드에서 링크 앵커(href)는 카드 이미지보다 앞쪽에 있다.
그래서 뒤쪽만 훑던 예전 코드는 링크를 0건으로 놓쳤다 — 이 테스트가 그 경우를 잡는다.

실행: python3 -m unittest discover -s jp-market -p 'test_*.py' -v
"""

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import collect  # noqa: E402

# 네이버 모바일 쇼핑 결과와 같은 모양의 HTML 조각.
#  * 목록 전체를 감싼 <li class="wrap"> 안에 상품 카드 <li>가 들어 있다.
#  * 카드마다 링크 앵커(href) → 이미지(img, pstatic.net) → 상품명 → 가격 순서.
HTML = """<html><body>
<ul class="lst">
<li class="wrap"><ul>
<li class="item ad">
  <a href="https://ader.naver.com/v1/VY_DqSrYiN6NZJM6_Qqvx" class="link"></a>
  <div class="thumb"><img src="https://shopping-phinf.pstatic.net/ad/ad1.jpg" alt="[슈퍼적립/30매] 아누아 PDRN 캡슐 세럼 마스크 23ml 10매, 3개"></div>
  <strong>[슈퍼적립/30매] 아누아 PDRN 캡슐 세럼 마스크 23ml 10매, 3개</strong>
  <span class="num_price">43,900</span><span class="unit_price">원</span>
</li>
<li class="item">
  <a href="https://cr3.shopping.naver.com/v2/bridge/searchGate?nv_mid=54770355235&amp;cat_id=50000463&amp;frm=MOSCPRO" class="link"></a>
  <div class="thumb"><img src="https://shopping-phinf.pstatic.net/main_5477035/54770355235.jpg" alt="아누아 피디알엔 히알루론산 캡슐 100 세럼 마스크 수분 10매, 3개"></div>
  <strong>아누아 피디알엔 히알루론산 캡슐 100 세럼 마스크 수분 10매, 3개</strong>
  <span class="num_price">46,900</span><span class="unit_price">원</span>
  <span class="num_price">48,000</span><span class="unit_price">원</span>
</li>
<li class="item">
  <a href="https://smartstore.naver.com/anua/products/1234567?NaPm=ct%3Dabc&amp;utm_source=naver" class="link"></a>
  <div class="thumb"><img src="https://shopping-phinf.pstatic.net/main_1234/1234567.jpg" alt="아누아 복숭아 나이아신아마이드 세럼 마스크 25g 10매"></div>
  <strong>아누아 복숭아 나이아신아마이드 세럼 마스크 25g 10매</strong>
  <span class="num_price">15,900</span><span class="unit_price">원</span>
</li>
</ul></li>
</ul>
</body></html>
"""


class FakeResp:
    status_code = 200

    def __init__(self, text):
        self.text = text


class NaverSearchLinkTest(unittest.TestCase):
    def setUp(self):
        self._orig_get = collect.http_get
        collect.http_get = lambda *a, **k: FakeResp(HTML)  # 네이버 응답 대신 고정 HTML

    def tearDown(self):
        collect.http_get = self._orig_get

    def _by_name(self, pairs):
        return {p["name"]: p for p in pairs}

    def test_links_before_image_are_extracted(self):
        """href가 img보다 앞에 있는 카드에서도 링크가 나온다(예전 버그)."""
        pairs = collect.naver_search("아누아 마스크")
        got = self._by_name(pairs)

        card = got["아누아 피디알엔 히알루론산 캡슐 100 세럼 마스크 수분 10매, 3개"]
        self.assertEqual(card["price"], 46900)
        self.assertEqual(card["url"], "https://search.shopping.naver.com/catalog/54770355235")

    def test_direct_store_link_kept_and_entities_decoded(self):
        """판매처 링크는 그대로 쓰고 &amp; 같은 HTML 엔티티는 풀어서 남긴다."""
        pairs = collect.naver_search("아누아 마스크")
        got = self._by_name(pairs)

        card = got["아누아 복숭아 나이아신아마이드 세럼 마스크 25g 10매"]
        self.assertEqual(card["price"], 15900)
        self.assertEqual(
            card["url"],
            "https://smartstore.naver.com/anua/products/1234567?NaPm=ct%3Dabc&utm_source=naver")
        self.assertNotIn("&amp;", card["url"])

    def test_ad_card_gets_no_link(self):
        """광고 리다이렉트(ader.naver.com)만 있는 카드는 엉뚱한 링크를 넣지 않는다."""
        pairs = collect.naver_search("아누아 마스크")
        got = self._by_name(pairs)

        card = got["[슈퍼적립/30매] 아누아 PDRN 캡슐 세럼 마스크 23ml 10매, 3개"]
        self.assertEqual(card["url"], "")

    def test_each_card_keeps_its_own_link(self):
        """카드 경계를 넘어 다른 상품의 링크를 물어오지 않는다."""
        pairs = collect.naver_search("아누아 마스크")
        urls = {p["name"]: p["url"] for p in pairs}
        self.assertEqual(len(urls), 3)
        self.assertEqual(urls["아누아 피디알엔 히알루론산 캡슐 100 세럼 마스크 수분 10매, 3개"],
                         "https://search.shopping.naver.com/catalog/54770355235")
        self.assertIn("smartstore.naver.com/anua/products/1234567",
                      urls["아누아 복숭아 나이아신아마이드 세럼 마스크 25g 10매"])


class CardBoundsTest(unittest.TestCase):
    def test_wrapper_list_is_not_a_card(self):
        """목록을 감싼 <li>는 카드 경계로 쓰지 않는다(다른 카드와 섞이지 않게)."""
        text = '<li class="wrap"><ul><li class="a"><img src="x.jpg"></li></ul></li>'
        pos = text.index("x.jpg")
        start, end = collect._kr_card_bounds(text, pos)
        self.assertEqual(text[start:end], '<li class="a"><img src="x.jpg">')

    def test_card_url_prefers_store_link_then_catalog(self):
        self.assertEqual(collect._kr_card_url('<a href="https://ader.naver.com/v1/x"></a>'), "")
        self.assertEqual(
            collect._kr_card_url('<a href="https://brand.naver.com/anua/products/1"></a>'),
            "https://brand.naver.com/anua/products/1")
        self.assertEqual(
            collect._kr_card_url('href="https://cr3.shopping.naver.com/v2/bridge/searchGate?nv_mid=999&amp;cat_id=1"'),
            "https://search.shopping.naver.com/catalog/999")

    def test_card_ship_free_and_paid(self):
        """카드에서 국내 배송비를 읽는다 — 무료배송은 0, 유료는 금액, 모르면 None."""
        # 네이버는 '배송비'와 금액을 서로 다른 태그에 나눠 둔다(태그를 걷어낸 글자에서 찾는다).
        free = '<li><span>9,900</span><span class="a">원</span><span>배송비</span><span>무료</span></li>'
        paid = '<li><span>12,000</span><span class="a">원</span><span>배송비</span><span>2,500원</span></li>'
        unknown = '<li><span>12,000</span><span class="a">원</span><span>판매자배송</span></li>'
        cond = '<li><span>12,000</span><span class="a">원</span>20,000원 이상 무료배송</li>'
        self.assertEqual(collect._kr_ship(free), 0)
        self.assertEqual(collect._kr_ship(paid), 2500)
        self.assertIsNone(collect._kr_ship(unknown))
        self.assertIsNone(collect._kr_ship(cond))


    def test_name_split_by_mark_is_found(self):
        """검색어와 겹치는 글자가 <mark>로 갈라져 있어도 그 상품 카드의 가격을 읽는다."""
        page = """<html><body><ul>
<li class="item"><a href="https://smartstore.naver.com/romand/products/77"></a>
<img src="https://shopping-phinf.pstatic.net/main_7/a.jpg" alt="<mark>롬앤</mark> 더 <mark>쥬시 래스팅 틴트</mark> 3.5g">
<span>13,000</span><span class="KKzQovhJ">원</span><span>9,900</span><span class="KKzQovhJ">원</span>
<span>배송비</span><span>2,500원</span></li></ul></body></html>"""
        class Resp:
            status_code = 200
            text = page
        orig = collect.http_get
        collect.http_get = lambda *a, **k: Resp()
        try:
            pairs = collect.naver_search("롬앤 쥬시 래스팅 틴트")
        finally:
            collect.http_get = orig
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["price"], 9900)
        self.assertEqual(pairs[0]["ship"], 2500)
        self.assertTrue(pairs[0]["url"].startswith("https://smartstore.naver.com/"))

    def test_single_sheet_price_is_not_taken_as_lowest(self):
        """마스크 1매처럼 낱개로 팔리는 싼 값이 최저가로 잡히지 않는다."""
        item = {"brand_kr": "아누아", "name": "PDRNヒアルロン酸 カプセル100セラムマスクパック",
                "cat": "세럼·앰플", "type_kr": ""}
        cands = [{"name": "아누아 PDRN 히알루론산 캡슐 100 세럼 마스크 23ml 1매, 1개", "price": 2000, "url": "a", "ship": 3000},
                 {"name": "아누아 PDRN 히알루론산 캡슐 100 세럼 마스크 10매", "price": 16900, "url": "b", "ship": 0},
                 {"name": "아누아 피디알엔 히알루론산 캡슐 100 세럼 마스크 10매", "price": 17500, "url": "d", "ship": 2500}]
        got = collect.pick_kr(item, cands)
        self.assertEqual(got[1], 16900)

class KoPhraseTest(unittest.TestCase):
    def test_lips_product_name_is_translated(self):
        """카타카나 상품명을 한국 판매명으로 옮겨 검색어를 만든다(브랜드+타입만으로는 다른 상품이 잡힌다)."""
        item = {"brand_kr": "롬앤", "name": "ハンオールブロウカラ", "cat": "기타", "type_kr": ""}
        self.assertEqual(collect.kr_queries(item)[0], "롬앤 한올 브로우 카라")
        item2 = {"brand_kr": "데이지크", "name": "ブレンディングムードチーク", "cat": "치크", "type_kr": ""}
        self.assertEqual(collect.kr_queries(item2)[0], "데이지크 블렌딩 무드 치크")

    def test_pick_skips_cheaper_other_product(self):
        """이름 낱말이 안 맞는 싼 상품을 고르지 않는다."""
        item = {"brand_kr": "롬앤", "name": "ハンオールブロウカラ", "cat": "기타", "type_kr": ""}
        cands = [{"name": "롬앤 쥬시 래스팅 틴트 10호", "price": 8900, "url": "b", "ship": 3000},
                 {"name": "롬앤 한올 브로우 카라 01", "price": 12000, "url": "a", "ship": 0}]
        got = collect.pick_kr(item, cands)
        self.assertEqual(got[0], "롬앤 한올 브로우 카라 01")
        self.assertEqual(got[1], 12000)
        self.assertEqual(got[4], 0)


if __name__ == "__main__":
    unittest.main()
