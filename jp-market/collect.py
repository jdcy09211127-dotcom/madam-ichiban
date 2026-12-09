#!/usr/bin/env python3
"""일본 역직구 시장조사 — 3시간마다 일본 인기 상품·일본가·한국 최저가·엔화 환율을 모아
jp-market/data/latest.json 을 갱신한다. 피클 티켓을 쓰지 않고 GitHub Actions에서 돈다.

수집원
  1) @cosme (www.cosme.net) 카테고리 랭킹 — 일본 20~30대 여성 뷰티 랭킹.
     브랜드·상품명·일본 판매가(엔, 세금 포함)·리뷰 수·평점·이미지·상품 URL.
  2) Amazon.co.jp 브랜드 검색 — 한국 브랜드명으로 검색해 실제 판매 중인 상품과 일본 판매가(엔)·
     이미지·리뷰 수를 읽는다. @cosme가 막혔을 때(또는 랭킹에 없는 상품)를 채우는 두 번째 소스.
  3) 네이버 모바일 쇼핑 검색 — 같은 상품의 한국 최저가(원).
  4) open.er-api.com — 엔화→원 환율(무료, 키 없음).

지켜야 할 규칙
  * 일본 목록에는 **한국 브랜드 상품만** 담는다(역직구 대상).
  * 사이트가 막히거나(403/429/WAF 안내 페이지/타임아웃) 해석에 실패한 소스는 ok=false 로 남기고
    이전 파일의 값을 그대로 둔다. 요청 간격을 넉넉히 둬 차단을 피한다.
  * 이전 파일에 있던 상품은 first_seen 을 유지하고 30일 넘게 안 보이면 뺀다.

사용
  python3 jp-market/collect.py                       # jp-market/data/latest.json 갱신
  python3 jp-market/collect.py --dry-run --verbose
  python3 jp-market/collect.py --out /tmp/x.json --no-amazon
종료 코드: 0 정상, 2 치명적 실패(수집원 전부 실패).
"""

from __future__ import annotations

import argparse
import bisect
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
JP_H = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja-JP,ja;q=0.9,en;q=0.8",
}
KR_H = {"User-Agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                       "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
                       "Mobile/15E148 Safari/604.1"),
        "Accept-Language": "ko-KR,ko;q=0.9"}

# @cosme 카테고리 랭킹 (id, 일본어명, 한국어명)
CATEGORIES = [
    ("1003", "化粧水", "토너·스킨"),
    ("1006", "美容液", "세럼·앰플"),
    ("1005", "フェイスクリーム", "크림"),
    ("1004", "乳液", "로션·에멀전"),
    ("1007", "シートマスク・パック", "마스크팩"),
    ("1037", "日焼け止め・UVケア(顔用)", "선케어"),
    ("900", "洗顔料", "클렌저"),
    ("901", "クレンジング", "클렌징"),
    ("1008", "化粧下地", "메이크업베이스"),
    ("1030", "アイケア・アイクリーム", "아이크림"),
    ("1015", "口紅", "립"),
    ("913", "口紅・グロス・リップライナー", "립·글로스"),
    ("914", "チーク", "치크"),
    ("912", "アイシャドウ", "아이섀도"),
    ("911", "マスカラ", "마스카라"),
    ("910", "アイライナー", "아이라이너"),
    ("916", "ファンデーション", "파운데이션"),
    ("964", "フィックスミスト", "픽서·미스트"),
    ("920", "シャンプー・コンディショナー", "헤어"),
    ("921", "スペシャルヘアケア", "헤어 트리트먼트"),
    ("924", "デイリーボディケア", "바디케어"),
    ("934", "サプリメント", "이너뷰티"),
    ("930", "メイクアップグッズ", "메이크업 소품"),
]

# 한국 브랜드: (Amazon/@cosme 검색어, 한국어 표기, 상품 유형 힌트)
BRANDS = [
    ("アヌア", "아누아"), ("ティルティル", "티르티르"), ("ロムアンド", "롬앤"),
    ("ヌンバジン", "넘버즈인"), ("トリデン", "토리든"), ("コスアールエックス", "코스알엑스"),
    ("ビューティーオブジョソン", "조선미녀"), ("スキン1004", "스킨1004"), ("クリオ", "클리오"),
    ("ペリペラ", "페리페라"), ("エチュード", "에뛰드"), ("イニスフリー", "이니스프리"),
    ("ラネージュ", "라네즈"), ("メディキューブ", "메디큐브"), ("3CE", "3CE"),
    ("デイジーク", "데이지크"), ("ヒンス", "힌스"), ("アビブ", "아비브"),
    ("ラウンドラボ", "라운드랩"), ("マニョ", "마녀공장"), ("チョンセンムル", "정샘물"),
    ("ミシャ", "미샤"), ("ザセム", "더샘"), ("エスプリーク", "에스쁘아"),
    ("ツボボ", "토코보"), ("バイオダンス", "바이오던스"), ("ウェイクメイク", "웨이크메이크"),
]

