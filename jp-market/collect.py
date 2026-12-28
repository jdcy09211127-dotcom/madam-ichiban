#!/usr/bin/env python3
"""일본 역직구 시장조사 — 3시간마다 일본 인기 상품·일본가·한국 최저가·엔화 환율을 모아
jp-market/data/latest.json 을 갱신한다. 피클 티켓을 쓰지 않고 GitHub Actions에서 돈다.

수집원
  1) @cosme (www.cosme.net) 카테고리 랭킹 — 일본 20~30대 여성 뷰티 랭킹.
     브랜드·상품명·일본 판매가(엔, 세금 포함)·리뷰 수·평점·이미지·상품 URL.
  2) Amazon.co.jp 브랜드 검색 — 한국 브랜드명으로 검색해 실제 판매 중인 상품과 일본 판매가(엔)·
     이미지·리뷰 수를 읽는다. @cosme가 막혔을 때(또는 랭킹에 없는 상품)를 채우는 두 번째 소스.
  3) Qoo10 Japan (www.qoo10.jp) — '한국 코스메' 인기순(ランキング順)과 신착순(SORT_GD_NO)
     검색 결과. 한국에서 발송(shp_ntn=韓国)하는 상품만 담는다(역직구 경쟁 상품).
  4) LIPS (lipscosme.com) — 韓国コスメ feature 랭킹(20대·30대)과 최신 발매 상품.
     브랜드·상품명·참고가(엔)·최신 발매일·리뷰 수·평점·이미지·상품 URL.
  5) 네이버 모바일 쇼핑 검색 — 같은 상품의 한국 최저가(원).
  6) open.er-api.com — 엔화→원 환율(무료, 키 없음).
  7) 일본 현지 버즈 — Yahoo! JAPAN 실시간 검색(야후가 색인한 X 게시물 수·좋아요), Google Japan
     자동완성(브랜드별로 실제 많이 검색되는 상품 유형), Google Trends Japan 급상승, Yahoo! JAPAN 웹 검색
     제목을 읽어 상품마다 bz(0~100) 점수를 붙인다. X·인스타그램은 로그인 월이라 직접 못 읽는다.
     * 인기 리스트 정렬은 (출처, 버즈 20점 묶음, 랭킹) — 현지에서 화제인 상품이 상위로 온다.
     * X(트위터) 직접(x.com·api.x.com)은 로그인 리다이렉트·403, Instagram 해시태그면은 로그인 월,
       Yahoo!ショッピング 랭킹/검색(/ranking/, /search)은 HTTP 500 — 이 셋은 쓰지 않는다.
  8) 올리브영 Japan (global.oliveyoung.com) — 배송 국가를 일본(110)으로 둔 'Top Orders'
     베스트셀러(일본 고객이 많이 산 순). 명동타운점 등 올리브영 매장이 일본 관광객의 핵심
     화장품 매장이라 '명동 화장품 매장 일본인 판매 우수 아이템'으로 쓴다. 한국 사이트는 403 차단.
  9) 한국 면세점 Japan — 롯데면세점(jpn.lottedfs.com) 주간 베스트셀러 4개 카테고리(60개씩),
     신라면세점(www.shilladfs.com/estore/kr/ja) 베스트 상품(판매·찜·리뷰). 한국 브랜드만 남긴다.
     면세점 가격은 달러(≈엔)라 일본 판매가(jp_price)는 Qoo10 Japan 검색에서 같은 상품·용량의
     가격을 찾아 [8)·9) 공통으로] 채우고, 못 찾은 상품은 뺀다(미확인 숨김).
  10) 실행 시간 예산 --budget(기본 1020초=17분) — 워크플로 20분 제한 전에 남는 단계를 접거나
     줄인다. Amazon 이 연속으로 결과 0(로봇 페이지)이면 그 실행의 Amazon 수집을 접는다.

  * Qoo10은 HTTP/1.1 요청을 '접근 제한' 페이지로 돌려보내므로 curl --http2 로 받는다.
  * LIPS는 브라우저에 가까운 헤더(Referer·Accept-Language·gzip)가 없으면 CloudFront가 403을 준다.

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
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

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
    # 올리브영(일본 배송)·면세점 일본어 사이트에서 보이는 한국 브랜드
    "ヘラ": "헤라", "hera": "헤라", "ノンフィクション": "논픽션", "nonfiction": "논픽션",
    "aestura": "에스트라", "エストラ": "에스트라", "リジュラン": "리쥬란", "rejuran": "리쥬란",
    "lgプラエル": "LG프라엘", "lg pral": "LG프라엘", "プラエル": "LG프라엘", "lg pra.l": "LG프라엘",
    "ヨンジャク": "연작", "yunjac": "연작", "エルツティン": "아르즈틴", "arztin": "아르즈틴",
    "メディヒール": "메디힐", "mediheal": "메디힐", "ジョンセンムル": "정샘물",
    "デュイセル": "듀이셀", "dewycel": "듀이셀", "ザ・セム": "더샘", "sw19": "SW19",
    "スキンフード": "스킨푸드", "skinfood": "스킨푸드", "ホリカホリカ": "홀리카홀리카",
    "holika holika": "홀리카홀리카", "ダルバ": "달바", "d'alba": "달바",
    "イリユン": "일리윤", "illiyoon": "일리윤", "ラクトフィット": "락토핏", "lactofit": "락토핏",
    "セリマックス": "셀리맥스", "ドクターエルシア": "닥터엘시아", "dr.althea": "닥터엘시아",
    # Qoo10·LIPS에서 자주 보이는 한국 브랜드 (역직구 대상 판별·한국 최저가 검색어용)
    "dr.melaxin": "닥터멜락신", "melaxin": "닥터멜락신", "no:prob": "노프롭", "noprob": "노프롭",
    "wellderma": "웰더마", "ウェルダーマ": "웰더마",
    "reju-all": "닥터리쥬올", "rejuall": "닥터리쥬올", "cen24": "씨엔24",
    "celimax": "셀리맥스", "haruharu": "하루하루원더", "banila co": "바닐라코", "バニラコ": "바닐라코",
    "dr.g": "닥터지", "ドクタージー": "닥터지", "primera": "프리메라", "ariul": "아리울", "アリウル": "아리울",
    "its skin": "잇츠스킨", "イッツスキン": "잇츠스킨", "mixon": "믹순", "ミクスン": "믹순",
    "insselderm": "인셀덤", "インセルダーム": "인셀덤", "thankyou farmer": "땡큐파머",
    "juve look": "쥬브룩", "tender garden": "텐더가든", "near:garden": "니어가든", "murav": "뮤라브",
    "kind step": "카인드스텝", "another face": "어나더페이스", "iope": "아이오페", "アイオペ": "아이오페",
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
# 네이버 조회 상태 (이번 실행에서 계속 실패하면 빠져나가기 위한 것)
NAVER_STATE = {"fails": 0, "blocked": False}


def now_kst() -> str:
    return datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00")


# ---------------------------------------------------------------- 실행 시간 예산
# 워크플로 timeout-minutes: 20 안에 반드시 끝나도록, 시작 시각 기준 예산(_DEADLINE)을 두고
# 남는 시간이 적으면 뒤쪽 단계(Amazon·버즈·네이버·품절 확인)를 접거나 줄인다.
_DEADLINE = None


def time_left() -> float:
    """예산이 끝날 때까지 남은 초(예산이 없으면 아주 큰 값)."""
    return (_DEADLINE - time.time()) if _DEADLINE else 10 ** 9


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


def collect_amazon(brands, per_brand=6, verbose=False, sort_new=False):
    session, first = amazon_session()
    if first is None or first.status_code != 200:
        return [], "Amazon 접속 실패"
    if "i18n-prefs" not in session.cookies:
        session.cookies.set("i18n-prefs", "JPY", domain=".amazon.co.jp")
    items, disabled, seen = [], False, set()
    zero_streak = 0
    # Amazon은 이 IP에 결과 0개인 페이지(로봇 안내)를 주는 때가 있다 — 그때는 시간만 갉아먹으므로
    # 연속으로 비면 이번 실행의 Amazon 수집을 접는다(인기 검색 3연속 · 신상 8연속).
    zero_limit = 8 if sort_new else 3
    for i, (jp_name, kr_name) in enumerate(brands):
        if disabled or time_left() < (690 if sort_new else 780):
            break
        r = None
        params = {"k": jp_name}
        if sort_new:
            params["s"] = "date-desc-rank"   # 신상(발매일) 순
        for attempt in range(2):
            try:
                r = session.get("https://www.amazon.co.jp/s", params=params, timeout=25)
                if r.status_code == 200 and len(r.text) > 200000:
                    break
            except Exception:  # noqa: BLE001
                r = None
            time.sleep(3 + attempt * 3)
        if r is None or r.status_code != 200:
            zero_streak += 1
            if zero_streak >= zero_limit:
                print(f"  ! Amazon {zero_streak}연속 실패/결과 0 — 이번 실행의 Amazon 수집을 접습니다", file=sys.stderr)
                break
            continue
        low = r.text.lower()
        if "api-services-support@amazon.com" in low or "ロボットではない" in low:
            print("  ! Amazon 로봇 확인 페이지 — Amazon 수집 중단", file=sys.stderr)
            disabled = True
            break
        parsed = parse_amazon(r.text, kr_name, jp_name)
        cand = [it for it in parsed
                if brand_kr_of(it["name"]) == kr_name or jp_name.lower() in it["name"].lower()]
        added = 0
        for it in cand[:per_brand]:
            if it["id"] in seen or not it["jp_price"]:
                continue
            seen.add(it["id"])
            it["brand_kr"] = kr_name
            it["pop"] = not sort_new
            it["new"] = bool(sort_new)
            items.append(it)
            added += 1
        if verbose:
            print(f"  Amazon {jp_name}: {len(cand[:per_brand])}개")
        zero_streak = 0 if added else zero_streak + 1
        if zero_streak >= zero_limit:
            print(f"  ! Amazon {zero_streak}연속 결과 0 — 이번 실행의 Amazon 수집을 접습니다", file=sys.stderr)
            break
        time.sleep(1.5 + (i % 3))
    return items, ("" if items else "상품 없음")


# ---------------------------------------------------------------- Qoo10 Japan (인기 · 신상)
# Qoo10은 접속 IP 대역을 보고 HTTP/1.1 요청을 'アクセス制限' 안내 페이지(약 5KB)로 돌려보낸다.
# 같은 주소를 curl --http2 로 받으면 정상 페이지가 온다.
QOO10_H = {
    "User-Agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                   "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja-JP,ja;q=0.9",
    "Referer": "https://m.qoo10.jp/",
}
QOO10_BLOCK = ("アクセス制限", "Access Denied")
QOO10_KEYWORDS = ["韓国コスメ", "韓国 化粧品"]

# LIPS는 브라우저에 가까운 헤더가 없으면 CloudFront가 403으로 막는다.
LIPS_H = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
                   "(KHTML, like Gecko) Version/17.4 Safari/605.1.15"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja-JP,ja;q=0.9",
    "Referer": "https://www.google.com/",
    "Accept-Encoding": "gzip, deflate",
}
# LIPS 韓国コスメ feature 랭킹 (카테고리 id, 한국어 라벨)
LIPS_RANKINGS = [
    ("130", "스킨케어"),
    ("62", "메이크업"),
    ("128", "립"),
    ("79", "베이스메이크업"),
    ("131", "아이케어"),
]
LIPS_AGES = ("2", "3")          # 20代 · 30代
LIPS_NEW_DAYS = 120               # 최신 발매일이 이 안쪽이면 신상으로 본다


def curl_get(url, headers, timeout=25):
    """HTTP/2로 페이지를 받는다(curl). 실패하면 ("", 0)."""
    cmd = ["curl", "-sS", "--http2", "--compressed", "--max-time", str(int(timeout)),
           "-w", "\n__STATUS__%{http_code}"]
    for k, v in headers.items():
        cmd += ["-H", f"{k}: {v}"]
    cmd.append(url)
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
    except Exception:  # noqa: BLE001
        return "", 0
    body = r.stdout.decode("utf-8", "replace")
    status = 0
    if "__STATUS__" in body:
        body, _, st = body.rpartition("__STATUS__")
        try:
            status = int(st.strip() or 0)
        except ValueError:
            status = 0
    return body, status


def text_get(url, headers, timeout=25, tries=2):
    """requests로 HTML을 받는다. 실패하면 ("", 상태코드)."""
    last = 0
    for attempt in range(tries):
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200:
                return r.text, 200
            last = r.status_code
        except Exception:  # noqa: BLE001
            last = 0
        time.sleep(1.5 + attempt * 2)
    return "", last


def parse_qoo10(text, kind):
    """Qoo10 모바일 검색 결과 <li data_gd_no="..."> 블록을 상품으로 바꿔준다."""
    out = []
    for idx, m in enumerate(re.finditer(r'<li data_gd_no="(\d+)"(.*?)</li>', text, re.S), start=1):
        code, blk = m.group(1), m.group(2)
        m_title = re.search(r'list_v2_title">([^<]*)<', blk)
        if not m_title:
            continue
        title = clean(m_title.group(1))
        if len(title) < 6:
            continue
        m_brand = re.search(r'common_ui_seller_brand[^"]*">([^<]*)<', blk)
        brand = clean(m_brand.group(1)) if m_brand else ""
        brand = re.sub(r"^(公式|正規品)\s*", "", brand).strip()
        m_url = re.search(r'href="(/gmkt\.inc/Mobile/Goods/goods\.aspx\?goodscode=\d+)[^"]*"', blk)
        m_price = re.search(r'price_final_value">([\d,]+)<', blk)
        if not m_price:
            continue
        m_orig = re.search(r'price_original_value">([\d,]+)<', blk)
        m_rate = re.search(r'rate_score">([\d.]+)<', blk)
        m_rev = re.search(r'rate_count">\(([\d,]+)\)', blk)
        m_img = re.search(r'gd_src="([^"]+)"', blk)
        kr_dash = "韓ダッシュ" in blk or "韓国発送" in blk
        bk = brand_kr_of(brand) or brand_kr_of(title)
        if not bk:
            if not kr_dash:
                continue          # 한국 브랜드도 아니고 한국 발송도 아니면 역직구 대상이 아니다
            bk = brand or ""
        if not bk:
            continue
        price = int(m_price.group(1).replace(",", ""))
        url = ("https://m.qoo10.jp" + m_url.group(1)) if m_url else f"https://m.qoo10.jp/gmkt.inc/Mobile/Goods/goods.aspx?goodscode={code}"
        out.append({
            "id": f"qoo10-{code}",
            "src": "qoo10",
            "brand_jp": brand,
            "brand_kr": bk,
            "name": title,
            "cat": guess_cat(title),
            "cat_jp": "",
            "jp_price": price,
            "price_text": f"{price:,}円",
            "rank": idx,
            "score": float(m_rate.group(1)) if m_rate else None,
            "reviews": int(m_rev.group(1).replace(",", "")) if m_rev else None,
            "img": html.unescape(m_img.group(1)) if m_img else "",
            "url": url,
            "ship_from": "KR" if kr_dash else "",
            "orig_price": int(m_orig.group(1).replace(",", "")) if m_orig else None,
            "list": kind,
        })
    return out


QOO10_AJAX = ("https://m.qoo10.jp/gmkt.inc/Mobile/Search/KeywordSearchAjax.aspx"
              "?search_type=SRP&page_no={page}&page_size=40&sort_type={sort}"
              "&partial=on&affiliate_group=0&disp_type=gallery&keyword={kw}")
QOO10_SORTS = {"pop": "11", "new": "2"}      # 11=Qランキング順, 2=新着順
QOO10_QUERIES = {"pop": ["韓国コスメ", "韓国化粧品", "韓国スキンケア"],
                 "new": ["韓国コスメ", "韓国化粧品"]}
QOO10_PAGES = 1


def collect_qoo10(verbose=False):
    """Qoo10 인기(Qランキング順) + 신상(新着順). 반환: (아이템, 오류 메모)

    PC 사이트(www.qoo10.jp)는 이 IP 대역을 막고(アクセス制限) 모바일(m.qoo10.jp)은 열린다.
    모바일 검색 결과 목록은 KeywordSearchAjax.aspx 로 받는다.
    """
    items, notes = [], []
    blocked = False
    for kind, sort in QOO10_SORTS.items():
        if blocked:
            break
        for q in QOO10_QUERIES[kind]:
            if blocked:
                break
            for page in range(1, QOO10_PAGES + 1):
                url = QOO10_AJAX.format(page=page, sort=sort, kw=quote(q))
                body, status = curl_get(url, QOO10_H)
                if status != 200 or not body:
                    notes.append(f"{q}/{kind}:HTTP {status}")
                    break
                if any(mk in body[:4000] for mk in QOO10_BLOCK):
                    # 잠깐 몰려서 두드리면 '접근 제한'이 들어온다 — 더 두드리지 않고 물러난다.
                    notes.append(f"{q}/{kind}:접근 제한")
                    blocked = True
                    break
                got = parse_qoo10(body, kind)
                if verbose:
                    print(f"  Qoo10 {q} {kind} p{page}: {len(got)}")
                if not got and page == 1:
                    notes.append(f"{q}/{kind}:상품 0")
                items.extend(got)
                time.sleep(4.0)
    # 같은 상품이 인기·신상 양쪽에 나오면 한 항목으로 합친다.
    merged = {}
    for it in items:
        cur = merged.get(it["id"])
        if cur is None:
            it["_lists"] = [it["list"]]
            merged[it["id"]] = it
            continue
        if it["list"] not in cur["_lists"]:
            cur["_lists"].append(it["list"])
        if (it.get("rank") or 99) < (cur.get("rank") or 99):
            cur["rank"] = it["rank"]
        if not cur.get("img") and it.get("img"):
            cur["img"] = it["img"]
    out = []
    for it in merged.values():
        lists = it.pop("_lists")
        it.pop("list", None)
        it["pop"] = "pop" in lists
        it["new"] = "new" in lists
        out.append(it)
    return out, "; ".join(notes[:2])


def parse_lips_ranking(text, label, age):
    """LIPS 랭킹 페이지의 상품 카드(ProductListArticle__item)를 상품으로 바꿔준다."""
    out = []
    blocks = re.split(r'<li class="ProductListArticle__item"', text)[1:]
    for idx, blk in enumerate(blocks, start=1):
        blk = blk.split("</ol>")[0]
        m_id = re.search(r'^\s*id="(\d+)"', blk)
        m_url = re.search(r'href="(/products/(\d+))"', blk)
        m_brand = re.search(r'productTitle-brandName">([^<]*)<', blk)
        m_name = re.search(r'productTitle-productName">([^<]*)<', blk)
        if not (m_name and m_url):
            continue
        name = clean(m_name.group(1))
        brand_jp = clean(m_brand.group(1)) if m_brand else ""
        if len(name) < 4:
            continue
        m_rank = re.search(r'rank-num">(\d+)<', blk)
        m_rate = re.search(r'ratingStar__num">([\d.]+)<', blk)
        m_rev = re.search(r'ratesCount">\(([\d,]+)\s*件\)', blk)
        m_price = re.search(r'productInfo-defDesc">([\d,]+)\s*円', blk)
        m_rel = re.search(r'最新発売日.*?productInfo-defDesc">(\d{4})/(\d{2})/(\d{2})<', blk, re.S)
        m_img = re.search(r'productImage-thumb[^>]*src="([^"]+)"', blk)
        bk = brand_kr_of(brand_jp) or brand_kr_of(name)
        if not bk:
            continue                     # 한국 브랜드가 아니면 역직구 대상이 아니다
        out.append({
            "id": f"lips-{m_url.group(2)}",
            "src": "lips",
            "brand_jp": brand_jp,
            "brand_kr": bk,
            "name": name,
            "cat": guess_cat(name),
            "cat_jp": "",
            "jp_price": int(m_price.group(1).replace(",", "")) if m_price else None,
            "price_text": f"{m_price.group(1)}円" if m_price else "",
            "rank": int(m_rank.group(1)) if m_rank else idx,
            "score": float(m_rate.group(1)) if m_rate else None,
            "reviews": int(m_rev.group(1).replace(",", "")) if m_rev else 0,
            "img": html.unescape(m_img.group(1)) if m_img else "",
            "url": "https://lipscosme.com" + html.unescape(m_url.group(1)),
            "release": f"{m_rel.group(1)}-{m_rel.group(2)}-{m_rel.group(3)}" if m_rel else None,
            "rank_age": age,
            "rank_cat": label,
        })
    return out


def collect_lips(verbose=False):
    """LIPS 韓国コスメ 랭킹(20대·30대). 최신 발매일이 가까우면 신상으로도 표시한다."""
    items, notes = [], []
    for cid, label in LIPS_RANKINGS:
        for age in LIPS_AGES:
            url = (f"https://lipscosme.com/rankings/{cid}/brand_features/3"
                   f"?ranking_age_group={age}")
            body, status = text_get(url, LIPS_H)
            if status != 200 or not body:
                notes.append(f"{label}/{age}:HTTP {status}")
                continue
            got = parse_lips_ranking(body, label, age)
            if verbose:
                print(f"  LIPS {label} {age}0대: {len(got)}")
            items.extend(got)
            time.sleep(1.0)
    cutoff = (datetime.now(KST) - timedelta(days=LIPS_NEW_DAYS)).date()
    merged = {}
    for it in items:
        cur = merged.get(it["id"])
        if cur is None:
            merged[it["id"]] = it
            continue
        if (it.get("rank") or 99) < (cur.get("rank") or 99):
            cur["rank"] = it["rank"]
        if not cur.get("release") and it.get("release"):
            cur["release"] = it["release"]
    out = []
    for it in merged.values():
        rel = it.get("release")
        is_new = False
        if rel:
            try:
                is_new = datetime.fromisoformat(rel).date() >= cutoff
            except ValueError:
                is_new = False
        it["pop"] = it.get("rank") is not None
        it["new"] = is_new
        out.append(it)
    return out, "; ".join(notes[:2])


# ---------------------------------------------------------------- ① 올리브영 Japan (명동 화장품 매장·일본 고객 베스트)
# 올리브영 글로벌몰은 배송 국가를 일본(코드 110)·통화 JPY·일본어로 바꾸면 "Top Orders"
# (일본 고객이 많이 산 순) 베스트셀러를 보여준다. 명동타운점을 비롯한 올리브영 매장은
# 일본 관광객이 가장 많이 찾는 화장품 매장이라 이 목록을 '명동 화장품 매장 일본인 판매
# 우수 아이템'으로 쓴다. 한국 사이트(oliveyoung.co.kr)는 서버 IP를 403으로 막고 매장별
# 판매순위를 공개하지 않는다. 올리브영 글로벌몰의 일본 배송 표시 가격(USD 가격을 페이지의
# 환율로 엔 환산)을 일본 판매가(jp_price)로 쓴다.
OY_BASE = "https://global.oliveyoung.com"
OY_BEST_URL = OY_BASE + "/display/page/best-seller"
OY_ORDER_URL = OY_BASE + "/display/product/best-seller/order-best"
OY_CDN = "https://cdn-image.oliveyoung.com/"
OY_JP_DLV = "110"            # 배송 국가 코드: JAPAN
OY_FOREIGN_BRANDS = {"ジオーディナリー", "ユーセリン", "the ordinary", "eucerin"}   # 올리브영 목록에 섞여 오는 비한국 브랜드
# 한국 브랜드명 → Qoo10 Japan 검색에서 브랜드를 찾을 때 쓰는 일본어·영어 표기
JP_BRAND_ALIASES = {
    "오히어": ["ohir"], "구달": ["グーダル", "goodal"], "쏘내추럴": ["ソーナチュラル", "so natural"],
    "로지킴": ["losy kim"], "투에이엔": ["2an"], "바이오힐보": ["バイオヒールボ", "bioheal boh", "bioheal"],
    "피카소": ["picasso", "ピカソ"], "비비랩": ["ビービーラボ", "bb lab"], "오브먼트": ["ovment"],
    "코스노리": ["cosnori", "コスノリ"], "올리오": ["ollio"], "오아드": ["oiad"],
    "센텔리안24": ["センテリアン24", "centellian24"], "코링코": ["coringco"], "지노마스터": ["gyno master"],
    "릴리바이레드": ["リリーバイレッド", "lilybyred"], "넘버즈인": ["ナンバーズイン", "numbuzin"],
    "뮤드": ["mude"], "밀크터치": ["milktouch"], "에이프릴스킨": ["エイプリルスキン", "aprilskin"],
    "비욘드": ["ビヨンド", "beyond"], "비플레인": ["ビープレーン", "beplain"], "바이오던스": ["biodance"],
    "아렌시아": ["arencia"], "가히": ["kahi", "カヒ"], "프레시안": ["freshian"], "리쥬덱스": ["rejudex"],
    "아헤브": ["aheb"], "컬러그램": ["カラーグラム", "colorgram"], "휩드": ["whipped"],
    "아로마티카": ["アロマティカ", "aromatica"], "메디힐": ["メディヒール", "mediheal"],
    "아누아": ["アヌア", "anua"], "토리든": ["トリデン", "torriden"], "홀리카홀리카": ["ホリカホリカ", "holika"],
    "메디큐브": ["メディキューブ", "medicube", "age-r", "エージーアール"], "스킨푸드": ["スキンフード", "skinfood"],
    "달바": ["ダルバ", "d'alba"], "웨이크메이크": ["ウェイクメイク", "wakemake"], "셀리맥스": ["セリマックス", "celimax"],
    "라운드랩": ["ラウンドラボ", "round lab"], "스킨1004": ["スキン1004", "skin1004"], "롬앤": ["ロムアンド", "rom&nd", "romand"],
    "클리오": ["クリオ", "clio"], "연작": ["ヨンジャク", "yunjac"], "정샘물": ["ジョンセンムル", "jungsaemmool"],
    "헤라": ["ヘラ", "hera"], "리쥬란": ["リジュラン", "rejuran"], "일리윤": ["イリユン", "illiyoon"],
    "락토핏": ["ラクトフィット", "lactofit"], "에뛰드": ["エチュード", "etude"], "코스알엑스": ["コスアールエックス", "cosrx"],
    "페리페라": ["ペリペラ", "peripera"], "닥터엘시아": ["ドクターエルシア", "dr.althea", "dr. althea"],
    "설화수": ["ソルファス", "sulwhasoo"], "에스트라": ["aestura", "エストラ"], "바닐라코": ["バニラコ", "banila co"],
    "논픽션": ["ノンフィクション", "nonfiction"], "SW19": ["sw19"], "더샘": ["ザ・セム", "ザセム", "the saem"],
    "LG프라엘": ["lgプラエル", "プラエル", "lg pral", "lg pra.l"], "아르즈틴": ["エルツティン", "arztin"],
    "듀이셀": ["デュイセル", "dewycel"],
}
OY_EXTRA_CATS = [
    ("픽서·미스트", ("フィクサー", "セッティング", "ミスト")),
    ("클렌저", ("クレンザー", "フォーム", "洗顔")),
    ("클렌징", ("クレンジング",)),
    ("토너·스킨", ("パッド", "トナー")),
    ("세럼·앰플", ("ブースター", "エフェクター", "エマルジョン", "レチナール", "アンプル", "美容液", "セラム")),
    ("로션·에멀전", ("ローション",)),
    ("아이브로우", ("ブロウ", "アイブロウ")),
    ("마스카라", ("アイラッシュ", "カーリング")),
    ("립", ("グレーズ", "グロス", "リップ", "ティント", "バーム")),
    ("메이크업 소품", ("ブラシ", "スパチュラ", "퍼프")),
    ("바디케어", ("ボディ", "フェミニン", "ハンドクリーム")),
    ("선케어", ("サンスクリーン", "サンクリーム")),
    ("이너뷰티", ("乳酸菌", "グルタチオン", "コラーゲン", "ラクトフィット", "lactofit", "サプリ")),
]


def oy_jp_cat(name):
    """올리브영 상품명의 카테고리 — 기존 guess_cat 가 못 잡는 유형만 보완하고, 화장품이 아니면 '기타'."""
    low = (name or "").lower()
    # 브러시·스파출라·퍼프는 이름에 ファンデ 등이 섞여도 먼저 소품으로 본다(브러시가 파운데이션으로 잡히지 않게).
    if any(k in low for k in ("ブラシ", "スパチュラ", "퍼프")):
        return "메이크업 소품"
    if any(k in low for k in ("アイラッシュ", "つけまつげ", "カーリングスティック")):
        return "마스카라"
    cat = guess_cat(name)
    if cat != "기타":
        return cat
    for cat2, keys in OY_EXTRA_CATS:
        if any(k.lower() in low for k in keys):
            return cat2
    return "기타"


def collect_oyjp(verbose=False):
    """① 올리브영 글로벌몰 일본 배송 'Top Orders' 베스트셀러. 반환: (상품, 비고)"""
    notes = []
    s = requests.Session()
    H = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
         "Accept-Language": "ja-JP,ja;q=0.9,en;q=0.8"}
    try:
        r = s.get(OY_BEST_URL, headers=H, timeout=20)
        if r.status_code != 200:
            return [], f"페이지 HTTP {r.status_code}"
        for k, v in (("dlvCntry", OY_JP_DLV), ("currency", "JPY"), ("lang", "jp"), ("curLang", "jp")):
            s.cookies.set(k, v, domain="global.oliveyoung.com", path="/")
        r = s.get(OY_BEST_URL, headers=H, timeout=20)
        if r.status_code != 200:
            return [], f"페이지(일본) HTTP {r.status_code}"
        text = r.text
        head = text[:4000]
        if "Access restricted" in head or "Access Denied" in head:
            return [], "접근 제한"
        vals = {}
        for hid in ("acesCntryCode", "previewDate", "encKey", "encText", "accParam",
                    "dispPageTypeCode", "langCode", "dispPageNo", "mrgnCntry", "dlvCntryCode"):
            m = re.search(r'<input[^>]*id="%s"[^>]*value="([^"]*)"' % hid, text)
            vals[hid] = m.group(1) if m else ""
        m = re.search(r"var curAmt = '([\d.]+)'", text)
        cur_amt = float(m.group(1)) if m else 146.0
        m = re.search(r"var curRate = '([\d.]+)'", text)
        cur_rate = float(m.group(1)) if m else 1.0
        usd_jpy = (cur_amt / cur_rate) if cur_rate else 146.0
        params = {"ctgrNo": "", "acesCntryCode": vals["acesCntryCode"], "previewDate": vals["previewDate"],
                  "encKey": vals["encKey"], "encText": vals["encText"], "accParam": vals["accParam"],
                  "dispPageTypeCode": vals["dispPageTypeCode"], "langCode": vals["langCode"],
                  "dispPageNo": vals["dispPageNo"], "mrgnCntryCode": vals["mrgnCntry"],
                  "dlvCntryCode": vals["dlvCntryCode"], "isGlobal": "false", "showSoldoutProduct": "true"}
        H2 = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
              "Accept-Language": "ja-JP,ja;q=0.9", "Referer": OY_BEST_URL, "X-Requested-With": "XMLHttpRequest"}
        rr = s.get(OY_ORDER_URL, headers=H2, params=params, timeout=25)
        if rr.status_code != 200:
            return [], f"API HTTP {rr.status_code}"
        try:
            rows = rr.json()
        except Exception:  # noqa: BLE001
            return [], "API 해석 실패"
        if not isinstance(rows, list):
            return [], "API 형식 다름"
        out, skipped = [], 0
        for idx, x in enumerate(rows, start=1):
            try:
                usd = float(x.get("saleAmt") or 0)
            except (TypeError, ValueError):
                continue
            if usd <= 0:
                continue
            name = clean(x.get("prdtName") or "")
            if len(name) < 4:
                continue
            cat = oy_jp_cat(name)
            if cat == "기타":
                skipped += 1          # 식품·치약·패치 등 화장품이 아닌 것
                continue
            jp_price = int(round(usd * usd_jpy))
            if brand_jp := clean(x.get("brandName") or ""):
                if brand_jp.lower() in OY_FOREIGN_BRANDS:
                    skipped += 1      # 한국 브랜드가 아닌 것 (역직구 대상 아님)
                    continue
            img = ""
            if x.get("imagePath"):
                img = OY_CDN + str(x.get("imagePath")).lstrip("/") + "?RS=500x500&AR=0&SF=webp&QT=80"
            brand_jp = clean(x.get("brandName") or "")
            brand_kr = brand_kr_of(brand_jp) or (x.get("korBrandName") or "").strip()
            score = x.get("avgScore")
            it = {
                "id": "oyjp-" + str(x.get("prdtNo")), "src": "oyjp",
                "brand_jp": brand_jp, "brand_kr": brand_kr,
                "name": name, "kr_hint": clean(x.get("korPrdtName") or ""),
                "cat": cat, "jp_price": None, "oy_jpy": jp_price, "price_text": f"${usd:.2f} ≈ ¥{jp_price:,}",
                "rank": idx, "score": float(score) if score else None,
                "reviews": int(x.get("reviewCnt") or 0),
                "img": img, "url": f"{OY_BASE}/product/detail?prdtNo={x.get('prdtNo')}",
                "pop": True, "new": False,
            }
            if str(x.get("soldOutYn") or "").upper() == "Y":
                it["jp_soldout"] = True
            out.append(it)
        if verbose:
            print(f"  올리브영 Japan TopOrders: {len(rows)}개 중 화장품 {len(out)}개(비화장품 {skipped}개 제외) · USD→JPY {usd_jpy:.1f}")
        return out, "; ".join(notes[:2])
    except Exception as exc:  # noqa: BLE001
        return [], type(exc).__name__


# ---------------------------------------------------------------- ② 한국 면세점 Japan 베스트셀러
# 롯데면세점(jpn.lottedfs.com)·신라면세점(www.shilladfs.com/estore/kr/ja)의 일본어 사이트가
# 공개하는 베스트셀러 순위를 읽는다. 한국 브랜드만 남긴다(역직구 대상). 순위표에 가격은 면세점
# 달러(≈엔) 가격만 있어 일본 판매가(jp_price)는 Qoo10 Japan 검색에서 같은 상품·용량의 가격을 찾아 쓴다.
LOTTE_MAIN = "https://jpn.lottedfs.com/kr/shopmain/rankingTrending/main"
LOTTE_AJAX = "https://jpn.lottedfs.com/kr/shopmain/rankingTrending/getPrdBestPageListAjax"
LOTTE_CATS = [("10031762", "スキンケア", "스킨케어"), ("10031768", "メイクアップ", "메이크업"),
              ("10031774", "香水/ボディ/ヘア", "향수·바디·헤어"), ("10079709", "ビューティーデバイス", "뷰티 디바이스")]
LOTTE_PAGE_CNT = 60
SHILLA_BEST = "https://www.shilladfs.com/estore/kr/ja/e/bestshop?type={}&mc={}"
SHILLA_TABS = [("selling", 1, "판매베스트"), ("interest", 2, "찜베스트"), ("review", 3, "리뷰베스트")]

# 면세점 일본어 표기(브랜드) → 한국 브랜드명. 여기 없으면 brand_kr_of 로 보완한다.
DUTY_BRAND_KR = {
    "ヘラ": "헤라", "hera": "헤라", "ノンフィクション": "논픽션", "nonfiction": "논픽션",
    "aestura": "에스트라", "エストラ": "에스트라", "リジュラン": "리쥬란", "rejuran": "리쥬란",
    "lgプラエル": "LG프라엘", "lg pral": "LG프라엘", "プラエル": "LG프라엘", "lg pra.l": "LG프라엘",
    "ヨンジャク": "연작", "yunjac": "연작", "エルツティン": "아르즈틴", "arztin": "아르즈틴",
    "メディヒール": "메디힐", "mediheal": "메디힐", "ジョンセンムル": "정샘물", "jungsaemmool": "정샘물",
    "デュイセル": "듀이셀", "dewycel": "듀이셀", "ザ・セム": "더샘", "the saem": "더샘", "ザセム": "더샘",
    "sw19": "SW19", "ソルファス": "설화수", "sulwhasoo": "설화수", "バニラコ": "바닐라코", "banila co": "바닐라코",
    "メディキューブ": "메디큐브", "medicube": "메디큐브", "スキンフード": "스킨푸드", "skinfood": "스킨푸드",
    "ホリカホリカ": "홀리카홀리카", "holika holika": "홀리카홀리카", "ダルバ": "달바", "d'alba": "달바",
    "ウェイクメイク": "웨이크메이크", "wakemake": "웨이크메이크", "ラウンドラボ": "라운드랩", "round lab": "라운드랩",
    "トリデン": "토리든", "torriden": "토리든", "アヌア": "아누아", "anua": "아누아",
    "セリマックス": "셀리맥스", "celimax": "셀리맥스", "スキン1004": "스킨1004", "skin1004": "스킨1004",
    "クリオ": "클리오", "clio": "클리오", "エチュード": "에뛰드", "etude": "에뛰드",
    "イニスフリー": "이니스프리", "innisfree": "이니스프리", "ラネージュ": "라네즈", "laneige": "라네즈",
}


def duty_brand_kr(brand, name=""):
    txt = f"{brand} {name}".lower()
    for k, v in DUTY_BRAND_KR.items():
        if k.lower() in txt:
            return v
    return brand_kr_of(brand) or brand_kr_of(name)


JP_GENERIC_TOKENS = {"アワード", "企画", "単品", "限定", "免税", "エディション", "モデル", "カラー", "サイズ",
                     "本体", "正規品", "公式", "新商品", "リニューアル", "ギフト", "デラックス", "new", "ニュー"}
DF_SIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|mL|ML|L|g|G|kg|枚|包|本|個|pcs|PCS)")
DF_UNIT_GROUP = {"ml": "ml", "l": "ml", "g": "g", "kg": "g", "枚": "sheet", "包": "pack",
                 "本": "piece", "個": "piece", "pcs": "piece"}


def _df_sizes(text):
    out = set()
    for m in DF_SIZE_RE.finditer(text or ""):
        num, unit = float(m.group(1)), m.group(2).lower()
        grp = DF_UNIT_GROUP.get(unit)
        if not grp:
            continue
        if unit == "l":
            num *= 1000
        elif unit == "kg":
            num *= 1000
        out.add((grp, num))
    return out


def _df_size_ok(target, cand):
    ts, cs = _df_sizes(target), _df_sizes(cand)
    if not ts or not cs:
        return True
    return any(t == c and abs(v - w) < 0.01 for t, v in ts for c, w in cs)


def _df_tokens(text):
    s = re.sub(r"[★☆]", " ", text or "")
    s = re.sub(r"[\[\]【】()（）/]", " ", s)
    out = []
    for w in re.split(r"\s+", s):
        w = w.strip("・,.- ")
        if len(w) < 2 or re.fullmatch(r"[\d.,%]+", w):
            continue
        if re.match(r"^[\d.,]+(ml|g|kg|cm|枚|個|包|種|色|本)", w, re.I) and len(w) <= 6:
            continue
        if w in JP_GENERIC_TOKENS or w.lower() in JP_GENERIC_TOKENS:
            continue
        if w not in out:
            out.append(w)
    return out


def _qoo10_raw(body):
    """Qoo10 모바일 검색 HTML → [{name, price, brand}] (브랜드 인식과 무관하게 모든 카드)."""
    out = []
    for m in re.finditer(r'<li data_gd_no="(\d+)"(.*?)</li>', body, re.S):
        blk = m.group(2)
        mt = re.search(r'list_v2_title">([^<]*)<', blk)
        mp = re.search(r'price_final_value">([\d,]+)<', blk)
        mb = re.search(r'common_ui_seller_brand[^"]*">([^<]*)<', blk)
        if not (mt and mp):
            continue
        try:
            price = int(mp.group(1).replace(",", ""))
        except ValueError:
            continue
        out.append({"name": clean(mt.group(1)), "price": price,
                    "brand": clean(mb.group(1)) if mb else ""})
    return out


def qoo10_price_lookup(name, brand_jp, brand_kr=""):
    """Qoo10 Japan 검색에서 같은 상품·용량을 찾아 (가격, 상품명) 을 돌려준다. 못 찾으면 None.

    브랜드가 맞고, 용량(ml·g·枚)이 겹치고, 이름 낱말이 가장 많이 겹치는 후보를 고른다.
    같은 점수 후보가 여럿이면 가격 중앙값을 쓴다(번들·오기 한 건이 대표값을 흔들지 않게).
    """
    bk = brand_kr or duty_brand_kr(brand_jp, name) or ""
    aliases = {k.lower() for k, v in DUTY_BRAND_KR.items() if v == bk}
    aliases.update(a.lower() for a in JP_BRAND_ALIASES.get(bk, ()))
    if brand_jp:
        aliases.add(brand_jp.lower())
    if not aliases:
        return None
    aliases = sorted(aliases, key=len, reverse=True)
    toks = [t for t in _df_tokens(name) if not any(t.lower() in a or a in t.lower() for a in aliases)]
    queries = []
    if toks:
        queries.append((brand_jp + " " + " ".join(toks[:2])).strip())
        if len(toks) > 1:
            queries.append((brand_jp + " " + toks[0]).strip())
    queries.append(brand_jp.strip())
    seen_q = set()
    for q in [x for x in queries if x and x not in seen_q][:3]:
        seen_q.add(q)
        url = QOO10_AJAX.format(page=1, sort="11", kw=quote(q))
        body, status = curl_get(url, QOO10_H)
        if status != 200 or not body:
            continue
        pool = []
        for c in _qoo10_raw(body):
            txt = (c["name"] + " " + c["brand"]).lower()
            if not any(a in txt for a in aliases):
                continue
            if not _df_size_ok(name, c["name"]):
                continue
            score = sum(1 for t in toks if t.lower() in c["name"].lower())
            if toks and score < min(2, len(toks)):
                continue
            pool.append((score, c))
        if not pool:
            time.sleep(0.5)
            continue
        best = max(s for s, _ in pool)
        top = [c for s, c in pool if s == best and c["price"] >= 100]
        if not top:
            continue
        mids = sorted(c["price"] for c in top)
        med = mids[len(mids) // 2]
        core = [c for c in top if med * 0.4 <= c["price"] <= med * 2.5] or top
        core.sort(key=lambda c: c["price"])
        pick = core[len(core) // 2]
        return int(pick["price"]), pick["name"]
    return None


def _parse_lotte_bestseller(text):
    out = []
    for blk in re.split(r"<li>", text)[1:]:
        m_prd = re.search(r'class="prdNoHidden" value="(\d+)"', blk)
        m_name = re.search(r'<span class="name">(.*?)</span>', blk, re.S)
        if not (m_prd and m_name):
            continue
        m_brand = re.search(r'<span class="brand">\s*<i[^>]*>(.*?)</i>', blk, re.S)
        m_rank = re.search(r'class="unit_no">(\d+)<', blk)
        m_p2 = re.search(r'<strong class="price02">(.*?)</strong>', blk, re.S)
        m_p3 = re.search(r'<span class="price03">(.*?)</span>', blk, re.S)
        m_rev = re.search(r'<span class="total">\(([\d,]+)\)', blk)
        m_img = re.search(r'<img class="Layzimg"[^>]*src="([^"]+)"', blk)
        brand = clean(m_brand.group(1)) if m_brand else ""
        name = clean(m_name.group(1))
        bk = duty_brand_kr(brand, name)
        if not bk:
            continue
        out.append({
            "id": "lotte-" + m_prd.group(1), "src": "dutyfree", "shop": "롯데면세점",
            "brand_jp": brand, "brand_kr": bk, "name": name, "cat": guess_cat(name),
            "rank": int(m_rank.group(1)) if m_rank else None,
            "reviews": int(m_rev.group(1).replace(",", "")) if m_rev else None,
            "img": m_img.group(1) if m_img else "",
            "price_text": f"{clean(m_p2.group(1)) if m_p2 else ''} ({clean(m_p3.group(1)) if m_p3 else ''})".strip(),
            "url": "https://jpn.lottedfs.com/kr/product/productDetail?prdNo=" + m_prd.group(1),
        })
    return out


def _parse_shilla_bestseller(text, label):
    out = []
    for m in re.finditer(r'<li>\s*<a href="/estore/kr/ja/p/(\d+)"[^>]*>(.*?)</a>', text, re.S):
        code, blk = m.group(1), m.group(2)
        m_brand = re.search(r'<li class="tit">(.*?)</li>', blk, re.S)
        m_name = re.search(r'<li class="tit">.*?</li>\s*<li>(.*?)</li>', blk, re.S)
        if not (m_brand and m_name):
            continue
        m_rank = re.search(r'<span class="number[^"]*">(\d+)<', blk)
        m_sale = re.search(r'<em class="sale">(.*?)</em>', blk, re.S) or re.search(r'<span class="regular">(.*?)</span>', blk, re.S)
        m_won = re.search(r'<li class="won">\((.*?)\)</li>', blk, re.S)
        m_img = re.search(r'data-original="([^"]+)"', blk)
        brand = clean(m_brand.group(1))
        name = clean(m_name.group(1))
        bk = duty_brand_kr(brand, name)
        if not bk:
            continue
        out.append({
            "id": "shilla-" + code, "src": "dutyfree", "shop": "신라면세점",
            "brand_jp": brand.split("/")[0].strip(), "brand_kr": bk, "name": name, "cat": guess_cat(name),
            "rank": int(m_rank.group(1)) if m_rank else None, "rank_cat": label, "reviews": None,
            "img": m_img.group(1) if m_img else "",
            "price_text": f"{clean(m_sale.group(1)) if m_sale else ''} ({clean(m_won.group(1)) if m_won else ''})".strip(),
            "url": "https://www.shilladfs.com/estore/kr/ja/p/" + code,
        })
    return out


def collect_dutyfree(verbose=False):
    """② 롯데·신라면세점 일본어 사이트 베스트셀러(한국 브랜드만) → (상품, 비고)."""
    notes, items = [], []
    # --- 롯데면세점 (일본어 사이트) 베스트셀러
    try:
        s = requests.Session()
        s.get(LOTTE_MAIN, headers=JP_H, timeout=25)
        hj = dict(JP_H)
        hj.update({"Content-Type": "application/json", "Referer": LOTTE_MAIN, "X-Requested-With": "XMLHttpRequest"})
        for code, cjp, cko in LOTTE_CATS:
            body = {"srchSctNo": [code], "srchCnt": LOTTE_PAGE_CNT,
                    "pagingInfo": {"cntPerPage": LOTTE_PAGE_CNT, "curPageNo": 1},
                    "returnUrl": "shopMain/rankingTrending/fragments/commonPrdArea"}
            try:
                rr = s.post(LOTTE_AJAX, headers=hj, data=json.dumps(body), timeout=25)
            except Exception as exc:  # noqa: BLE001
                notes.append(f"롯데 {cko}:{type(exc).__name__}")
                continue
            if rr.status_code != 200 or "<li>" not in rr.text:
                notes.append(f"롯데 {cko}:HTTP {rr.status_code}")
                continue
            got = _parse_lotte_bestseller(rr.text)
            if verbose:
                print(f"  롯데면세점 {cjp}: {LOTTE_PAGE_CNT}개 중 한국 브랜드 {len(got)}개")
            items.extend(got)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"롯데:{type(exc).__name__}")
    # --- 신라면세점 (일본어 사이트) 베스트셀러
    try:
        for tp, mc, label in SHILLA_TABS:
            try:
                rr = requests.get(SHILLA_BEST.format(tp, mc), headers=JP_H, timeout=25)
            except Exception as exc:  # noqa: BLE001
                notes.append(f"신라 {label}:{type(exc).__name__}")
                continue
            if rr.status_code != 200:
                notes.append(f"신라 {label}:HTTP {rr.status_code}")
                continue
            got = _parse_shilla_bestseller(rr.text, label)
            if verbose:
                print(f"  신라면세점 {label}: 한국 브랜드 {len(got)}개")
            items.extend(got)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"신라:{type(exc).__name__}")
    # 같은 상품이 여러 카테고리·탭에 나오면 한 번만
    seen = {}
    for it in items:
        if it["id"] not in seen:
            seen[it["id"]] = it
    out = list(seen.values())
    for i, it in enumerate(out, start=1):
        it["rank"] = i
    # 일본 판매가 — Qoo10 Japan 검색으로 같은 상품·용량 가격을 찾는다(enrich_jp_prices 에서 채운다).
    for it in out:
        it.pop("jp_price", None)
    return out, "; ".join(notes[:2])


def enrich_jp_prices(items, budget_s=170, verbose=False):
    """새 수집원(올리브영 Japan·면세점) 상품의 일본 판매가를 Qoo10 Japan 검색으로 찾아 채운다.

    못 찾은 상품은 뺀다(미확인 상품 숨김 규칙). 시간 예산을 넘기면 남은 상품도 뺀다.
    """
    filled, out = 0, []
    t0 = time.time()
    for it in items:
        got = None
        if time.time() - t0 <= budget_s:
            try:
                got = qoo10_price_lookup(it["name"], it.get("brand_jp") or "", it.get("brand_kr") or "")
            except Exception:  # noqa: BLE001
                got = None
            if got:
                it["jp_price"] = got[0]
                it["jp_match"] = got[1][:80]
                filled += 1
            time.sleep(0.35)
        if it.get("jp_price"):
            it["pop"] = True
            it["new"] = False
            out.append(it)
    if verbose:
        print(f"  Qoo10 Japan 일본 판매가 매칭: {filled}/{len(items)}개 (못 찾은 {len(items) - len(out)}개 제외)")
    return out, filled, len(items) - len(out)


# ---------------------------------------------------------------- 일본 현지 버즈
# Yahoo! JAPAN 실시간 검색(야후가 색인한 X 게시물) · Google Japan 자동완성 · Google Trends Japan
# · Yahoo! JAPAN 웹 검색을 3시간마다 읽어 상품마다 '현지 화제성'을 점수로 남긴다.
#
#   * X(트위터)는 x.com·api.x.com 모두 로그인이 필요해 직접 못 읽는다 → 야후 실시간 검색이 그 역할을 한다.
#     (응답의 totalResultsAvailable = 그 검색어가 들어간 최근 게시물 수, entry = 본문·좋아요·시각)
#   * 인스타그램은 해시태그·탐색 페이지가 로그인 월이라 게시물을 못 읽는다 → 야후 검색으로 본
#     브랜드별 instagram.com 페이지 수를 대신 세고, 직접 수집이 아님을 sources 에 남긴다.
#   * Yahoo!ショッピング 랭킹/검색(/ranking/, /search)은 데이터센터 IP에 HTTP 500을 준다 → 시도만 하고 ok=false 로 남긴다.
#   * Google 검색 결과 페이지는 JS만 오고 결과가 없다 → 자동완성·트렌드 RSS만 쓴다.
BUZZ_H = {"User-Agent": UA, "Accept-Language": "ja-JP,ja;q=0.9"}
YAHOO_RT = "https://search.yahoo.co.jp/realtime/api/v1/pagination"
GOOGLE_SUG = "https://suggestqueries.google.com/complete/search"
GOOGLE_TRENDS = "https://trends.google.co.jp/trending/rss"
YAHOO_WEB = "https://search.yahoo.co.jp/search"
BUZZ_MARKET = ["韓国コスメ", "韓国コスメ バズり", "インスタ 韓国コスメ"]
YAHOO_WEB_QUERIES = ["韓国コスメ 人気", "韓国コスメ ランキング"]
BUZZ_GAP = 0.35         # 실시간 검색 요청 간격(초)
BUZZ_MAX = 110          # 실행당 실시간 검색 호출 상한 (건당 약 0.9초 · 20분 제한 안에서)
INSTA_BRANDS = 4        # 인스타그램 색인을 확인할 브랜드 수(야후 검색 1회씩 · 429 방지 위해 적게)
WEB_GAP = 4.5           # search.yahoo.co.jp/search 요청 간격(초) — 짧으면 429가 떨어진다
# 카테고리 → 이름에 유형 낱말이 없을 때 쓰는 일본어 유형어
CAT_JP = {"마스크팩": "マスク", "세럼·앰플": "美容液", "토너·스킨": "化粧水", "크림": "クリーム",
          "로션·에멀전": "乳液", "선케어": "日焼け止め", "클렌저": "洗顔", "클렌징": "クレンジング",
          "립": "リップ", "립·글로스": "リップ", "치크": "チーク", "아이섀도": "シャドウ",
          "마스카라": "マスカラ", "아이라이너": "ライナー", "파운데이션": "ファンデ",
          "쿠션": "クッション", "픽서·미스트": "ミスト", "헤어": "シャンプー",
          "헤어 트리트먼트": "トリートメント", "바디케어": "ボディ", "이너뷰티": "サプリ",
          "아이크림": "アイクリーム", "메이크업베이스": "下地", "기타": ""}

# 한국어 브랜드명 → 일본어 표기 (실시간 검색·자동완성에 실제로 쓰이는 이름)
BRAND_JP = {}
for _jp, _kr in BRANDS:
    BRAND_JP.setdefault(_kr, _jp)
for _jp, _kr in BRAND_KEYS.items():
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", _jp):
        BRAND_JP.setdefault(_kr, _jp)


def jp_brand_of(it):
    """상품의 일본어 브랜드 표기 — 한국어 브랜드명이 대응표에 있으면 그쪽을 쓴다."""
    kr = it.get("brand_kr") or ""
    if kr in BRAND_JP:
        return BRAND_JP[kr]
    bj = (it.get("brand_jp") or "").strip()
    return re.sub(r"\s*[（(][^)）]*[)）]", "", bj).strip()


def jp_type_of(it):
    """상품명에서 찾은 일본어 유형어(セラム·リップ 등). 없으면 카테고리 대표어."""
    name = it.get("name") or ""
    for jp, _kr in TYPE_KR:
        if jp and len(jp) > 1 and jp in name:
            return jp
    return CAT_JP.get(it.get("cat") or "", "")


GENERIC_JP = {"セット", "ギフト", "サンプル", "ミニ", "限定", "新作", "公式", "正規品",
              "韓国", "日本", "国内", "送料無料", "ポイント", "セール", "クーポン",
              "お試し", "大容量", "企画", "特別", "モデル", "カラー", "サイズ",
              "本体", "単品", "무료", "数量限定", "在庫"}


def jp_line_of(it):
    """상품명에서 그 제품만 가리키는 고유어(라인명)를 고른다 — 브랜드·유형어·수식어는 뺀다.

    예: "[CLIO] クリオ キルカバーファンウェアクッション" → "キルカバーファンウェア"
    같은 브랜드라도 제품마다 다른 말로 검색되므로 검색 수요를 상품 단위로 가른다.
    """
    name = it.get("name") or ""
    brand = jp_brand_of(it) or ""
    typ = jp_type_of(it) or ""
    best = ""
    for raw in re.findall(r"[ァ-ヴー][ァ-ヴー一-龥ー・]+", name):
        tok = raw
        if typ and typ in tok and len(tok) > len(typ):
            tok = tok.replace(typ, "")
        tok = tok.strip("・ー")
        if brand:
            tok = tok.replace(brand, "").strip("・ー")
        if len(tok) < 3 or tok == typ or (brand and tok in brand) or (typ and tok in typ):
            continue
        if tok in GENERIC_JP:
            continue
        if len(tok) > len(best):
            best = tok
    return best


def buzz_query(it):
    """실시간 검색에 넣을 검색어 — (브랜드+제품 고유어, 브랜드만).

    제품 고유어가 없으면 브랜드+유형어, 그것도 없으면 브랜드만 쓴다.
    """
    brand = jp_brand_of(it)
    if not brand:
        return "", ""
    line = jp_line_of(it)
    if line:
        return f"{brand} {line}", brand
    typ = jp_type_of(it)
    return (f"{brand} {typ}".strip() if typ else brand), brand


def yahoo_realtime(q, timeout=20):
    """야후 실시간 검색 1회 → (게시물 수, 게시물 목록, 오류)."""
    try:
        r = requests.get(YAHOO_RT, headers=BUZZ_H, params={"p": q}, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return None, [], type(exc).__name__
    if r.status_code != 200:
        return None, [], f"HTTP {r.status_code}"
    try:
        tl = r.json()["timeline"]
        return int(tl["head"].get("totalResultsAvailable") or 0), tl.get("entry") or [], ""
    except Exception:  # noqa: BLE001
        return None, [], "해석 실패"


def collect_yahoo_realtime(queries, gap=BUZZ_GAP, verbose=False):
    """검색어 목록을 차례로 조회한다. 연속 4회 실패하면 이번 실행에서는 접는다."""
    got, errors = {}, []
    for q in queries:
        n, entries, err = yahoo_realtime(q)
        if n is None:
            errors.append(f"{q}:{err}")
            if len(errors) >= 4:
                break
        else:
            got[q] = {"n": n, "e": entries}
        if verbose:
            print(f"  야후 실시간 {q}: " + (str(n) if n is not None else err))
        time.sleep(gap)
    return got, "; ".join(errors[:2])


def google_suggest(q, timeout=15):
    """Google Japan 자동완성 — 일본인이 실제로 많이 치는 검색어가 순서대로 온다."""
    try:
        r = requests.get(GOOGLE_SUG, headers=BUZZ_H, timeout=timeout,
                         params={"client": "firefox", "hl": "ja", "gl": "jp", "q": q})
    except Exception as exc:  # noqa: BLE001
        return None, type(exc).__name__
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    try:
        return [str(s) for s in (r.json()[1] or [])], ""
    except Exception:  # noqa: BLE001
        return None, "해석 실패"


def collect_google_suggest(seeds, gap=0.4, verbose=False):
    got, errors = {}, []
    for q in seeds:
        sug, err = google_suggest(q)
        if sug is None:
            errors.append(f"{q}:{err}")
            if len(errors) >= 4:
                break
        else:
            got[q] = sug
        if verbose:
            print(f"  Google 자동완성 {q}: {len(got.get(q) or [])}개" + ("" if sug is not None else f" ({err})"))
        time.sleep(gap)
    return got, "; ".join(errors[:2])


def collect_google_trends(timeout=20):
    """Google Trends Japan 급상승 검색어(RSS)."""
    try:
        r = requests.get(GOOGLE_TRENDS, headers=BUZZ_H, params={"geo": "JP"}, timeout=timeout)
    except Exception as exc:  # noqa: BLE001
        return [], type(exc).__name__
    if r.status_code != 200:
        return [], f"HTTP {r.status_code}"
    out = []
    for blk in re.findall(r"<item>(.*?)</item>", r.text, re.S):
        m = re.search(r"<title>(.*?)</title>", blk, re.S)
        if m:
            out.append(html.unescape(m.group(1)).strip())
    return out[:20], ""


def collect_yahoo_web(queries, gap=WEB_GAP):
    """Yahoo! JAPAN 웹 검색 결과 제목 — 인기 기사에 어떤 브랜드가 오르는지 교차 확인."""
    titles, errors = [], []
    for q in queries:
        r = http_get(YAHOO_WEB, BUZZ_H, params={"p": q}, tries=1, timeout=20)
        if r is None:
            errors.append(q)
            continue
        for m in re.finditer(r"<h3[^>]*>(.*?)</h3>", r.text, re.S):
            title = clean(re.sub(r"<[^>]+>", "", m.group(1)))
            if title:
                titles.append(title)
        time.sleep(gap)
    return titles, ("; ".join(errors) if errors else "")


def suggest_strength(suggestions, typ):
    """자동완성 안에서 그 유형어가 몇 번째로 나오는지 → 0~1 (앞일수록 인기)."""
    if not suggestions or not typ:
        return 0.0
    for i, s in enumerate(suggestions):
        if typ in s:
            return max(0.0, 1.0 - i / 10.0)
    return 0.0


def suggest_demand(suggestions, query):
    """그 검색어 자체를 일본 포털이 자동완성으로 돌려주는가 → 0~1 (검색 수요).

    구글 재팬이 아무것도 못 돌려주면 "아무도 그렇게 검색하지 않는다"는 뜻이고,
    검색어 그대로나 확장 검색어를 돌려주면 그 말로 찾는 사람이 있다는 뜻이다.
    """
    if not suggestions or not query:
        return 0.0
    best = 0.0
    for i, s in enumerate(suggestions):
        s = (s or "").strip()
        if not s:
            continue
        if s == query:
            return 1.0
        if query in s:
            best = max(best, max(0.5, 0.9 - min(i, 8) * 0.05))
    return best or 0.6


def buzz_score(x=0, likes=0, sug=0.0, insta=0.0, trend=0, web=0):
    """현지 화제성 0~100 — X 게시물 수·좋아요, Google 자동완성, 인스타그램 색인 순위, 트렌드·기사.

    insta는 브랜드별 색인 수를 이번 실행에서 줄 세운 0~1 값(절대 수치가 들쭉날쭉해 순위로 쓴다).
    """
    s = 45.0 * min(1.0, math.log1p(max(x, 0)) / math.log1p(300))
    s += 20.0 * min(1.0, math.log1p(max(likes, 0)) / math.log1p(2000))
    s += 15.0 * max(0.0, min(1.0, sug))
    s += 10.0 * max(0.0, min(1.0, insta))
    s += 5.0 if trend else 0.0
    s += 5.0 * min(1.0, max(web, 0) / 2.0)
    return int(round(min(100.0, s)))


INSTA_COUNT_RE = re.compile(r"約\s*([\d,]{2,})\s*件")


def yahoo_insta_count(brand, timeout=20):
    """야후 검색으로 본 인스타그램 페이지 수(대략). 해시태그 API·탐색 페이지는 로그인 월이라 직접 못 읽는다."""
    r = http_get(YAHOO_WEB, BUZZ_H, params={"p": f"site:instagram.com {brand}"}, tries=1, timeout=timeout)
    if r is None:
        return None
    m = INSTA_COUNT_RE.search(r.text)
    return int(m.group(1).replace(",", "")) if m else None


def collect_insta_counts(brands, gap=WEB_GAP, verbose=False):
    """브랜드별 인스타그램 색인 수. 한 번 막하면(429) 이번 실행에서는 접는다 — 한도를 아낀다."""
    got, errors = {}, []
    for b in brands:
        n = yahoo_insta_count(b)
        if n is None:
            errors.append(b)
            break
        got[b] = n
        if verbose:
            print(f"  인스타 색인 {b}: {n}")
        time.sleep(gap)
    return got, ("; ".join(errors[:2]) if errors else "")


def item_buzz(it, rec, used, sug=None, market_sug=None, insta=None,
              trend_txt="", web_txt=""):
    """상품 하나의 버즈 필드 — 네트워크 없이 계산만 한다.

    bz 점수(0~100) · bx X 게시물 수 · bl X 좋아요 합 · bi 인스타그램 색인 페이지 수 ·
    bg Google 자동완성 점수(0~10) · bt 트렌드 매치 · bw 야후 기사 언급 · bq 실제로 검색한 말
    insta 는 브랜드 → (색인 페이지 수, 이번 실행 순위 0~1).
    """
    if not rec:
        return {}
    _q, brand = buzz_query(it)
    n = rec.get("n") or 0
    likes = 0
    for e in rec.get("e") or []:
        try:
            likes += int(e.get("likesCount") or 0)
        except (TypeError, ValueError):
            pass
    typ = jp_type_of(it)
    sug_v = suggest_strength((sug or {}).get(brand) or [], typ) if typ else 0.0
    if typ:
        sug_v = max(sug_v, suggest_strength(market_sug or [], typ) * 0.6)
    # 상품 검색어(브랜드+유형) 자체가 일본 포털 자동완성에 잡히는지 — 그 상품의 검색 수요
    sug_v = max(sug_v, suggest_demand((sug or {}).get(used or _q), used or _q))
    insta_raw, insta_rel = (insta or {}).get(brand, (0, 0.0))
    trend_hit = 1 if (brand and brand in (trend_txt or "")) else 0
    web_hits = ((web_txt or "").count(brand) if brand else 0)
    if typ and (web_txt or "").count(typ) >= 3:
        web_hits += 1
    score = buzz_score(x=n, likes=likes, sug=sug_v, insta=insta_rel, trend=trend_hit, web=web_hits)
    out = {}
    if score:
        out["bz"] = score
    if n:
        out["bx"] = n
        out["bq"] = used or _q
    if likes:
        out["bl"] = likes
    if insta_raw:
        out["bi"] = int(insta_raw)
    if sug_v:
        out["bg"] = int(round(sug_v * 10))
    if trend_hit:
        out["bt"] = 1
    if web_hits:
        out["bw"] = web_hits
    return out


BUZZ_FIELDS = ("bz", "bx", "bl", "bi", "bg", "bt", "bw", "bq", "buzz_at")
SUGGEST_MAX = 60      # Google 자동완성을 물어볼 검색어 상한(건당 0.4초)


def _buzz_age_hours(prev):
    """직전에 버즈 점수를 매긴 지 몇 시간 지났는지(모르면 아주 오래된 것으로 본다)."""
    try:
        at = datetime.fromisoformat(prev.get("buzz_at"))
        now = datetime.fromisoformat(now_kst())
        return (now - at).total_seconds() / 3600
    except Exception:  # noqa: BLE001
        return 10 ** 6


def collect_buzz(items, sources, max_queries=BUZZ_MAX, gap=BUZZ_GAP, verbose=False,
                 prev_items=None, started=None):
    """상품마다 현지 버즈 점수를 붙이고 sources 에 수집원 상태를 남긴다.

    일본 포털에서 그 **상품 검색어**(브랜드+제품 종류)가 얼마나 검색되는지로 매긴다.
    실행당 조회 상한이 있어 한 번에 전 상품을 못 보므로, 아직 점수가 없는 상품 →
    오래전에 본 상품 순으로 돌리고(회전), 이번에 못 본 상품은 직전 점수를 그대로 쓴다.
    """
    prev_items = prev_items or {}
    order = {"cosme": 0, "lips": 1, "qoo10": 2, "oyjp": 3, "dutyfree": 4, "amazon": 5}
    cands = []
    for it in items:
        q, brand = buzz_query(it)
        if not brand:
            continue
        prev = prev_items.get(it.get("id")) or {}
        # 점수가 없거나, 예전에 다른(브랜드 단위) 검색어로 매긴 점수면 새 기준으로 다시 잰다.
        never = 0 if (not prev.get("bz") or (q and prev.get("bq") != q)) else 1
        cands.append((never, -_buzz_age_hours(prev), order.get(it.get("src"), 4),
                      it.get("rank") or 99, it, q, brand))
    cands.sort(key=lambda c: (c[0], c[1], c[2], c[3]))

    queries, seen_q, brand_n, brand_q = [], set(), {}, []
    for _never, _age, _src, _rank, _it, q, brand in cands:
        brand_n[brand] = brand_n.get(brand, 0) + 1
        if brand_n[brand] == 1:
            brand_q.append(brand)
        if q and q not in seen_q and len(queries) < max_queries:
            seen_q.add(q)
            queries.append(q)
    queries = (BUZZ_MARKET + [q for q in queries if q not in BUZZ_MARKET])[:max_queries]

    rt, rt_err = collect_yahoo_realtime(queries, gap=gap, verbose=verbose)
    x_hits = sum(1 for v in rt.values() if v.get("n"))
    sources.append({"id": "x", "label": "X 버즈(Yahoo! JAPAN 실시간 검색)",
                    "ok": bool(rt), "total": x_hits, "queries": len(queries),
                    "note": rt_err or "정상"})

    # 자동완성은 상품 검색어 자체를 물어본다 — 그 말로 일본에서 검색하는 사람이 있는지가 수요다.
    sug_targets = []
    for q in (queries[:SUGGEST_MAX] + brand_q[:20] + BUZZ_MARKET):
        if q and q not in sug_targets:
            sug_targets.append(q)
    sug, sug_err = collect_google_suggest(sug_targets, gap=0.4, verbose=verbose)
    sources.append({"id": "google", "label": "Google Japan 자동완성",
                    "ok": bool(sug), "total": len(sug), "note": sug_err or "정상"})

    market_sug = []
    for q in BUZZ_MARKET:
        market_sug.extend(sug.get(q) or [])

    trends, tr_err = collect_google_trends()
    sources.append({"id": "google_trends", "label": "Google Trends Japan 급상승",
                    "ok": bool(trends), "total": len(trends), "note": tr_err or "정상"})

    web_titles, web_err = collect_yahoo_web(YAHOO_WEB_QUERIES)
    sources.append({"id": "yahoo", "label": "Yahoo! JAPAN 웹 검색",
                    "ok": bool(web_titles), "total": len(web_titles),
                    "note": web_err or "정상"})

    # 인스타그램 — 해시태그·탐색 페이지가 로그인 월이라 직접 못 읽는다. 야후가 잡아 둔
    # instagram.com 페이지 수(브랜드별)를 대신 세고, 직접 수집이 아님을 표시에 남긴다.
    insta_brands = [b for b in brand_q if b][:INSTA_BRANDS]
    insta_counts, insta_err = collect_insta_counts(insta_brands, verbose=verbose)
    sources.append({"id": "insta", "label": "Instagram(야후 색인 경유)",
                    "ok": bool(insta_counts), "total": len(insta_counts),
                    "note": (insta_err or "정상") + " · 해시태그 직접 수집은 로그인 필요"})

    trend_txt = " ".join(trends)
    web_txt = " ".join(web_titles)
    # 인스타그램 색인 수는 절대값이 들쭉날쭉해(검색 연산자가 느슨하다) 이번 실행 안에서 순위로 바꿔 점수에 쓴다.
    insta_map = {}
    if insta_counts:
        ranked = sorted(insta_counts.items(), key=lambda kv: -kv[1])
        for i, (b, v) in enumerate(ranked):
            insta_map[b] = (v, 1.0 - i / max(1, len(ranked)))
    for it in items:
        q, brand = buzz_query(it)
        rec = rt.get(q)
        used = q
        if rec is None and brand:
            rec = rt.get(brand)      # 그 상품 검색어를 이번에 못 물어봤으면 브랜드 단위로
            used = brand
        if not rec:
            continue
        got = item_buzz(it, rec, used, sug=sug, market_sug=market_sug,
                        insta=insta_map, trend_txt=trend_txt, web_txt=web_txt)
        if got:
            it.update(got)

    # 이번 실행에 못 본 상품은 직전 점수를 그대로 이어 쓴다(사라지지 않게).
    refreshed_at = started or now_kst()
    carried = 0
    for it in items:
        if it.get("bz"):
            it["buzz_at"] = refreshed_at
            continue
        prev = prev_items.get(it.get("id")) or {}
        for f in BUZZ_FIELDS:
            if it.get(f) is None and prev.get(f) is not None:
                it[f] = prev[f]
                carried += 1

    buzz_items = [it for it in items if it.get("bz")]
    print(f"현지 버즈: {len(buzz_items)}/{len(items)}개 상품에 점수 · "
          f"이번 실행 새로 잰 검색어 {len(rt)}/{len(queries)}건 · Google 자동완성 {len(sug)}건")
    return {"scored": len(buzz_items),
            "queries": len(queries),
            "market": [{"q": q, "n": (rt.get(q) or {}).get("n") or 0} for q in BUZZ_MARKET],
            "trends": trends[:8]}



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
    ("オードパルファム", "오드퍼퓸"), ("オードパルファン", "오드퍼퓸"), ("パルファム", "퍼퓸"),
    ("ヘアセラム", "헤어세럼"), ("ヘアミスト", "헤어미스트"), ("ヘアオイル", "헤어오일"),
    ("ハンドクリーム", "핸드크림"), ("シルキーステイ", "실키스테이"), ("ロングウェア", "롱웨어"),
]
JP_STOP_LATIN = {"the", "and", "for", "with", "spf", "pa", "ml", "new", "set", "plus"}
BRAND_ALIASES = {
    "롬앤": ("롬앤", "rom&nd", "romand", "rom&", "ロムアンド"),
    "코스알엑스": ("코스알엑스", "cosrx"),
    "3CE": ("3ce", "쓰리씨이", "스리씨이"),
    "스킨1004": ("스킨1004", "skin1004"),
}


# 상품명 통째 대응 — 카타카나 상품명을 한국 판매명으로 옮긴다.
# 브랜드+타입만으로 검색하면 같은 브랜드의 다른 상품이 잡히므로, 이름을 아는 상품은 이름으로 찾는다.
JP_KR_PHRASES = [
    # 롬앤 (rom&nd)
    ("アンドバイロムアンド グラッシーボムティント", "글래시 봄 틴트"),
    ("グラッシーボムティント", "글래시 봄 틴트"),
    ("グラスティングカラーグロス", "글래스팅 컬러 글로스"),
    ("グラスティングメルティングバーム", "글래스팅 멜팅 밤"),
    ("ザ ジューシーラスティングティント", "쥬시 래스팅 틴트"),
    ("ジューシーラスティングティント", "쥬시 래스팅 틴트"),
    ("ジューシーフラッシュリップオイル", "쥬시 플래시 립 오일"),
    ("ザユニバース リキッドグリッター", "더 유니버스 리퀴드 글리터"),
    ("リキッドグリッター", "리퀴드 글리터"),
    ("スライドインシングル", "슬라이드 인 싱글"),
    ("デュイフルウォーターティント", "듀이풀 워터 틴트"),
    ("ハンオールブロウカラ", "한올 브로우 카라"),
    ("ハンオールフィックスマスカラ", "한올 픽스 마스카라"),
    ("ハンオールラッシュセラム", "한올 래쉬 세럼"),
    ("ベターザンパレット", "베러 댄 팔레트"),
    ("ベターザンチーク", "베러 댄 치크"),
    ("ベターザンアイズ", "베러 댄 아이즈"),
    ("ベターザンコントゥア", "베러 댄 컨투어"),
    # 데이지크 (dasique)
    ("ムードシャドウパレット", "무드 섀도우 팔레트"),
    ("ブレンディングムードチーク", "블렌딩 무드 치크"),
    ("ソフトブラーチーク", "소프트 블러 치크"),
    ("ジューシーデュイティント", "쥬시 듀이 틴트"),
    # 라네즈 (LANEIGE)
    ("リップスリーピングマスク", "립 슬리핑 마스크"),
    ("バウンシーアイスリーピングマスク", "바운시 아이 슬리핑 마스크"),
    ("リップグロウィバーム", "립 글로이 밤"),
    ("グレイズ ティントリップセラム", "글레이즈 틴티드 립 세럼"),
    ("ジュースポップボックスリップティント", "쥬스 팝 박스 립 틴트"),
    # 아누아 (Anua)
    ("ドクダミ ポアコントロールクレンジングオイル", "어성초 포어 컨트롤 클렌징 오일"),
    ("ドクダミ77 % 鎮静マスクパック", "어성초 77 진정 마스크"),
    ("ドクダミ77% 鎮静マスクパック", "어성초 77 진정 마스크"),
    ("ドクダミ 77 スージングトナー", "어성초 77 수딩 토너"),
    ("ビタミン10ポアストリクスセラムマスク", "비타민 10 포어 트릭스 세럼 마스크"),
    ("ビタミン10 ポアストリックスセラム", "비타민 10 포어 트릭스 세럼"),
    ("ポアストリクスセラム", "포어 트릭스 세럼"),
    ("レチノール0.3 ナイアシンナイトケアマスク", "레티놀 0.3 나이아신 나이트 케어 마스크"),
    ("レチノール0.3 ナイアシンリニューイングセラム", "레티놀 0.3 나이아신 리뉴잉 세럼"),
    ("レチノール 0.1 カフェイン リバイタライジング アイクリーム", "레티놀 0.1 카페인 리바이탈라이징 아이크림"),
    ("PDRNヒアルロン酸モイスチャーリップセラム", "PDRN 히알루론산 모이스처 립 세럼"),
    ("PDRN 100 ヒアルロン酸ブースタートナー", "PDRN 100 히알루론산 부스터 토너"),
    ("PDRN 100 ヒアルロン酸", "PDRN 100 히알루론산"),
    ("桃70%ナイアシンセラム", "복숭아 70 나이아신 세럼"),
    ("桃70％ナイアシンセラム", "복숭아 70 나이아신 세럼"),
    ("桃70％ナイアシンシートマスク", "복숭아 70 나이아신 마스크"),
    ("桃77％ナイアシンエッセンストナー", "복숭아 77 나이아신 에센스 토너"),
    ("アゼライン酸15 インテンスカーミングセラム", "아젤라인산 15 인텐스 카밍 세럼"),
    ("アヌアPHセラムインマスク", "PH 세럼 인 마스크"),
    # 클리오 (CLIO)
    ("プロ アイ パレット エアー", "프로 아이 팔레트 에어"),
    ("プロ アイ パレット", "프로 아이 팔레트"),
    ("ミューズマスターパレット", "뮤즈 마스터 팔레트"),
    ("プリズム ハイライター", "프리즘 하이라이터"),
    ("クリスタル グラム ティント", "크리스탈 그램 틴트"),
    ("エッセンシャルブラッシュタップ", "에센셜 블러시 탭"),
    # 에뛰드 (ETUDE)
    ("マイスイートパレット", "마이 스위트 팔레트"),
    ("カールフィックスマスカラ スキニー", "컬 픽스 마스카라 스키니"),
    ("カールフィックスマスカラ", "컬 픽스 마스카라"),
    ("コントゥアパウダー", "컨투어 파우더"),
    ("ジンジャーシュガーカラーリップセラム", "진저 슈가 컬러 립 세럼"),
    ("ソフトフィクシングティント", "소프트 픽싱 틴트"),
    ("デュオフィクシングティント", "듀오 픽싱 틴트"),
    ("ぽよんアイメイカー", "뽀용 아이 메이커"),
    # 페리페라 (peripera)
    ("オール テイク ムード パレット", "올 테이크 무드 팔레트"),
    ("オールテイクムードライクパレット", "올 테이크 무드 라이크 팔레트"),
    ("ピュアブラッシュドサンシャインチーク", "퓨어 브러시드 선샤인 치크"),
    ("ピュア ブラッシュド サンシャイン チーク", "퓨어 브러시드 선샤인 치크"),
    ("インク グラスティング リップ グロス", "잉크 글래스팅 립 글로스"),
    ("ウォーター ベアー ティント", "워터 베어 틴트"),
    ("スピーディー スキニー ブロウ マスカラ", "스피디 스키니 브로우 마스카라"),
    ("インク ポケット シャドウ パレット", "잉크 포켓 섀도우 팔레트"),
    ("インク ムード グロイ ティント", "잉크 무드 글로이 틴트"),
    ("シロッピー トック チーク", "시럽피 톡 치크"),
    ("ムードグロイティント", "무드 글로이 틴트"),
    # 토리든 (Torriden)
    ("ダイブイン セラム", "다이브인 세럼"),
    ("ダイブインセラム", "다이브인 세럼"),
    ("ダイブインスージングクリーム", "다이브인 수딩 크림"),
    ("ソリッドイン セラミド リップエッセンス", "솔리드인 세라마이드 립 에센스"),
    ("ソリッドイン セラミド クリーム", "솔리드인 세라마이드 크림"),
    ("セルメイジング コラーゲン ファーミング クリーム", "셀메이징 콜라겐 퍼밍 크림"),
    ("セルメイジング コラーゲン リップエッセンス", "셀메이징 콜라겐 립 에센스"),
    ("セルメイジング ビタC ブライトニングマスク", "셀메이징 비타C 브라이트닝 마스크"),
    ("バランスフル シカマスク", "밸런스풀 시카 마스크"),
    # 티르티르 (TIRTIR)
    ("ウォーターリズムグロウティント", "워터리즘 글로우 틴트"),
    ("マスクフィットトーンアップエッセンス", "마스크 핏 톤업 에센스"),
    # 힌스 (hince)
    ("シングルアイシャドウ", "싱글 아이섀도우"),
    ("トゥルーディメンショングロウチーク", "트루 디멘션 글로우 치크"),
    ("トゥルーディメンションラディアンスバーム", "트루 디멘션 래디언스 밤"),
    ("ニューデップスアイシャドウパレット", "뉴 뎁스 아이섀도우 팔레트"),
    ("ニュー・ブラーティント", "뉴 블러 틴트"),
    ("ロウグロウジェルティント", "로우 글로우 젤 틴트"),
    # 이니스프리 (innisfree)
    ("オーキッド アイクリーム", "오키드 아이크림"),
    ("グリーンティー ヒアルロン アイ＆フェイスボール", "그린티 히알루론 아이앤페이스 볼"),
    ("グリーンティーPDRN バウンス アイ＆スポット セラム", "그린티 PDRN 바운스 아이앤스팟 세럼"),
    ("グリーンティーPDRN ファーミング アイパッチ", "그린티 PDRN 퍼밍 아이패치"),
    ("グリーンティーPDRN アドバンスド クリーム", "그린티 PDRN 어드밴스드 크림"),
    ("ノーセバム ミネラルパウダー N", "노세범 미네랄 파우더 N"),
    # 마녀공장 (manyo)
    ("ガラクエッセンスシートマスク", "갈락 에센스 시트 마스크"),
    ("ガラクナイアシン2.0エッセンス", "갈락 나이아신 2.0 에센스"),
    ("ピュア クレンジング オイル", "퓨어 클렌징 오일"),
    # 넘버즈인 (numbuzin)
    ("パントテン酸スキンケア100フィルターパウダー", "판테텐산 스킨케어 100 필터 파우더"),
    ("すべすべキメケアシートマスク", "매끈 결 케어 시트 마스크"),
    ("白玉グルタチオンCふりかけマスク", "백옥 글루타치온C 마스크"),
    ("白玉グルタチオンC美容液", "백옥 글루타치온C 세럼"),
    ("NMNコラーゲンオールナイトオーロラアイパッチ", "NMN 콜라겐 올나이트 오로라 아이패치"),
    ("NMNレチノールリフトアイクリーム", "NMN 레티놀 리프트 아이크림"),
    # 닥터멜락신 (Dr.Melaxin)
    ("カルシウムボンディングアイクリーム", "칼슘 본딩 아이크림"),
    ("レチノールアイファルトアイバッククリーム", "레티놀 아이폴트 아이백 크림"),
    # 더샘 (the SAEM)
    ("カバーパーフェクション チップコンシーラー", "커버 퍼펙션 칩 컨실러"),
    # 바닐라코 (banila co)
    ("ムードオンアイパレット", "무드 온 아이팔레트"),
    # 바이오던스 (Biodance)
    ("キャビアPDRNリポソームバブルブースター", "캐비어 PDRN 리포좀 버블 부스터"),
    ("キャビアPDRN アイパッチ", "캐비어 PDRN 아이패치"),
    ("コラーゲンペプチド アイパッチ", "콜라겐 펩타이드 아이패치"),
    # 스킨1004
    ("プロバイオシカバクチオールアイクリーム", "프로바이오 시카 바쿠치올 아이크림"),
    ("マダガスカルセンテラ セラム", "마다가스카르 센텔라 세럼"),
    # 씨엔24 (CN24)
    ("360度ショットPDRNアイクリーム", "360도 샷 PDRN 아이크림"),
    # 아비브 (Abib)
    ("PDRNレチナールアイパッチ", "PDRN 레티날 아이패치"),
    ("コラーゲン アイクリーム 復活草チューブ", "콜라겐 아이크림 부활초 튜브"),
    # 아이오페 (IOPE)
    ("スーパーバイタル アイクリーム", "수퍼 바이탈 아이크림"),
    # 에스쁘아 (espoir)
    ("アイコアパレット", "아이코어 팔레트"),
    ("ウォータースプラッシュサンクリーム セラミド", "워터 스플래시 선크림 세라마이드"),
    ("ノーウェアリップスティックバーミンググロー", "노웨어 립스틱 버닝 글로우"),
    # 웨이크메이크 (WAKEMAKE)
    ("ウォータフルグロウティント", "워터풀 글로우 틴트"),
    ("ソフトシアーマルチパレット", "소프트 시어 멀티 팔레트"),
    ("ソフトブラーリングアイパレット", "소프트 블러링 아이팔레트"),
    # 조선미녀 (Beauty of Joseon)
    ("高麗人参アイクリーム", "인삼 아이크림"),
    ("ダイナスティクリーム", "다이너스티 크림"),
    # 코스알엑스 (COSRX)
    ("フルフィットプロポリスシナジートナー", "풀핏 프로폴리스 시너지 토너"),
    # 메디큐브 (medicube)
    ("PDRNピンクペプチドアイクリーム", "PDRN 핑크 펩타이드 아이크림"),
    ("PDRNピンクアンプル", "PDRN 핑크 앰플"),
    # 3CE
    ("ガミーオイルティント", "오일 틴트"),
    ("グレイジーリップグロウ", "립 글로우"),
    ("ブラッシュライター", "블러시 라이터"),
    # 기타 카타카나 (Qoo10·Amazon 상품명에 섞여 오는 말)
    ("まつ毛美容液", "속눈썹 세럼"),
    ("まつ毛ケア", "속눈썹 케어"),
    ("樺の木", "자작나무"),
    ("水分クレンザー", "수분 클렌저"),
]

# 이름에 남은 카타카나 낱말 → 한국어 (상품명 통째 대응이 안 된 것들의 뼈대)
JP_KR_EXTRA = [
    ("ドクダミ", "어성초"), ("桃", "복숭아"), ("パントテン酸", "판테텐산"),
    ("高麗人参", "인삼"), ("復活草", "부활초"), ("キャビア", "캐비어"),
    ("リポソーム", "리포좀"), ("バクチオール", "바쿠치올"), ("センテラ", "센텔라"),
    ("マダガスカル", "마다가스카르"), ("ポア", "포어"), ("カーミング", "카밍"),
    ("インテンス", "인텐스"), ("ナイトケア", "나이트 케어"), ("モイスチャー", "모이스처"),
    ("グリッター", "글리터"), ("ラッシュ", "래쉬"), ("ブロウ", "브로우"),
    ("スージング", "수딩"), ("鎮静", "진정"),
    ("アイパッチ", "아이패치"), ("アイクリーム", "아이크림"), ("アイシャドウ", "아이섀도우"),
    ("ハイライター", "하이라이터"), ("コンシーラー", "컨실러"), ("ミネラル", "미네랄"),
    ("スペシャルセット", "스페셜 세트"), ("福袋", "복주머니"),
]

_PHRASE_PATS = [(re.compile(r"\s*".join(re.escape(c) for c in jp.replace(" ", ""))), kr)
                for jp, kr in sorted(JP_KR_PHRASES, key=lambda x: -len(x[0]))]


def ko_name(name):
    """카타카나 상품명을 한국 판매명 쪽으로 옮긴다(모르는 말은 그대로 둔다)."""
    s = re.sub(r"\s+", " ", (name or "").replace("％", "%").replace("　", " "))
    for pat, kr in _PHRASE_PATS:
        s = pat.sub(f" {kr} ", s)
    return re.sub(r"\s+", " ", s).strip()


def kr_queries(it):
    """상품 하나에 시도할 네이버 검색어 목록(좁은 것 → 넓은 것)."""
    brand = (it.get("brand_kr") or "").strip()
    ko = ko_name(it.get("name") or "")
    cat = (it.get("type_kr") or "").strip()

    # 올리브영 Japan 상품처럼 한국 판매명(kr_hint)을 알고 있으면 그것부터 검색한다.
    hint_words = []
    for w in re.findall(r"[가-힣A-Za-z0-9]+", (it.get("kr_hint") or "")):
        if len(w) >= 2 and w != brand and w not in hint_words \
                and not any(g in w for g in ("기획", "증정", "한정", "어워즈")):
            hint_words.append(w)

    # 이름에서 뽑은 한국어 낱말(상품명 통째 대응 결과)을 이름 순서대로 모은다.
    found = [(m.start(), m.group(0)) for m in re.finditer(r"[가-힣][가-힣0-9]*", ko)]
    low = ko.lower()
    for jp, kr in JP_KR_TOKENS + JP_KR_EXTRA:
        pos = low.find(jp.lower())
        if pos >= 0:
            found.append((pos, kr))
    for m in re.finditer(r"(\d+)\s*番", ko):
        found.append((m.start(), f"{m.group(1)}번"))
    toks = []
    for _pos, kr in sorted(found, key=lambda x: x[0]):
        if kr not in toks and kr != brand:
            toks.append(kr)

    latin = []
    for w in re.findall(r"[A-Za-z][A-Za-z0-9&.'’+-]{2,}", ko):
        if w.lower() in JP_STOP_LATIN or w.lower() in (brand or "").lower():
            continue
        if w.lower() not in [x.lower() for x in latin]:
            latin.append(w)

    out = []
    if brand and hint_words:
        out.append(" ".join([brand] + hint_words[:4]))
        out.append(" ".join([brand] + hint_words[:2]))
    if brand and toks:
        out.append(" ".join([brand] + toks[:3] + ([cat] if cat and len(toks) < 2 and cat not in toks else [])))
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
        nm = _norm_name(ko_name(item.get("name")))
        words = [w for w in TYPE_WORDS if w in nm]
    return words

# 검색어에서 흔한 타입 낱말 — 이것만 맞는 후보로는 같은 상품이라 할 수 없다.
GENERIC_KO = {w for words in list(WANT_WORDS.values()) + [TYPE_WORDS] for w in words} | {
    "마스크팩", "아이섀도", "립·글로스", "메이크업", "소품", "이너뷰티", "아이크림", "아이패치",
    "립케어", "선크림", "클렌저", "파운데이션",
}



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
        scored.append((brand_in(n), sum(1 for k in key if k and k in n), price, name, url,
                       (c.get("ship") if isinstance(c, dict) else None)))
    if not scored:
        return None
    if any(s[0] for s in scored):
        scored = [s for s in scored if s[0]]
    need = [k for k in key if k not in GENERIC_KO]
    if need:
        matched = [s for s in scored if any(k in _norm_name(s[3]) for k in need)]
        if not matched:
            return None  # 이름의 특징 낱말이 하나도 안 맞으면 다른 상품이다 — 가격을 지어내지 않는다
        scored = matched
    best_hit = max(s[1] for s in scored)
    pick = [s for s in scored if s[1] == best_hit]
    single = [s for s in pick if not BUNDLE_RE.search(s[3] or "")]
    pool = [s for s in (single or pick) if s[2] >= 1000] or single or pick
    # 낱개·샘플(마스크 1매 등)만 골라 최저가로 잡히는 것을 막는다 — 후보가 넉넉하면 중앙값의 40% 미만은 버린다.
    if len(pool) >= 2:
        prices = sorted(s[2] for s in pool)
        floor = prices[len(prices) // 2] * 0.4
        kept = [s for s in pool if s[2] >= floor]
        if kept:
            pool = kept
    _, _, price, name, url, ship = min(pool, key=lambda s: s[2])
    return name, int(price), bool(BUNDLE_RE.search(name)), url, ship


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


KR_FREE_SHIP_RE = re.compile(r"(무료\s*배송|배송비\s*무료|무료배송)")
KR_PAID_SHIP_RE = re.compile(r"배송비\s*([\d,]{3,7})\s*원")


def _kr_ship(card):
    """카드에서 국내 배송비를 읽는다 — 무료배송이면 0, 유료면 금액, 못 읽으면 None.

    네이버 모바일 쇼핑은 '배송비'와 '2,500원'을 서로 다른 태그에 나눠 두므로
    태그를 걷어낸 글자에서 찾는다. 카드 안에서 가장 앞에 나오는 배송 표시를 쓴다.
    """
    t = re.sub(r"<[^>]+>", " ", card or "")
    t = re.sub(r"\s+", " ", t)
    hits = []
    for m in re.finditer(r"배송비\s*무료", t):
        hits.append((m.start(), 0))
    for m in re.finditer(r"배송비\s*([\d,]{3,7})\s*원", t):
        try:
            hits.append((m.start(), int(m.group(1).replace(",", ""))))
        except ValueError:
            pass
    if hits:
        return sorted(hits)[0][1]
    if re.search(r"이상\s*무료배송", t):
        return None  # 조건부 무료 — 이 상품의 배송비는 알 수 없다
    if re.search(r"무료배송", t):
        return 0
    return None


def naver_search(query, limit=12):
    """네이버 모바일 쇼핑 검색 결과의 (상품명, 가격, 상품 링크, 배송비) 목록.

    검색어와 겹치는 글자는 <mark>로 감싸여 있어 상품명 그대로는 찾을 수 없다.
    그래서 카드 이미지의 alt 속성 위치를 기준으로 그 카드의 가격·링크·배송비를 읽는다.
    네이버가 봇 차단(403/418)으로 막으면 몇 번 실패 뒤 이번 실행에서는 더 두드리지 않는다.
    """
    if NAVER_STATE["blocked"]:
        return []
    r = http_get("https://m.search.naver.com/search.naver", KR_H,
                 params={"where": "m_shop", "query": query}, tries=2, timeout=20)
    if r is None:
        NAVER_STATE["fails"] += 1
        if NAVER_STATE["fails"] >= 3:
            NAVER_STATE["blocked"] = True
            print("  ! 네이버 쇼핑 차단 — 이번 실행에서는 한국 최저가 조회를 건너뜁니다",
                  file=sys.stderr)
        return []
    NAVER_STATE["fails"] = 0
    text = r.text
    pairs = []
    cursor = 0
    for m in re.finditer(r'alt="([^"]*)"', text):
        raw_alt = m.group(1)
        if not raw_alt:
            continue
        tag_start = text.rfind("<img", max(0, m.start() - 400), m.start())
        if tag_start < 0 or "pstatic.net" not in text[tag_start:m.start()]:
            continue
        name = clean(raw_alt)
        if not name:
            continue
        idx = m.start()
        if idx < cursor:
            continue
        cursor = idx + 1
        bounds = _kr_card_bounds(text, idx)
        card = text[bounds[0]:bounds[1]] if bounds else text[idx: idx + 3500]
        card_pr = [int(x.replace(",", "")) for x in
                   re.findall(r">(\d[\d,]{2,8})</span><span[^>]*>원<", card)]
        if not card_pr:
            continue
        pairs.append({"name": name, "price": min(card_pr[:2]),
                      "url": _kr_card_url(card), "ship": _kr_ship(card)})
        if len(pairs) >= limit:
            break
    return pairs[:limit]


def naver_probe():
    """네이버 쇼핑이 이 환경에서 열리는지 한 번만 확인한다(상품 수백 개를 두드리기 전에)."""
    try:
        r = requests.get("https://m.search.naver.com/search.naver",
                         params={"where": "m_shop", "query": "아누아"},
                         headers=KR_H, timeout=8)
        return r.status_code == 200 and len(r.content) > 30000
    except Exception:  # noqa: BLE001
        return False


def naver_price(item, max_queries=4):
    """상품의 한국 최저가를 찾는다 → (이름, 가격, 묶음여부, 검색어, 링크, 배송비)."""
    qs = kr_queries(item)[:max_queries]
    if item.get("src") in ("oyjp", "dutyfree"):
        # 브랜드 이름만 남은 검색어는 엉뚱한 상품이 잡히기 쉬워 쓰지 않는다(못 찾으면 미확인으로 숨김).
        brand = (item.get("brand_kr") or "").strip()
        qs = [q for q in qs if q.strip() != brand]
    for q in qs:
        got = pick_kr(item, naver_search(q))
        if got:
            return got[0], got[1], got[2], q, got[3], got[4]
        time.sleep(0.3)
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


# 한국 소싱처 품절 확인 — 직접 판매처(스마트스토어·쿠팡·올리브영) 주소만 본다.
# 네이버 가격비교(카탈로그) 주소는 상품 페이지가 아니라서 품절을 판단할 수 없다.
KR_SHOP_HOST_RE = re.compile(
    r"^https://(?:m\.)?(?:smartstore\.naver\.com|brand\.naver\.com|"
    r"www\.oliveyoung\.co\.kr|www\.coupang\.com|m\.coupang\.com)/")
KR_SOLD_MARKS = ('"soldOut":true', "품절", "일시품절", "SOLD OUT", "판매중지")


def kr_soldout_check(url):
    """직접 판매처 페이지에서 품절 여부를 본다. 판단할 수 없으면 None."""
    if not url or not KR_SHOP_HOST_RE.match(url):
        return None
    try:
        r = requests.get(url, headers=KR_H, timeout=15)
        if r.status_code != 200 or len(r.text) < 5000:
            return None
        t = r.text
        if any(m in t for m in KR_SOLD_MARKS):
            return True
        if "장바구니" in t or "바로구매" in t or "구매하기" in t:
            return False
        return None
    except Exception:  # noqa: BLE001
        return None


def annotate_kr_change(items, prev_items, started):
    """직전 수집(latest.json)과 비교해 한국 최저가 변동·품절 흔적을 남긴다.

    찜·감시 탭이 쓰는 값: prev_kr_price · kr_price_diff · kr_price_hist · kr_soldout.
    """
    for it in items:
        old = prev_items.get(it.get("id") or "") or {}
        prev_kr = old.get("kr_price")
        cur = it.get("kr_price")
        if isinstance(prev_kr, (int, float)) and prev_kr:
            it["prev_kr_price"] = int(prev_kr)
        if isinstance(cur, (int, float)) and cur and isinstance(prev_kr, (int, float)) and prev_kr:
            diff = int(cur) - int(prev_kr)
            it["kr_price_diff"] = diff
            it["kr_price_changed_at"] = started if diff else old.get("kr_price_changed_at")
        elif isinstance(cur, (int, float)) and cur:
            it["kr_price_diff"] = None

        hist = old.get("kr_price_hist")
        hist = list(hist) if isinstance(hist, list) else []
        if isinstance(cur, (int, float)) and cur:
            if not hist or hist[-1].get("p") != int(cur):
                hist.append({"t": started[:16].replace("T", " "), "p": int(cur)})
            it["kr_price_hist"] = hist[-8:]
        elif hist:
            it["kr_price_hist"] = hist[-8:]

        if "kr_soldout" not in it and old.get("kr_soldout") is not None:
            it["kr_soldout"] = old["kr_soldout"]
        if old.get("kr_stock_at") and "kr_stock_at" not in it:
            it["kr_stock_at"] = old["kr_stock_at"]
    return items


def fx_jpy_krw(prev_fx=None):
    """환율은 24시간에 한 번만 새로 받는다(같은 주기 유지 · 호출 절약)."""
    prev_fx = prev_fx or {}
    try:
        if prev_fx.get("jpy_krw") and prev_fx.get("fetched_at"):
            ts = datetime.fromisoformat(str(prev_fx["fetched_at"]))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=KST)
            if (datetime.now(KST) - ts).total_seconds() < 24 * 3600:
                return float(prev_fx["jpy_krw"]), str(prev_fx["fetched_at"])
    except Exception:  # noqa: BLE001
        pass
    r = http_get("https://open.er-api.com/v6/latest/JPY", {"User-Agent": "jp-market-research"},
                 tries=2, timeout=15)
    if r is None:
        return None, ""
    try:
        d = r.json()
        return float(d["rates"]["KRW"]), now_kst()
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
    ap.add_argument("--no-qoo10", action="store_true", help="Qoo10 Japan 수집 건너뛰기")
    ap.add_argument("--no-lips", action="store_true", help="LIPS 수집 건너뛰기")
    ap.add_argument("--no-oyjp", action="store_true", help="올리브영 Japan 베스트 수집 건너뛰기")
    ap.add_argument("--no-dutyfree", action="store_true", help="한국 면세점 Japan 베스트 수집 건너뛰기")
    ap.add_argument("--no-new", action="store_true", help="신상(Amazon 발매일 순) 수집 건너뛰기")
    ap.add_argument("--no-buzz", action="store_true", help="일본 현지 버즈(Yahoo! JAPAN·Google Japan) 수집 건너뛰기")
    ap.add_argument("--max-buzz", type=int, default=BUZZ_MAX,
                    help="한 번에 조회할 현지 버즈 검색어 수 상한 (기본 110)")
    ap.add_argument("--skip-naver", action="store_true", help="한국 최저가(네이버) 조회 건너뛰기")
    ap.add_argument("--max-naver", type=int, default=140,
                    help="한 번에 조회할 상품 수 상한 (네이버가 몰리면 막히므로 기본 80)")
    ap.add_argument("--no-stock", action="store_true", help="Amazon 품절 확인 건너뛰기")
    ap.add_argument("--max-stock", type=int, default=40, help="품절 확인할 Amazon 상품 수")
    ap.add_argument("--max-stock-kr", type=int, default=25,
                    help="한국 소싱처 품절을 확인할 상품 수 (0=확인 안 함)")
    ap.add_argument("--gap", type=float, default=2.2, help="@cosme 요청 간격(초)")
    ap.add_argument("--budget", type=int, default=int(os.environ.get("JP_MARKET_BUDGET_S", "1020")),
                    help="전체 실행 시간 예산(초). 워크플로 20분 제한 전에 남는 단계를 점는다")
    args = ap.parse_args()
    global _DEADLINE
    _DEADLINE = time.time() + args.budget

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

    # 2) Amazon.co.jp 브랜드 검색 (인기)
    if not args.no_amazon:
        amz, err = collect_amazon(BRANDS, per_brand=8, verbose=args.verbose)
        sources.append({"id": "amazon", "label": "Amazon.co.jp 브랜드 검색",
                        "ok": bool(amz), "total": len(amz), "note": err or "정상"})
        items.extend(amz)

    # 2-1) Amazon.co.jp 신상 (발매일 순)
    if not args.no_amazon and not args.no_new:
        amz_new, err = collect_amazon(BRANDS, per_brand=4, verbose=args.verbose, sort_new=True)
        sources.append({"id": "amazon_new", "label": "Amazon.co.jp 신상",
                        "ok": bool(amz_new), "total": len(amz_new), "note": err or "정상"})
        items.extend(amz_new)

    # 3) Qoo10 Japan — 인기(ランキング순) · 신착
    if not args.no_qoo10:
        q_items, q_err = collect_qoo10(verbose=args.verbose)
        sources.append({"id": "qoo10", "label": "Qoo10 Japan 인기·신착",
                        "ok": bool(q_items), "total": len(q_items), "note": q_err or "정상"})
        items.extend(q_items)

    # 4) LIPS — 韓国コスメ 20·30대 랭킹(최신 발매일이면 신상으로도)
    if not args.no_lips and time_left() > 540:
        l_items, l_err = collect_lips(verbose=args.verbose)
        sources.append({"id": "lips", "label": "LIPS 韓国コスメ 랭킹",
                        "ok": bool(l_items), "total": len(l_items), "note": l_err or "정상"})
        items.extend(l_items)

    # 4-1) 올리브영 Japan — 일본 고객 베스트셀러(명동 등 올리브영 화장품 매장 일본인 판매 우수)
    new_src_items = []
    oy_items, oy_err = [], ""
    oy_ran = bool(not args.no_oyjp and time_left() > 480)
    if oy_ran:
        oy_items, oy_err = collect_oyjp(verbose=args.verbose)
        new_src_items.extend(oy_items)

    # 4-2) 한국 면세점 Japan — 롯데·신라면세점 일본어 사이트 베스트셀러(한국 브랜드만)
    df_items, df_err = [], ""
    df_ran = bool(not args.no_dutyfree and time_left() > 420)
    if df_ran:
        df_items, df_err = collect_dutyfree(verbose=args.verbose)
        new_src_items.extend(df_items)

    # 두 새 조건 상품의 일본 판매가는 Qoo10 Japan 검색으로 같은 상품·용량 가격을 찾아 채운다.
    oy_final, df_final = [], []
    if new_src_items:
        lp_budget = max(15, min(200, int(time_left() - 400)))
        # 예산이 중간에 끊겨도 한쪽 조건만 먼저 끝나지 않도록 번갈아 조회한다.
        oy_q = [it for it in new_src_items if it.get("src") == "oyjp"]
        df_q = [it for it in new_src_items if it.get("src") == "dutyfree"]
        mixed = []
        for i in range(max(len(oy_q), len(df_q))):
            if i < len(oy_q):
                mixed.append(oy_q[i])
            if i < len(df_q):
                mixed.append(df_q[i])
        new_src_items, lp_filled, lp_dropped = enrich_jp_prices(mixed, budget_s=lp_budget, verbose=args.verbose)
        oy_final = [it for it in new_src_items if it.get("src") == "oyjp"]
        df_final = [it for it in new_src_items if it.get("src") == "dutyfree"]
        items.extend(new_src_items)
    if oy_ran:
        sources.append({"id": "oyjp", "label": "올리브영 Japan 베스트(일본 배송)",
                        "ok": bool(oy_final), "total": len(oy_items), "shown": len(oy_final),
                        "note": oy_err or ("정상" if oy_final else "일본 판매가 매칭 실패")})
    if df_ran:
        sources.append({"id": "dutyfree", "label": "한국 면세점 Japan 베스트(롯데·신라)",
                        "ok": bool(df_final), "total": len(df_items), "shown": len(df_final),
                        "note": df_err or ("정상" if df_final else "일본 판매가 매칭 실패")})

    # 중복 제거 (같은 id) — 다른 수집원이 같은 상품을 들고 오면 앞의 것을 남긴다.
    dedup = {}
    for it in items:
        dedup.setdefault(it["id"], it)
    items = list(dedup.values())

    # 5) 무게·유형·플래그 채우기
    for it in items:
        it["weight_g"] = estimate_weight(it["name"], it.get("price_text", ""), it["cat"])
        it["type_kr"] = type_keyword(it["name"])
        it["flags"] = ["화장품"] if it["cat"] not in ("이너뷰티", "메이크업 소품") else []
        it["seen"] = started
        it["first"] = prev_items.get(it["id"], {}).get("first", started)
        it.setdefault("pop", True)
        it.setdefault("new", False)

    # 5-1) 일본 현지 버즈 — Yahoo! JAPAN 실시간 검색(X) · Google Japan 자동완성/트렌드
    buzz_info = {}
    if not args.no_buzz and time_left() > 340:
        try:
            bq = args.max_buzz if time_left() > 470 else min(args.max_buzz, 60)
            buzz_info = collect_buzz(items, sources, max_queries=bq, verbose=args.verbose,
                                     prev_items=prev_items, started=started)
        except Exception as exc:  # noqa: BLE001  — 버즈가 실패해도 목록 수집은 계속한다
            print(f"  ! 현지 버즈 수집 실패: {type(exc).__name__}", file=sys.stderr)
            sources.append({"id": "x", "label": "X 버즈(Yahoo! JAPAN 실시간 검색)",
                            "ok": False, "note": type(exc).__name__})

    # 6) 네이버 최저가 — 이번 목록의 **모든 상품**을 조회한다(캐시·개수 제한으로 건너뛰지 않는다).
    # 6) 네이버 최저가 — 한국 최저가가 비어 있는 상품 → 오래된 것 순서로 조회한다.
    #    네이버는 몰아서 두드리면 403으로 막히므로 실행당 상한(--max-naver)까지만 본다.
    naver_ok = tried = 0
    if not args.skip_naver and not NAVER_STATE["blocked"] and not naver_probe():
        NAVER_STATE["blocked"] = True
        print("  ! 네이버 쇼핑 접속 차단 — 한국 최저가 조회를 건너뜁니다", file=sys.stderr)
    def _naver_order(i):
        # 1) 이전 파일에 한국 최저가가 없는 상품 먼저 — 그중에서도 새 조건(올리브영 Japan·면세점)을 맨 앞에,
        # 2) 나머지는 오래된 순서. 이전 값이 있으면 나중에 돌리며 옮긴다.
        it = items[i]
        old = prev_items.get(it["id"], {})
        if old.get("kr_price"):
            return (1, 0, old.get("kr_at") or "")
        pri = 0 if it.get("src") in ("oyjp", "dutyfree") else 1
        return (0, pri, old.get("kr_at") or "")

    order = sorted(range(len(items)), key=_naver_order)
    for idx in order:
        it = items[idx]
        old = prev_items.get(it["id"], {})
        if tried >= args.max_naver or NAVER_STATE["blocked"] or time_left() < 90:
            it["kr_price"] = old.get("kr_price")
            it["kr_name"] = old.get("kr_name")
            it["kr_bundle"] = old.get("kr_bundle")
            it["kr_ship"] = old.get("kr_ship")
            it["kr_url"] = old.get("kr_url")
            it["kr_query"] = old.get("kr_query")
            it["kr_at"] = old.get("kr_at")
            continue
        res = naver_price(it)
        tried += 1
        if res:
            naver_ok += 1
            kr_name, kr_price, kr_bundle, kr_query, kr_url, kr_ship = res
            it["kr_price"], it["kr_name"] = int(kr_price), kr_name
            it["kr_bundle"] = kr_bundle
            it["kr_query"] = kr_query
            it["kr_url"] = kr_url
            it["kr_ship"] = kr_ship
            it["kr_at"] = started
        else:
            it["kr_price"] = old.get("kr_price")
            it["kr_name"] = old.get("kr_name")
            it["kr_bundle"] = old.get("kr_bundle")
            it["kr_ship"] = old.get("kr_ship")
            it["kr_url"] = old.get("kr_url")
            it["kr_query"] = old.get("kr_query") or (kr_queries(it)[0] if kr_queries(it) else "")
            it["kr_at"] = old.get("kr_at")
        time.sleep(0.3)
    sources.append({"id": "naver", "label": "네이버 쇼핑 최저가", "ok": naver_ok > 0,
                    "matched": naver_ok, "tried": tried,
                    "note": "차단(403/418) — 이전 값 유지" if NAVER_STATE["blocked"] else ""})
    print(f"상품 {len(items)}개 · 한국 최저가 {naver_ok}/{tried}건"
          + (" (네이버 차단)" if NAVER_STATE["blocked"] else ""))

    # 7) 이전에만 있던 상품 30일 유지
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

    rate, fx_ts = fx_jpy_krw(prev.get("fx"))
    sources.append({"id": "fx", "label": "엔화 환율", "ok": bool(rate),
                    "note": "open.er-api.com"})

    # 한국 최저가 변동·품절 흔적 (찜·감시 탭용)
    annotate_kr_change(list(dedup.values()), prev_items, started)

    # 한국 소싱처 품절 — 직접 판매처 주소만, 개수 제한
    if not args.no_stock and args.max_stock_kr > 0:
        checked = 0
        for it in dedup.values():
            if checked >= args.max_stock_kr or time_left() < 70:
                break
            url = it.get("kr_url") or ""
            if not KR_SHOP_HOST_RE.match(url) or not it.get("kr_price"):
                continue
            flag = kr_soldout_check(url)
            if flag is not None:
                it["kr_soldout"] = flag
                it["kr_stock_at"] = started
                checked += 1
                time.sleep(0.8)

    # 일본 품절 표시 — Amazon 상품은 상품 페이지의 재고 안내로 확인한다(느리므로 개수 제한).
    if not args.no_stock:
        sold = 0
        for it in dedup.values():
            if it.get("src") != "amazon" or not it.get("url") or sold >= args.max_stock or time_left() < 40:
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

    order = {"cosme": 0, "lips": 1, "qoo10": 2, "oyjp": 3, "dutyfree": 4, "amazon": 5}

    def sort_key(x):
        # 현지 버즈가 세게 붙은 상품을 사이트 랭킹보다 앞에 둔다(20점 단위 묶음 — 랭킹도 함께 본다).
        # 한국 최저가를 아직 못 찾은 상품은 뒤로 — 화면 목록에서 가격 없는 상품은 걸러진다.
        no_kr = 0 if (x.get("kr_price") or 0) > 0 else 1
        buzz = -((x.get("bz") or 0) // 20)
        if x.get("src") == "cosme":
            return (0, no_kr, buzz, x.get("rank") or 99)
        if x.get("src") in ("lips", "qoo10", "oyjp", "dutyfree"):
            return (order.get(x.get("src"), 4), no_kr, buzz, x.get("rank") or 99)
        return (order.get("amazon", 5), no_kr, buzz, -(x.get("reviews") or 0))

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
    if buzz_info:
        data["buzz"] = {"at": started, **buzz_info}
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