# 상품명의 브랜드 표기 → 한국 브랜드명
BRAND_KEYS = {
    "アヌア": "아누아", "anua": "아누아",
    "ティルティル": "티르티르", "tirtir": "티르티르",
    "ロムアンド": "롬앤", "rom&nd": "롬앤", "rom＆nd": "롬앤",
    "ヌンバジン": "넘버즈인", "numbuzin": "넘버즈인", "ナンバーズイン": "넘버즈인",
    "トリデン": "토리든", "torriden": "토리든",
    "コスアールエックス": "코스알엑스", "cosrx": "코스알엑스",
    "ビューティーオブジョソン": "조선미녀", "beauty of joseon": "조선미녀",
    "スキン1004": "스킨1004", "skin1004": "스킨1004",
    "クリオ": "클리오", "clio": "클리오",
    "ペリペラ": "페리페라", "peripera": "페리페라",
    "エチュード": "에뛰드", "etude": "에뛰드",
    "イニスフリー": "이니스프리", "innisfree": "이니스프리",
    "ラネージュ": "라네즈", "laneige": "라네즈",
    "メディキューブ": "메디큐브", "medicube": "메디큐브",
    "3ce": "3CE", "スリーシーイー": "3CE",
    "デイジーク": "데이지크", "dasique": "데이지크",
    "ヒンス": "힌스", "hince": "힌스",
    "アビブ": "아비브", "abib": "아비브",
    "ラウンドラボ": "라운드랩", "round lab": "라운드랩",
    "マニョ": "마녀공장", "manyo": "마녀공장",
    "チョンセンムル": "정샘물", "jungsaemmool": "정샘물",
    "ミシャ": "미샤", "missha": "미샤",
    "ザセム": "더샘", "the saem": "더샘",
    "エスプリーク": "에스쁘아", "espoir": "에스쁘아",
    "トコボ": "토코보", "tocobo": "토코보",
    "バイオダンス": "바이오던스", "biodance": "바이오던스",
    "ウェイクメイク": "웨이크메이크", "wakemake": "웨이크메이크",
    "ソルファス": "설화수", "sulwhasoo": "설화수",
}

TYPE_KR = [
    ("セラム", "세럼"), ("美容液", "세럼"), ("アンプル", "앰플"),
    ("化粧水", "토너"), ("トナー", "토너"), ("ローション", "로션"),
    ("クリーム", "크림"), ("乳液", "에멀전"),
    ("マスク", "마스크팩"), ("パック", "마스크팩"),
    ("クッション", "쿠션"), ("ファンデ", "파운데이션"),
    ("リップ", "립"), ("ティント", "틴트"), ("グロス", "글로스"),
    ("シャドウ", "아이섀도"), ("チーク", "치크"), ("ハイライト", "하이라이터"),
    ("マスカラ", "마스카라"), ("ライナー", "아이라이너"), ("アイブロウ", "アイブロウ"),
    ("洗顔", "클렌저"), ("クレンジング", "클렌징"),
    ("日焼け止め", "선크림"), ("uv", "선크림"), ("サンクリーム", "선크림"),
    ("シャンプー", "샴푸"), ("トリートメント", "트리트먼트"), ("ヘア", "헤어"),
    ("ボディ", "바디"), ("ミスト", "미스트"), ("サプリ", "영양제"),
    ("パウダー", "파우더"), ("下地", "메이크업베이스"), ("ネイル", "네일"),
    ("パレット", "팔레트"), ("コンシーラー", "컨실러"), ("ハイライター", "하이라이터"),
    ("リキッド", "리퀴드"), ("ジェル", "젤"), ("オイル", "오일"),
]

DEFAULT_WEIGHT = {
    "토너·스킨": 200, "세럼·앰플": 100, "크림": 100, "로션·에멀전": 150,
    "마스크팩": 30, "선케어": 80, "클렌저": 150, "클렌징": 200,
    "메이크업베이스": 60, "아이크림": 40, "립": 25, "립·글로스": 25,
    "치크": 40, "아이섀도": 30, "마스카라": 30, "아이라이너": 15,
    "파운데이션": 80, "픽서·미스트": 120, "헤어": 400,
    "헤어 트리트먼트": 250, "바디케어": 300, "이너뷰티": 60, "메이크업 소품": 40,
    "기타": 100,
}

BUNDLE_RE = re.compile(r"(1\s*\+\s*1|[2-9]\s*個|[2-9]\s*개|기획|세트|증정|더블|대용량)")
COSME_BLOCK_MARKERS = ("アクセス制限", "Access Denied", "noindex,follow")


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00")


def http_get(url, headers, params=None, tries=2, timeout=25, session=None):
    last = None
    getter = session.get if session else requests.get
    for attempt in range(tries):
        try:
            r = getter(url, headers=headers, params=params, timeout=timeout)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            last = type(exc).__name__
        time.sleep(2.0 + attempt * 3)
    print(f"  ! {url} 실패 ({last})", file=sys.stderr)
    return None


def clean(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_jpy(text: str):
    m = re.search(r"([\d,]+)\s*円", text or "") or re.search(r"[￥¥]\s*([\d,]+)", text or "")
    return int(m.group(1).replace(",", "")) if m else None


def brand_kr_of(text: str):
    low = (text or "").lower()
    for key, name in BRAND_KEYS.items():
        if key.lower() in low:
            return name
    return None


def type_keyword(name: str) -> str:
    """상품명에서 가장 앞에 나오는 유형 단어를 고른다(립 슬리핑 마스크가 '크림'으로 잡히지 않게)."""
    low = (name or "").lower()
    best = None
    for jp, kr in TYPE_KR:
        pos = low.find(jp.lower())
        if pos >= 0 and (best is None or pos < best[0]):
            best = (pos, kr)
    return best[1] if best else ""


def guess_cat(name: str, fallback="기타") -> str:
    low = (name or "").lower()
    order = [
        ("마스크팩", ("マスク", "パック")), ("세럼·앰플", ("セラム", "美容液", "アンプル")),
        ("토너·스킨", ("化粧水", "トナー")), ("크림", ("クリーム",)),
        ("선케어", ("日焼け止め", "uv", "サンクリーム")), ("클렌저", ("洗顔",)),
        ("클렌징", ("クレンジング",)), ("쿠션", ("クッション",)),
        ("파운데이션", ("ファンデ",)), ("립", ("リップ", "ティント")),
        ("아이섀도", ("シャドウ",)), ("치크", ("チーク",)),
        ("마스카라", ("マスカラ",)), ("아이라이너", ("ライナー",)),
        ("헤어", ("シャンプー", "トリートメント", "ヘア")),
        ("바디케어", ("ボディ",)), ("이너뷰티", ("サプリ",)),
        ("팔레트", ("パレット",)), ("아이브로우", ("アイブロウ",)),
        ("파우더", ("パウダー",)), ("프라이머", ("下地", "ベース")),
        ("클렌징", ("クレンジング", "オイル")),
    ]
    best = None
    for cat, keys in order:
        for k in keys:
            pos = low.find(k)
            if pos >= 0 and (best is None or pos < best[0]):
                best = (pos, cat)
    return best[1] if best else fallback


def estimate_weight(name: str, price_text: str, cat: str) -> int:
    text = f"{name} {price_text}"
    ml = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*(?:ml|mL|ML)", text)]
    if ml:
        return max(15, int(max(ml)))
    gram = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*g\b", text)]
    if gram:
        return max(10, int(max(gram)))
    sheets = [int(x) for x in re.findall(r"(\d+)\s*(?:枚|枚入|個入)", text)]
    if sheets:
        return max(20, max(sheets) * 25)
    return DEFAULT_WEIGHT.get(cat, 100)


# ---------------------------------------------------------------- @cosme

def parse_cosme(cat_id, cat_jp, cat_ko):
    url = f"https://www.cosme.net/categories/item/{cat_id}/ranking/"
    r = http_get(url, JP_H, timeout=25)
    if r is None:
        return [], "요청 실패"
    text = r.content.decode("shift_jis", "replace")
    if len(text) < 30000 or any(m in text for m in COSME_BLOCK_MARKERS[:2]):
        return [], "차단/안내 페이지"
    out = []
    for blk in re.split(r'<div class="keyword-ranking-item', text)[1:]:
        m_url = re.search(r'<h4 class="item"><a href="(https://www\.cosme\.net/products/(\d+)/)"', blk)
        m_name = re.search(r'<h4 class="item"><a[^>]*>(.*?)</a>', blk, re.S)
        m_brand = re.search(r'<span class="brand"><a[^>]*>(.*?)</a>', blk, re.S)
        m_price = re.search(r'<p class="price">(.*?)</p>', blk, re.S)
        m_score = re.search(r'reviewer-average[^"]*">([\d.]+)<', blk)
        m_rev = re.search(r'クチコミ<span>([\d,]+)</span>', blk)
        m_img = re.search(r'<img src="(https://fitter\.cosme\.net/media/product/[^"?]+)', blk)
        m_rank = re.search(r'icon_ranking_s_(\d+)\.png', blk)
        if not (m_url and m_name):
            continue
        price_text = clean(m_price.group(1)) if m_price else ""
        out.append({
            "id": f"csme-{m_url.group(2)}",
            "brand_jp": clean(m_brand.group(1)) if m_brand else "",
            "name": clean(m_name.group(1)),
            "cat": cat_ko, "cat_jp": cat_jp,
            "jp_price": parse_jpy(price_text), "price_text": price_text,
            "rank": int(m_rank.group(1)) if m_rank else None,
            "score": float(m_score.group(1)) if m_score else None,
            "reviews": int(m_rev.group(1).replace(",", "")) if m_rev else 0,
            "img": m_img.group(1) if m_img else "",
            "url": m_url.group(1),
            "src": "cosme",
        })
    return out, ""


# ---------------------------------------------------------------- Amazon JP

def amazon_session():
    s = requests.Session()
    s.headers.update(JP_H)
    s.cookies.set("i18n-prefs", "JPY", domain=".amazon.co.jp")
    return s, s.get("https://www.amazon.co.jp/", timeout=25)


def parse_amazon(page_text, brand_kr, query_label):
    imgs = []
    for m in re.finditer(r'<img[^>]*class="s-image"[^>]*>', page_text):
        tag = m.group(0)
        alt = re.search(r'alt="([^"]*)"', tag)
        src = re.search(r'src="([^"]+)"', tag)
        if alt and src:
            imgs.append((m.start(), html.unescape(alt.group(1)), src.group(1)))
    prices = [(m.start(), int(m.group(1).replace(",", "")))
              for m in re.finditer(r'<span class="a-offscreen">￥([\d,]+)</span>', page_text)]
    links = [(m.start(), m.group(1)) for m in
             re.finditer(r'href="(/[^"]*?/dp/([A-Z0-9]{10})[^"]*)"', page_text)]
    ppos = [p[0] for p in prices]
    lpos = [l[0] for l in links]
    out = []
    for pos, alt, src in imgs:
        if brand_kr.lower() not in "" and not brand_kr:
            pass
        if len(alt) < 8:
            continue
        ip = bisect.bisect_left(ppos, pos)
        if ip >= len(prices) or prices[ip][0] - pos > 8000:
            continue
        il = bisect.bisect_left(lpos, pos)
        asin = None
        if il < len(links) and links[il][0] - pos < 8000:
            m = re.search(r"/dp/([A-Z0-9]{10})", links[il][1])
            asin = m.group(1) if m else None
        if not asin:
            continue
        title = alt
        cat = guess_cat(title)
        low = title.lower()
        beauty_word = any(k in low for k in ("コスメ", "美容", "スキンケア", "メイク",
                                             "化粧", "クレンジング", "韓国コスメ", "뷰티"))
        if cat == "기타" and not beauty_word:
            continue          # 브랜드 이름만 걸린 다른 물건(벨트·자동차 부품 등)은 버린다
        if any(k in low for k in ("ベルト", "ステアリング", "車 ", "タイヤ", "部品")):
            continue
        price = prices[ip][1]
        out.append({
            "id": f"amzn-{asin}",
            "brand_jp": query_label,
            "name": title,
            "cat": cat, "cat_jp": "",
            "jp_price": price, "price_text": f"￥{price:,}",
            "rank": None, "score": None, "reviews": None,
            "img": src,
            "url": f"https://www.amazon.co.jp/dp/{asin}",
            "src": "amazon",
        })
    return out


def collect_amazon(brands, per_brand=6, verbose=False):
    session, first = amazon_session()
    if first is None or first.status_code != 200:
        return [], "Amazon 접속 실패"
    if "i18n-prefs" not in session.cookies:
        session.cookies.set("i18n-prefs", "JPY", domain=".amazon.co.jp")
    items, disabled, seen = [], False, set()
    for i, (jp_name, kr_name) in enumerate(brands):
        if disabled:
            break
        r = None
        for attempt in range(2):
            try:
                r = session.get("https://www.amazon.co.jp/s", params={"k": jp_name}, timeout=25)
                if r.status_code == 200 and len(r.text) > 200000:
                    break
            except Exception:  # noqa: BLE001
                r = None
            time.sleep(3 + attempt * 3)
        if r is None or r.status_code != 200:
            continue
        low = r.text.lower()
        if "api-services-support@amazon.com" in low or "ロボットではない" in low:
            print("  ! Amazon 로봇 확인 페이지 — Amazon 수집 중단", file=sys.stderr)
            disabled = True
            break
        parsed = parse_amazon(r.text, kr_name, jp_name)
        cand = [it for it in parsed
                if brand_kr_of(it["name"]) == kr_name or jp_name.lower() in it["name"].lower()]
        for it in cand[:per_brand]:
            if it["id"] in seen or not it["jp_price"]:
                continue
            seen.add(it["id"])
            it["brand_kr"] = kr_name
            items.append(it)
        if verbose:
            print(f"  Amazon {jp_name}: {len(cand[:per_brand])}개")
        time.sleep(1.5 + (i % 3))
    return items, ("" if items else "상품 없음")


# ---------------------------------------------------------------- 네이버 최저가
# 일본어 상품명만으로는 같은 상품을 못 찾는 일이 많다. 상품명의 핵심 단어(5番 白玉グルタチオン 등)를
# 한국어로 옮겨 검색어를 만들고, 좁은 검색어부터 차례로 시도한다.
JP_KR_TOKENS = [
    ("白玉", "백옥"), ("グルタチオン", "글루타치온"), ("グルタチン", "글루타치온"),
    ("ヒアルロン酸", "히알루론산"), ("レチノール", "레티놀"), ("ナイアシンアミド", "나이아신아마이드"),
    ("セラミド", "세라마이드"), ("シカ", "시카"), ("ツボクサ", "병풀"), ("ビタミン", "비타민"),
    ("コラーゲン", "콜라겐"), ("ペプチド", "펩타이드"), ("アゼライン", "아젤라인"),
    ("トーニング", "토닝"), ("ブースター", "부스터"), ("エッセンス", "에센스"),
    ("アンプル", "앰플"), ("セラム", "세럼"), ("美容液", "세럼"), ("化粧水", "토너"),
    ("トナー", "토너"), ("ローション", "로션"), ("乳液", "에멀전"), ("クリーム", "크림"),
    ("シートマスク", "마스크팩"), ("マスク", "마스크"), ("パック", "팩"), ("シート", "시트"),
    ("リップ", "립"), ("ティント", "틴트"), ("バーム", "밤"), ("スリーピング", "슬리핑"),
    ("クッション", "쿠션"), ("ファンデ", "파운데이션"), ("パレット", "팔레트"),
    ("シャドウ", "섀도우"), ("チーク", "치크"), ("マスカラ", "마스카라"), ("ライナー", "라이너"),
    ("アイブロウ", "아이브로우"), ("クレンジング", "클렌징"), ("洗顔", "클렌저"),
    ("日焼け止め", "선크림"), ("サンクリーム", "선크림"), ("ミスト", "미스트"),
    ("シャンプー", "샴푸"), ("トリートメント", "트리트먼트"), ("オイル", "오일"),
    ("ジェル", "젤"), ("パウダー", "파우더"), ("コンシーラー", "컨실러"),
    ("ハイライター", "하이라이터"), ("ピーリング", "필링"), ("バブル", "버블"),
    ("スポット", "스팟"), ("ミルク", "밀크"), ("ウォーター", "워터"),
    ("リペア", "리페어"), ("ホワイトニング", "화이트닝"), ("ホワイト닝", "화이트닝"),
    ("ブライトニング", "브라이트닝"), ("ブライト닝", "브라이트닝"), ("メラニン", "멜라닌"),
    ("トーンアップ", "톤업"), ("カバー", "커버"), ("グロウ", "글로우"), ("デューイ", "듀이"),
    ("モイスチャー", "모이스처"), ("ハイドレーティング", "하이드레이팅"), ("ヒドロ", "히드로"),
    ("ノーセバム", "노세범"), ("ピュア", "퓨어"), ("ディープ", "딥"), ("デイリー", "데일리"),
    ("セット", "세트"), ("ミニ", "미니"), ("リフィル", "리필"), ("エイジング", "에이징"),
    ("ダブル", "더블"), ("トリプル", "트리플"), ("スムース", "스무스"), ("リップケア", "립케어"),
]
JP_STOP_LATIN = {"the", "and", "for", "with", "spf", "pa", "ml", "new", "set", "plus"}
BRAND_ALIASES = {
    "롬앤": ("롬앤", "rom&nd", "romand", "rom&", "ロムアンド"),
    "코스알엑스": ("코스알엑스", "cosrx"),
    "3CE": ("3ce", "쓰리씨이", "스리씨이"),
    "스킨1004": ("스킨1004", "skin1004"),
}


def kr_queries(item) -> list[str]:
    """상품 하나에 시도할 네이버 검색어(좁은 것 → 넓은 것)."""
    brand = (item.get("brand_kr") or "").strip()
    name = item.get("name") or ""
    cat = (item.get("type_kr") or "").strip()
    low = name.lower()

    toks: list[tuple[int, str]] = []
    for m in re.finditer(r"(\d+)\s*番", name):
        toks.append((m.start(), f"{m.group(1)}번"))
    for jp, kr in JP_KR_TOKENS:
        pos = low.find(jp.lower())
        if pos >= 0:
            toks.append((pos, kr))
    ordered: list[str] = []
    for _pos, kr in sorted(toks, key=lambda x: x[0]):
        if kr not in ordered:
            ordered.append(kr)
    toks = ordered
    latin: list[str] = []
    for w in re.findall(r"[A-Za-z][A-Za-z0-9&.'’+-]{2,}", name):
        if w.lower() in JP_STOP_LATIN or w.lower() in brand.lower():
            continue
        if w.lower() not in [x.lower() for x in latin]:
            latin.append(w)

    out = []
    if brand and toks:
        out.append(" ".join([brand] + toks[:3] + ([cat] if cat and cat not in toks[:3] else [])))
    if brand and latin and cat:
        out.append(" ".join([brand] + latin[:2] + [cat]))
    if brand and latin:
        out.append(" ".join([brand] + latin[:2]))
    if brand and cat:
        out.append(f"{brand} {cat}")
    if brand and toks:
        out.append(" ".join([brand] + toks[:1]))
    if brand:
        out.append(brand)
    seen, qs = set(), []
    for q in out:
        q = re.sub(r"\s+", " ", q).strip()
        if q and q not in seen:
            seen.add(q)
            qs.append(q)
    return qs


def _norm_name(s: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", s or "")).lower()


WANT_WORDS = {
    "마스크팩": ("마스크", "시트팩", "필름팩", "팩"),
    "세럼·앰플": ("세럼", "앰플", "에센스"),
    "토너·스킨": ("토너", "스킨"),
    "크림": ("크림",),
    "로션·에멀전": ("로션", "에멀전"),
    "선케어": ("선크림", "선스틱", "선케어", "썬크림", "자외선"),
    "클렌저": ("클렌저", "클렌징폼", "세안", "폼클렌"),
    "클렌징": ("클렌징", "클렌저", "리무버"),
    "쿠션": ("쿠션",),
    "파운데이션": ("파운데이션", "파데"),
    "립": ("립", "틴트", "립스틱", "립밤", "밤"),
    "립·글로스": ("립", "틴트", "글로스", "밤"),
    "아이섀도": ("섀도", "섀도우", "아이팔레트", "팔레트"),
    "치크": ("치크", "블러셔"),
    "마스카라": ("마스카라",),
    "아이라이너": ("라이너",),
    "아이브로우": ("아이브로우", "브로우"),
    "헤어": ("샴푸", "트리트먼트", "헤어"),
    "바디케어": ("바디", "로션"),
    "이너뷰티": ("영양제", "세럼", "앰플", "콜라겐"),
    "메이크업 소품": ("브러시", "퍼프", "스펀지"),
}
TYPE_WORDS = ("마스크", "시트팩", "세럼", "앰플", "에센스", "토너", "스킨", "로션", "에멀전",
              "크림", "선크림", "선스틱", "클렌징", "클렌저", "쿠션", "파운데이션", "립", "틴트",
              "글로스", "섀도", "치크", "마스카라", "라이너", "브로우", "샴푸", "트리트먼트",
              "바디", "영양제", "패드", "미스트", "오일")


def want_words(item):
    cat = item.get("cat") or ""
    words = list(WANT_WORDS.get(cat, ())) if cat not in ("", "기타") else []
    if not words:
        words = list(WANT_WORDS.get(item.get("type_kr") or "", ()))
    if not words:
        nm = _norm_name(item.get("name"))
        words = [w for w in TYPE_WORDS if w in nm]
    return words


def pick_kr(item, cands):
    """네이버 후보 중 이 상품과 가장 잘 맞는 것의 (이름, 가격, 묶음여부, 링크)."""
    if not cands:
        return None
    brand = _norm_name(item.get("brand_kr"))
    qs = kr_queries(item)
    key = [_norm_name(w) for w in qs[0].split() if w != item.get("brand_kr")] if qs else []
    want = want_words(item)
    aliases = BRAND_ALIASES.get(item.get("brand_kr") or "", ())

    def brand_in(n):
        if brand and brand in n:
            return True
        return any(_norm_name(a) in n for a in aliases)

    def type_ok(n):
        return (not want) or any(w in n for w in want)

    scored = []
    for c in cands:
        name = c.get("name") if isinstance(c, dict) else c
        price = c.get("price") if isinstance(c, dict) else 0
        url = (c.get("url") or "") if isinstance(c, dict) else ""
        n = _norm_name(name)
        if not price or not type_ok(n):
            continue
        scored.append((brand_in(n), sum(1 for k in key if k and k in n), price, name, url))
    if not scored:
        return None
    if any(s[0] for s in scored):
        scored = [s for s in scored if s[0]]
    best_hit = max(s[1] for s in scored)
    pick = [s for s in scored if s[1] == best_hit]
    single = [s for s in pick if not BUNDLE_RE.search(s[3] or "")]
    pool = [s for s in (single or pick) if s[2] >= 1000] or single or pick
    _, _, price, name, url = min(pool, key=lambda s: s[2])
    return name, int(price), bool(BUNDLE_RE.search(name)), url


# 카드 안에서 그대로 쓸 수 있는 판매처 링크(직접 상품 페이지).
KR_SHOP_LINK_RE = re.compile(
    r'href="(https://(?:search\.shopping\.naver\.com|smartstore\.naver\.com|'
    r'm\.smartstore\.naver\.com|brand\.naver\.com|www\.coupang\.com|'
    r'm\.coupang\.com|www\.oliveyoung\.co\.kr)[^"]*)"')
KR_NV_MID_RE = re.compile(r'nv_mid=(\d+)')


def _kr_card_bounds(text, pos):
    """pos(상품 이미지·이름 위치)가 속한 상품 카드 블록의 (시작, 끝). 못 찾으면 None.

    네이버 모바일 쇼핑 결과는 상품 하나가 <li> 하나이고 그 안에 <li>가 다시 열리지
    않는다. 목록 전체를 감싼 <li>는 안에 <li>를 품으므로 카드 경계로 쓰지 않는다.
    """
    start = text.rfind("<li", 0, pos + 1)
    if start < 0:
        return None
    end = text.find("</li>", pos)
    if end < 0:
        return None
    if text.find("<li", start + 3, end) >= 0:
        return None
    return start, end


def _kr_card_url(card):
    """카드 블록에서 이 상품의 구매/상품 링크를 고른다.

    링크 앵커(href)는 카드 이미지보다 **앞쪽**에 있으므로 카드 안 어디에 있든 찾는다.
    직접 판매처(스마트스토어·브랜드스토어·쿠팡·올리브영) 링크가 있으면 그대로 쓰고,
    없으면 카드의 상품 번호(nv_mid)로 네이버 가격비교(카탈로그) 주소를 만든다.
    """
    m = KR_SHOP_LINK_RE.search(card)
    if m:
        return html.unescape(m.group(1))
    m = KR_NV_MID_RE.search(card)
    if m:
        return "https://search.shopping.naver.com/catalog/" + m.group(1)
    return ""


def naver_search(query, limit=12):
    """네이버 모바일 쇼핑 검색 결과의 (상품명, 가격, 상품 링크) 목록."""
    r = http_get("https://m.search.naver.com/search.naver", KR_H,
                 params={"where": "m_shop", "query": query}, tries=2, timeout=20)
    if r is None:
        return []
    text = r.text
    names = []
    for tag in re.findall(r"<img[^>]+pstatic\.net[^>]*>", text):
        m = re.search(r'alt="([^"]*)"', tag)
        if m:
            nm = clean(m.group(1))
            if nm and nm not in names:
                names.append(nm)
    pairs = []
    cursor = 0
    for name in names:
        idx = -1
        for ln in (10, 8, 6):
            idx = text.find(html.escape(name[:ln], quote=False), cursor)
            if idx < 0:
                idx = text.find(html.escape(name[:ln], quote=True), cursor)
            if idx >= 0:
                break
        window = text[idx: idx + 3500] if idx >= 0 else ""
        pr = [int(x.replace(",", "")) for x in
              re.findall(r'>([\d,]{3,9})</span><span class="[^"]{4,}">원<', window)]
        if pr:
            # 링크는 카드 이미지보다 앞쪽에 있어 뒤쪽만 보면 놓친다 — 카드 블록 전체를 본다.
            bounds = _kr_card_bounds(text, idx)
            card = text[bounds[0]:bounds[1]] if bounds else text[max(0, idx - 2000): idx + 3500]
            pairs.append({"name": name, "price": min(pr[:2]),
                          "url": _kr_card_url(card)})
            cursor = max(cursor, idx + 1)
    return pairs[:limit]


def naver_price(item, max_queries=3):
    """상품의 한국 최저가를 찾는다 → (이름, 가격, 묶음여부, 검색어)."""
    for q in kr_queries(item)[:max_queries]:
        got = pick_kr(item, naver_search(q))
        if got:
            return got[0], got[1], got[2], q, got[3]
        time.sleep(0.4)
    return None


SOLDOUT_MARKS = ("在庫切れ", "現在在庫切れです", "お取り扱いできません", "取り扱いができません",
                 "一時的に在庫切れ", "販売を終了しました")


def amazon_soldout(url):
    """Amazon 상품 페이지에서 품절 여부를 본다. 알 수 없으면 None."""
    if "/dp/" not in (url or ""):
        return None
    try:
        r = requests.get(url, headers=JP_H, timeout=20)
        if r.status_code != 200 or len(r.text) < 50000:
            return None
        t = r.text
        if any(m in t for m in SOLDOUT_MARKS):
            return True
        if "カートに入れる" in t or "今すぐ買う" in t:
            return False
        return None
    except Exception:  # noqa: BLE001
        return None


def fx_jpy_krw():
    r = http_get("https://open.er-api.com/v6/latest/JPY", {"User-Agent": "jp-market-research"},
                 tries=2, timeout=15)
    if r is None:
        return None, ""
    try:
        d = r.json()
        return float(d["rates"]["KRW"]), d.get("time_last_update_utc", "")
    except Exception:  # noqa: BLE001
        return None, ""


def load_prev(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--out", default=os.path.join(here, "data", "latest.json"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--no-amazon", action="store_true")
    ap.add_argument("--no-cosme", action="store_true")
    ap.add_argument("--max-naver", type=int, default=0,
                    help="한 번에 조회할 상품 수 상한 (0=전부 조회, 기본값)")
    ap.add_argument("--no-stock", action="store_true", help="Amazon 품절 확인 건너뛰기")
    ap.add_argument("--max-stock", type=int, default=40, help="품절 확인할 Amazon 상품 수")
    ap.add_argument("--gap", type=float, default=2.2, help="@cosme 요청 간격(초)")
    args = ap.parse_args()

    prev = load_prev(args.out)
    prev_items = {it["id"]: it for it in prev.get("items", [])}
    started = now_kst()
    items, sources = [], []

    # 1) @cosme
    cosme_items, cosme_errors = [], []
    if not args.no_cosme:
        for cid, cjp, cko in CATEGORIES:
            got, err = parse_cosme(cid, cjp, cko)
            if err:
                cosme_errors.append(f"{cko}:{err}")
                if len(cosme_errors) >= 3:
                    print("  ! @cosme 연속 실패 — 이번 실행에서는 중단", file=sys.stderr)
                    break
            cosme_items.extend(got)
            if args.verbose:
                print(f"  @cosme {cko}: {len(got)}")
            time.sleep(args.gap)
        sources.append({"id": "cosme", "label": "@cosme 카테고리 랭킹",
                        "ok": bool(cosme_items),
                        "total": len(cosme_items),
                        "note": "; ".join(cosme_errors[:2]) if cosme_errors else "정상"})
    for it in cosme_items:
        bk = brand_kr_of(it["brand_jp"]) or brand_kr_of(it["name"])
        if not bk:
            continue
        it["brand_kr"] = bk
        items.append(it)

    # 2) Amazon.co.jp 브랜드 검색
    if not args.no_amazon:
        amz, err = collect_amazon(BRANDS, per_brand=8, verbose=args.verbose)
        sources.append({"id": "amazon", "label": "Amazon.co.jp 브랜드 검색",
                        "ok": bool(amz), "total": len(amz), "note": err or "정상"})
        items.extend(amz)

    # 중복 제거 (같은 id)
    dedup = {}
    for it in items:
        dedup.setdefault(it["id"], it)
    items = list(dedup.values())

    # 3) 무게·유형·플래그 채우기
    for it in items:
        it["weight_g"] = estimate_weight(it["name"], it.get("price_text", ""), it["cat"])
        it["type_kr"] = type_keyword(it["name"])
        it["flags"] = ["화장품"] if it["cat"] not in ("이너뷰티", "메이크업 소품") else []
        it["seen"] = started
        it["first"] = prev_items.get(it["id"], {}).get("first", started)

    # 4) 네이버 최저가 — 이번 목록의 **모든 상품**을 조회한다(캐시·개수 제한으로 건너뛰지 않는다).
    naver_ok = tried = 0
    limit = args.max_naver if (args.max_naver or 0) > 0 else len(items)
    for it in items:
        old = prev_items.get(it["id"], {})
        if tried >= limit:
            it["kr_price"] = old.get("kr_price")
            it["kr_name"] = old.get("kr_name")
            it["kr_bundle"] = old.get("kr_bundle")
            it["kr_url"] = old.get("kr_url")
            it["kr_query"] = old.get("kr_query")
            it["kr_at"] = old.get("kr_at")
            continue
        res = naver_price(it)
        tried += 1
        if res:
            naver_ok += 1
            kr_name, kr_price, kr_bundle, kr_query, kr_url = res
            it["kr_price"], it["kr_name"] = int(kr_price), kr_name
            it["kr_bundle"] = kr_bundle
            it["kr_query"] = kr_query
            it["kr_url"] = kr_url
            it["kr_at"] = started
        else:
            it["kr_price"] = old.get("kr_price")
            it["kr_name"] = old.get("kr_name")
            it["kr_bundle"] = old.get("kr_bundle")
            it["kr_url"] = old.get("kr_url")
            it["kr_query"] = old.get("kr_query") or (kr_queries(it)[0] if kr_queries(it) else "")
            it["kr_at"] = old.get("kr_at")
        time.sleep(0.45)
    sources.append({"id": "naver", "label": "네이버 쇼핑 최저가", "ok": naver_ok > 0,
                    "matched": naver_ok, "tried": tried, "note": ""})
    print(f"상품 {len(items)}개 · 한국 최저가 {naver_ok}/{tried}건")

    # 5) 이전에만 있던 상품 30일 유지
    cutoff = datetime.now(KST) - timedelta(days=30)
    for iid, old in prev_items.items():
        if iid in dedup:
            continue
        try:
            first = datetime.fromisoformat(old.get("first", ""))
        except Exception:  # noqa: BLE001
            first = cutoff
        if first >= cutoff:
            old["stale"] = True
            dedup[iid] = old

    for it in dedup.values():
        if it.get("kr_price") is not None and not isinstance(it.get("kr_price"), int):
            it["kr_price"] = None
        if it.get("kr_name") is not None and isinstance(it.get("kr_name"), int):
            it["kr_name"] = None

    rate, fx_ts = fx_jpy_krw()
    sources.append({"id": "fx", "label": "엔화 환율", "ok": bool(rate),
                    "note": "open.er-api.com"})

    # 일본 품절 표시 — Amazon 상품은 상품 페이지의 재고 안내로 확인한다(느리므로 개수 제한).
    if not args.no_stock:
        sold = 0
        for it in dedup.values():
            if it.get("src") != "amazon" or not it.get("url") or sold >= args.max_stock:
                continue
            flag = amazon_soldout(it["url"])
            if flag is not None:
                it["jp_soldout"] = flag
                it["stock_checked"] = started
                sold += 1
                time.sleep(0.6)

    # 일본 소매가(원 환산)보다 한국 최저가가 비싸면 역직구 의미가 없다 — 표시에서 뺀다(데이터는 남김)
    if rate:
        for it in dedup.values():
            jp, kr = it.get("jp_price"), it.get("kr_price")
            if jp and kr and rate and float(kr) > float(jp) * float(rate):
                it["kr_excluded"] = True
            else:
                it.pop("kr_excluded", None)

    def sort_key(x):
        if x.get("src") == "cosme":
            return (0, x.get("rank") or 99)
        return (1, -(x.get("reviews") or 0))

    final_items = sorted(dedup.values(), key=sort_key)

    data = {
        "schema": 1,
        "updated_at": started,
        "fx": {"jpy_krw": round(rate, 4) if rate else prev.get("fx", {}).get("jpy_krw"),
               "fetched_at": fx_ts or prev.get("fx", {}).get("fetched_at", ""),
               "source": "open.er-api.com"},
        "sources": sources,
        "items": final_items,
    }
    print(f"최종 {len(final_items)}개 · 1엔 = {data['fx']['jpy_krw']}원")

    if args.dry_run:
        print(json.dumps(sources, ensure_ascii=False, indent=2))
        return 0
    if not final_items and not prev_items:
        print("수집원이 모두 실패 — 파일을 만들지 않습니다.", file=sys.stderr)
        return 2

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"저장: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
