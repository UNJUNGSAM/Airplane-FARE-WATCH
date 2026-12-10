"""감시 콘솔 페이지들이 공유하는 공통 코드.

디자인 시스템(콘솔 UI), 캐시 리소스, GitHub 동기화, UI 헬퍼를 포함한다.
데이터·판정 로직은 app/ 패키지에 있으며 이 모듈은 표현 계층만 담당한다.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import importlib
import os
import re
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
# ROOT가 HERE보다 먼저 검색되어야 `import app`이 루트의 app/ 패키지를 가리킵니다
for _p in (str(_HERE), str(_ROOT)):
    while _p in sys.path:  # 루트가 항상 앞서도록 재정렬
        sys.path.remove(_p)
    sys.path.insert(0, _p)

_pypath = os.environ.get("PYTHONPATH", "")
if str(_ROOT) not in _pypath.split(os.pathsep):
    os.environ["PYTHONPATH"] = (
        f"{_ROOT}{os.pathsep}{_pypath}" if _pypath else str(_ROOT)
    )

# 파일 수정 시각(mtime)이 실제로 바뀐 경우에만 app/* 모듈을 리로드한다.
# 매 클릭마다 무조건 reload하면 메모리 누수·Pydantic 재컴파일·캐시 무효화가 발생해
# Streamlit Cloud 컨테이너가 불안정해진다.
_APP_MTIMES: dict[str, float] = {}


def _reload_app_if_changed() -> None:
    for mod_name in list(sys.modules.keys()):
        if not (mod_name == "app" or mod_name.startswith("app.")):
            continue
        mod = sys.modules.get(mod_name)
        fpath = getattr(mod, "__file__", None)
        if not fpath:
            continue
        try:
            mtime = os.path.getmtime(fpath)
        except OSError:
            continue
        prev = _APP_MTIMES.get(mod_name)
        if prev is None:
            _APP_MTIMES[mod_name] = mtime
        elif mtime != prev:
            _APP_MTIMES[mod_name] = mtime
            try:
                importlib.reload(mod)
            except Exception:
                pass


_reload_app_if_changed()

import pandas as pd  # noqa: E402,F401  (페이지에서 재사용)
import streamlit as st  # noqa: E402

from app import config, github_sync  # noqa: E402
from app.airports import (  # noqa: E402
    airport_info,
    choice_from_code,
    code_from_choice,
    codes_from_choice,
    destination_label,
    get_airport_choices,
    get_airports_by_country,
    get_country_list,
    get_popular_region_presets,
    is_group_choice,
    suggest_cloned_label,
)
from app.database import Database  # noqa: E402
from app.models import WatchCondition  # noqa: E402
from app.services import notifier  # noqa: E402,F401
from app.services.checker import check_watch, run_full_cycle  # noqa: E402,F401
from app.services.deal import deal_status  # noqa: E402
from app.services.gemini_service import (  # noqa: E402
    GeminiService,
    parse_watch_query_fallback,  # noqa: F401
    summarize_gemini_error,  # noqa: F401
)
from app.providers.base import FlightProvider  # noqa: E402
from app.providers.google_flights import GoogleFlightsProvider  # noqa: E402
from app.providers.serpapi_flights import (  # noqa: E402
    SerpApiFlightsProvider,
    check_serpapi_account,  # noqa: F401
)

# 각 페이지가 "이 버전 이상의 shared 가 필요하다"고 선언할 때 쓰는 표식.
# 비교는 문자열 사전순이므로 반드시 "YYYY-MM-DD.NN" 꼴을 유지한다.
SHARED_REVISION = "2026-12-02.04"

CURRENCIES = ["KRW", "USD", "JPY", "EUR", "TWD", "THB", "SGD", "HKD", "AUD", "GBP"]
HOUR_OPTIONS = ["제한없음"] + [f"{h:02d}시" for h in range(24)]
STOP_OPTIONS = ["전체", "직항만", "직항+1회경유"]
DEFAULT_DROP, DEFAULT_PCTILE, DEFAULT_COOLDOWN = 15.0, 10.0, 6.0
LOGO_URL = "https://images.kiwi.com/airlines/64/{code}.png"

PRODUCT_NAME = "Airplane Fare Watch"
PRODUCT_SUB = "항공권 가격 감시 콘솔"
PRODUCT_SHORT = "Airplane Fare Watch"
CHECK_INTERVAL_TEXT = "24시간"

# 상단 헤더 탭 (키, 표시명, 스크립트 경로)
NAV: list[tuple[str, str, str]] = [
    ("home", "대시보드", "app.py"),
    ("register", "조건 등록", "pages/2_register.py"),
    ("watches", "조건 관리", "pages/4_watches.py"),
    ("flights", "항공편 조회", "pages/1_flights.py"),
    ("trend", "가격 추이", "pages/3_trend.py"),
    ("alerts", "알림 기록", "pages/5_alerts.py"),
    ("settings", "설정", "pages/6_settings.py"),
]

# 판정 레벨 → (배지 클래스, 상태 점 클래스)
LEVEL_STYLE = {
    "best": ("ok", "dot-ok"),
    "good": ("teal", "dot-teal"),
    "normal": ("mute", "dot-idle"),
    "high": ("warn", "dot-warn"),
    "unknown": ("mute", "dot-idle"),
}


# ---------------------------------------------------------------------------
# 디자인 시스템
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css');
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600;700&display=swap');

:root {
  --bg: #f6f8fb;
  --surface: #ffffff;
  --surface-2: #f1f5f9;
  --surface-subtle: #f8fafc;
  --ink: #0f172a;
  --ink-2: #334155;
  --ink-3: #556274;
  --navy: #0f2942;
  --navy-hover: #173a5e;
  --blue: #0369a1;
  --blue-soft: rgba(2, 132, 199, 0.08);
  --teal: #0d9488;
  --ok: #047857;
  --warn: #b45309;
  --danger: #dc2626;
  --line: #e2e8f0;
  --line-strong: #cbd5e1;
  --shadow-xs: 0 1px 2px rgba(15, 23, 42, 0.04);
  --shadow: 0 1px 3px rgba(15, 23, 42, 0.05), 0 4px 14px rgba(15, 23, 42, 0.03);
  --r-ctl: 8px;
  --r-box: 12px;
  --font-sans: 'Pretendard Variable', Pretendard, -apple-system, BlinkMacSystemFont,
               'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif;
  --font-mono: 'IBM Plex Mono', ui-monospace, SFMono-Regular, Consolas, monospace;
}

html, body, .stApp {
  font-family: var(--font-sans) !important;
  background: var(--bg);
  color: var(--ink-2);
  -webkit-font-smoothing: antialiased;
}
.stApp a { color: var(--blue); }

/* Streamlit 기본 크롬 정리 --------------------------------------------- */
header[data-testid="stHeader"],
[data-testid="stToolbar"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
#MainMenu, footer { display: none !important; }
[data-testid="stSidebar"],
[data-testid="stSidebarNav"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="stSidebarCollapseButton"] { display: none !important; }

section[data-testid="stMain"] .block-container,
[data-testid="stMainBlockContainer"],
.block-container {
  padding-top: 12px !important;
  padding-left: 24px !important;
  padding-right: 24px !important;
  padding-bottom: 40px !important;
  max-width: 1380px !important;
  margin-top: 0 !important;
}

.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  word-break: keep-all;
}

/* 상단 네비게이션 바 ---------------------------------------------------- */
.st-key-ap_nav {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-box);
  box-shadow: var(--shadow-xs);
  padding: 6px 18px;
  margin-bottom: 14px;
}
.st-key-ap_nav [data-testid="stElementContainer"],
.st-key-ap_nav [data-testid="stMarkdown"] { margin: 0 !important; }
.st-key-ap_nav [data-testid="stMarkdownContainer"] p { margin: 0 !important; }

.ap-brand {
  display: inline-flex; align-items: center; gap: 9px; white-space: nowrap;
  text-decoration: none !important; color: var(--ink) !important;
}
.ap-mark {
  width: 28px; height: 28px; border-radius: 7px;
  background: linear-gradient(135deg, #0f2942 0%, #0284c7 100%);
  display: grid; place-items: center; flex: 0 0 auto;
  box-shadow: 0 2px 6px rgba(15, 41, 66, 0.22);
}
.ap-mark svg { width: 15px; height: 15px; }
.ap-brand-name {
  font-size: 14.5px; font-weight: 800; color: var(--ink);
  letter-spacing: -.02em; white-space: nowrap;
}

.st-key-ap_tabs {
  flex-direction: row !important;
  align-items: center; justify-content: center;
  gap: 4px !important; flex-wrap: nowrap;
}
.st-key-ap_tabs > [data-testid="stElementContainer"] {
  width: auto !important; flex: 0 0 auto !important;
  display: flex; align-items: center;
}
.st-key-ap_tabs [data-testid="stMarkdown"],
.st-key-ap_tabs [data-testid="stMarkdownContainer"],
.st-key-ap_tabs [data-testid="stPageLink"] {
  display: flex; align-items: center; margin: 0 !important;
}
.st-key-ap_tabs [data-testid="stPageLink"] a {
  height: 36px; display: flex; align-items: center;
  padding: 0 12px !important; border-radius: 7px !important;
  background: transparent !important; text-decoration: none !important;
  transition: background .15s ease, color .15s ease;
}
.st-key-ap_tabs [data-testid="stPageLink"] a:hover {
  background: var(--surface-2) !important;
}
.st-key-ap_tabs [data-testid="stPageLink"] a p,
.st-key-ap_tabs [data-testid="stPageLink"] a span {
  font-size: 13px !important; font-weight: 600 !important;
  color: var(--ink-3) !important; margin: 0 !important; white-space: nowrap;
}
.st-key-ap_tabs [data-testid="stPageLink"] a:hover p,
.st-key-ap_tabs [data-testid="stPageLink"] a:hover span { color: var(--ink) !important; }
.ap-tab-active {
  height: 36px; display: inline-flex; align-items: center; padding: 0 12px;
  border-radius: 7px;
  background: var(--navy);
  font-size: 13px; font-weight: 700; color: #ffffff; white-space: nowrap;
  box-shadow: 0 1px 3px rgba(15, 41, 66, 0.22);
}

.ap-status { display: flex; align-items: center; justify-content: flex-end; gap: 8px; }
.ap-pill {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 5px 11px; border: 1px solid var(--line); border-radius: 999px;
  background: var(--surface-subtle);
  font-size: 11.5px; font-weight: 700; color: var(--ink-2); white-space: nowrap;
}

.ap-dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex: 0 0 auto; }
.dot-ok { background: var(--ok); }
.dot-warn { background: var(--warn); }
.dot-danger { background: var(--danger); }
.dot-idle { background: #8291a6; }
.dot-teal { background: var(--teal); }

/* 페이지 타이틀 바 (컴팩트한 위계) ------------------------------------- */
.ap-titlebar {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-box) var(--r-box) 0 0;
  padding: 11px 18px;
  display: flex; align-items: center; justify-content: space-between; gap: 14px;
  box-shadow: var(--shadow-xs);
}
.ap-titlebar.solo { border-radius: var(--r-box); margin-bottom: 10px; }
.ap-title-left { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.ap-title-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ap-eyebrow-badge {
  font-size: 11px; letter-spacing: .07em; text-transform: uppercase;
  font-weight: 700; color: var(--blue); background: var(--blue-soft);
  padding: 2px 7px; border-radius: 5px; font-family: var(--font-mono);
}
.ap-title,
h1.ap-title,
[data-testid="stMarkdownContainer"] h1.ap-title {
  font-size: 19px !important; font-weight: 800 !important; color: var(--ink) !important;
  letter-spacing: -.025em !important; margin: 0 !important; padding: 0 !important;
  line-height: 1.25 !important;
}
.ap-desc-inline { font-size: 12.5px; color: var(--ink-3); font-weight: 400; margin: 0; line-height: 1.4; }
.ap-titlebar-side { display: flex; align-items: center; gap: 12px; flex: 0 0 auto; }
.ap-metablock-inline {
  font-size: 11.5px; color: var(--ink-3);
  display: flex; flex-direction: column; align-items: flex-end; line-height: 1.25;
}
.ap-metablock-inline .k { font-size: 11px; font-weight: 500; color: var(--ink-3); }
.ap-metablock-inline .v { font-size: 12px; font-weight: 700; color: var(--ink); }
.ap-cta {
  display: inline-flex; align-items: center; gap: 5px;
  background: var(--navy); color: #fff !important; text-decoration: none !important;
  border-radius: var(--r-ctl); padding: 7px 14px;
  font-size: 12.5px; font-weight: 700; white-space: nowrap;
  transition: background .15s ease;
  box-shadow: 0 1px 3px rgba(15, 41, 66, 0.18);
}
.ap-cta:hover { background: var(--navy-hover); color: #fff !important; }

/* 유틸리티 바 (Streamlit 위젯 수용) ------------------------------------- */
.st-key-ap_util {
  background: var(--surface-subtle);
  border: 1px solid var(--line); border-top: none;
  border-radius: 0 0 var(--r-box) var(--r-box);
  padding: 8px 18px 10px !important;
  margin-bottom: 10px;
}
.st-key-ap_util [data-testid="stHorizontalBlock"] { align-items: flex-end; }
.st-key-ap_util [data-testid="stElementContainer"] { margin-bottom: 0 !important; }

/* 접히는 필터 묶음 */
.st-key-ap_filterbox { margin-bottom: 6px; }
.st-key-ap_filterbox [data-testid="stExpander"] details {
  border: 1px solid var(--line) !important;
  border-radius: 8px !important;
  background: var(--surface) !important;
}
.st-key-ap_filterbox [data-testid="stExpander"] summary {
  padding: 6px 12px !important;
  min-height: 0 !important;
}
.st-key-ap_filterbox [data-testid="stExpander"] summary p,
.st-key-ap_filterbox [data-testid="stExpander"] summary span {
  font-size: 12.5px !important; font-weight: 600 !important;
  color: var(--ink-2) !important; margin: 0 !important;
}
.st-key-ap_filterbox [data-testid="stExpander"] details > div { padding: 6px 12px 10px !important; }

/* 지표 요약 바 (초슬림 1줄) --------------------------------------------- */
.ap-tiles {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
  background: var(--surface); border: 1px solid var(--line);
  border-radius: 10px; box-shadow: var(--shadow-xs);
  margin-bottom: 12px; overflow: hidden;
}
.ap-tile {
  padding: 7px 14px;
  border-right: 1px solid var(--line);
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  min-width: 0;
}
.ap-tile:last-child { border-right: none; }
.ap-tile-head { display: flex; align-items: center; gap: 6px; min-width: 0; }
.ap-tile .ico { font-size: 13px; flex: 0 0 auto; }
.ap-tile .k {
  font-size: 12px; color: var(--ink-3); font-weight: 600;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.ap-tile-val { display: inline-flex; align-items: baseline; gap: 5px; flex: 0 0 auto; }
.ap-tile .v {
  font-family: var(--font-mono); font-size: 15.5px; font-weight: 700;
  color: var(--ink); letter-spacing: -.02em; line-height: 1.2;
}
.ap-tile .v .u {
  font-family: var(--font-sans); font-size: 11px; color: var(--ink-3);
  font-weight: 600; margin-left: 1px;
}
.ap-tile .s { font-size: 11px; color: var(--ink-3); white-space: nowrap; }

/* 패널 · 우측 레일 ----------------------------------------------------- */
.ap-panel {
  background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--r-box); box-shadow: var(--shadow-xs); overflow: hidden;
  margin-bottom: 14px;
}
.ap-panel-h {
  padding: 12px 18px; background: var(--surface-subtle);
  border-bottom: 1px solid var(--line);
  font-size: 13px; font-weight: 700; color: var(--ink);
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
}
.ap-panel-h .n { font-size: 11.5px; color: var(--ink-3); font-weight: 600; }
.ap-panel-b { padding: 6px 18px 12px; }
.ap-empty { padding: 20px 18px; font-size: 13px; color: var(--ink-3); line-height: 1.6; }

.ap-noti { padding: 11px 0; border-bottom: 1px solid var(--line); }
.ap-noti:last-child { border-bottom: none; }
.ap-noti .t { font-size: 11.5px; color: var(--ink-3); }
.ap-noti .l {
  font-size: 13px; font-weight: 700; color: var(--ink); margin-top: 3px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ap-noti .p { font-size: 12.5px; color: var(--ink-2); margin-top: 3px; font-weight: 600; }

.ap-slab {
  background: var(--navy); border-radius: var(--r-box);
  padding: 18px 20px 16px; color: #dbe5f0;
  box-shadow: var(--shadow);
}
.stApp .ap-slab h2, .stApp .ap-slab h4 {
  color: #fff !important; font-size: 12.5px !important; font-weight: 700 !important;
  margin: 0 0 8px !important; padding: 0 !important; letter-spacing: .01em !important; line-height: 1.4 !important;
}
.ap-slab [data-testid="stHeaderActionElements"],
.ap-titlebar [data-testid="stHeaderActionElements"] { display: none !important; }
.ap-slab .kv {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  padding: 8px 0; border-bottom: 1px solid rgba(255,255,255,.10); font-size: 12.5px;
}
.ap-slab .kv:last-child { border-bottom: none; }
.ap-slab .kv b { color: #fff; font-weight: 600; }
.ap-slab .kv .st { display: inline-flex; align-items: center; gap: 7px; color: #fff; font-weight: 600; }

/* 데이터 표 (대시보드) ------------------------------------------------- */
.ap-table {
  background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--r-box); box-shadow: var(--shadow-xs); overflow: hidden;
}
.ap-thead, .ap-row {
  display: grid;
  grid-template-columns: 158px minmax(0, 1fr) 108px 124px 96px 104px;
  align-items: center; gap: 14px; padding: 0 18px;
}
.ap-thead {
  height: 40px; background: var(--surface-subtle); border-bottom: 1px solid var(--line);
  font-size: 11.5px; font-weight: 700; color: var(--ink-3); letter-spacing: .01em;
}
.ap-row { padding-top: 14px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
.ap-row:hover { background: var(--surface-subtle); }
.ap-table > .ap-row:last-child,
.ap-panel > .ap-row:last-child { border-bottom: none; }

/* 클릭 가능한 행 아코디언 (확실한 펼침 화살표 제공) */
details.ap-details {
  border-bottom: 1px solid var(--line);
  transition: background .15s ease;
}
details.ap-details:last-child { border-bottom: none; }
details.ap-details.is-muted > summary.ap-row { opacity: 0.72; }
details.ap-details.is-muted[open] > summary.ap-row { opacity: 1; }
details.ap-details > summary.ap-row {
  list-style: none;
  cursor: pointer;
  user-select: none;
  border-bottom: none;
}
details.ap-details > summary.ap-row::-webkit-details-marker { display: none; }
details.ap-details > summary.ap-row:hover { background: #f8fafc; }
details.ap-details[open] > summary.ap-row {
  background: #f0f7ff;
  border-bottom: 1px solid var(--line);
}
.ap-chev {
  display: inline-block; width: 14px; font-size: 11px; color: var(--ink-3);
  transition: transform .16s ease; margin-right: 4px;
}
details.ap-details[open] .ap-chev { transform: rotate(90deg); color: var(--blue); }
.ap-detail-body {
  padding: 16px 20px;
  background: #f8fafc;
}

.ap-table > .ap-panel-h { background: var(--surface); }
.ap-group {
  display: flex; align-items: center; gap: 8px; padding: 8px 18px;
  background: #f1f5f9; border-bottom: 1px solid var(--line);
  font-size: 12px; font-weight: 700; color: var(--ink-2);
}
.ap-group .n { color: var(--ink-3); font-weight: 600; }

.ap-route { font-size: 14.5px; font-weight: 700; color: var(--ink); letter-spacing: .01em; display: flex; align-items: center; }
.ap-route .arw { color: var(--ink-3); margin: 0 4px; font-weight: 400; }
.ap-id {
  font-family: var(--font-mono); font-size: 11px; font-weight: 500;
  color: var(--ink-3); letter-spacing: .04em; margin-top: 4px; padding-left: 18px;
}
.ap-sub { font-size: 12px; color: var(--ink-3); margin-top: 4px; line-height: 1.5; }
.ap-sub b { color: var(--ink-2); font-weight: 600; }

/* 조건 · 일정 셀 */
.ap-planline { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.ap-plan { font-size: 14px; font-weight: 700; color: var(--ink); letter-spacing: -.01em; }
.ap-flight {
  display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap;
  font-size: 12px; margin-top: 6px;
}
.ap-flight .lb {
  color: var(--ink-3); font-weight: 700; font-size: 11px;
  background: var(--surface-2); padding: 1px 6px; border-radius: 4px;
}
.ap-flight .tm { font-size: 13px; font-weight: 600; color: var(--ink); }
.ap-flight .tm .arw { color: var(--ink-3); margin: 0 4px; font-weight: 400; }
.ap-flight .tm .pd {
  color: var(--danger); font-size: 11px; font-weight: 700;
  margin-left: 2px; vertical-align: super;
}
.ap-flight .air { color: var(--ink-3); }
.ap-cell-price { text-align: right; }
.ap-price {
  font-family: var(--font-mono); font-size: 19px; font-weight: 700;
  color: var(--ink); white-space: nowrap; letter-spacing: -.02em;
}
.ap-price .cur {
  font-family: var(--font-sans); font-size: 11px; color: var(--ink-3);
  font-weight: 600; margin-left: 3px;
}
.ap-cell-verdict { display: flex; justify-content: flex-end; }
.ap-verdict-inline { display: none; margin-top: 4px; justify-content: flex-end; }
.ap-nodata { font-size: 11.5px; color: var(--ink-3); }

.ap-trend { font-size: 12px; font-weight: 700; white-space: nowrap; margin-top: 3px; }
.ap-trend.down { color: var(--ok); }
.ap-trend.up { color: var(--danger); }
.ap-trend.flat { color: var(--ink-3); font-weight: 600; }

/* 배지 */
.ap-badge {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 3px 8px; border-radius: 6px;
  font-size: 11px; font-weight: 700; line-height: 1.4; white-space: nowrap;
}
.ap-badge.ok { background: rgba(5, 150, 105, 0.11); color: #047857; }
.ap-badge.teal { background: rgba(13, 148, 136, 0.12); color: #0f766e; }
.ap-badge.warn { background: rgba(217, 119, 6, 0.12); color: #92400e; }
.ap-badge.danger { background: rgba(220, 38, 38, 0.10); color: #b91c1c; }
.ap-badge.mute { background: var(--surface-2); color: var(--ink-3); }
.ap-badge.navy { background: var(--navy); color: #fff; }
.ap-badge.line { background: var(--surface); border: 1px solid var(--line); color: var(--ink-2); font-weight: 600; }

.ap-link {
  font-size: 12px; font-weight: 600; color: var(--blue) !important;
  text-decoration: none !important;
}
.ap-link:hover { text-decoration: underline !important; }
.ap-action-chip {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 12px; font-weight: 600; padding: 5px 11px; border-radius: 7px;
  text-decoration: none !important; white-space: nowrap;
  border: 1px solid var(--line); background: var(--surface); color: var(--ink-2) !important;
  transition: border-color .12s ease, background .12s ease;
}
.ap-action-chip:hover { border-color: var(--blue); color: var(--blue) !important; background: #fff; }
.ap-action-chip.primary {
  background: var(--navy); border-color: var(--navy); color: #fff !important;
}
.ap-action-chip.primary:hover { background: var(--navy-hover); color: #fff !important; }

/* 조건 관리 카드 ------------------------------------------------------- */
.ap-wcard-head {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  flex-wrap: wrap;
}
.ap-wcard-route {
  font-size: 15px; font-weight: 800; color: var(--ink);
  display: inline-flex; align-items: center; gap: 7px; flex-wrap: wrap;
}
.ap-wcard-meta {
  font-size: 12.5px; color: var(--ink-3); margin-top: 5px; line-height: 1.6;
}
.ap-wcard-meta b { color: var(--ink-2); font-weight: 600; }

/* 항공편 결과 행 -------------------------------------------------------- */
.ap-offers {
  background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--r-box); box-shadow: var(--shadow-xs); overflow: hidden;
}
.ap-offer {
  display: grid; grid-template-columns: 54px 190px minmax(0, 1fr) 120px 168px;
  align-items: center; gap: 16px; padding: 14px 18px;
  border-bottom: 1px solid var(--line);
}
.ap-offers > .ap-offer:last-child,
.ap-panel > .ap-offer:last-child { border-bottom: none; }
.ap-offer:hover { background: var(--surface-subtle); }
.ap-rank {
  font-family: var(--font-mono); font-size: 11.5px; font-weight: 700;
  color: var(--ink-3); background: var(--surface-2);
  border-radius: 6px; padding: 4px 0; text-align: center;
}
.ap-rank.is-best { background: var(--navy); color: #fff; }
.ap-times {
  font-family: var(--font-mono); font-size: 19px; font-weight: 700;
  color: var(--ink); white-space: nowrap; letter-spacing: -.02em;
}
.ap-times .arw { color: var(--ink-3); font-size: 13px; margin: 0 6px; }
.ap-offer .d {
  font-family: var(--font-mono); font-size: 11.5px; color: var(--ink-3);
  font-weight: 500; margin-top: 3px;
}
.ap-air { display: flex; align-items: center; gap: 9px; min-width: 0; }
.ap-air .nm {
  font-size: 13.5px; font-weight: 600; color: var(--ink-2);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ap-logos { display: inline-flex; gap: 3px; flex: 0 0 auto; }
.ap-logos img {
  border-radius: 5px; border: 1px solid var(--line);
  background: #fff; object-fit: contain;
}

/* 왕복 항공권 결과 카드 (출국/귀국 2줄 레이아웃) ----------------------- */
.ap-offer-round {
  display: grid; grid-template-columns: 48px minmax(0, 1fr) 156px;
  align-items: center; gap: 14px; padding: 12px 18px;
  border-bottom: 1px solid var(--line);
}
.ap-legs-box { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.ap-leg-item { display: flex; align-items: center; gap: 10px; font-size: 13px; flex-wrap: wrap; }
.ap-leg-tag {
  font-size: 11px; font-weight: 700; padding: 2px 7px;
  border-radius: 5px; white-space: nowrap; flex: 0 0 auto;
}
.ap-leg-tag.dep { background: rgba(15, 41, 66, 0.09); color: #0f2942; }
.ap-leg-tag.ret { background: rgba(13, 148, 136, 0.12); color: #0f766e; }
.ap-air-mini { display: inline-flex; align-items: center; gap: 6px; min-width: 110px; flex: 0 0 auto; }
.ap-air-mini .nm { font-size: 12.5px; font-weight: 600; color: var(--ink-2); white-space: nowrap; }
.ap-offer-round .ap-times { font-size: 15.5px; font-weight: 700; }
.ap-offer-round .d { font-family: var(--font-mono); font-size: 11.5px; color: var(--ink-3); margin-top: 0; }
.ap-leg-stops { margin-left: auto; }
.ap-flight-round { display: flex; flex-direction: column; gap: 3px; }
.ap-flight-round .ap-fl-row { display: flex; align-items: center; gap: 6px; }

/* 좌측 필터 패널 · 차트 카드 -------------------------------------------- */
.st-key-ap_chart,
.st-key-ap_filters {
  background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--r-box); box-shadow: var(--shadow-xs);
  padding: 18px !important;
}
.ap-panel-title {
  font-size: 12px; font-weight: 700; color: var(--ink-3);
  letter-spacing: .02em; margin: 2px 0 8px;
}
.ap-kv {
  display: flex; justify-content: space-between; gap: 10px; padding: 8px 0;
  border-bottom: 1px solid var(--line); font-size: 12.5px; color: var(--ink-3);
}
.ap-kv:last-child { border-bottom: none; }
.ap-kv b { color: var(--ink); font-weight: 600; text-align: right; }

/* 차트 하단 요약 -------------------------------------------------------- */
.ap-figures {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr));
  border-top: 1px solid var(--line);
}
.ap-panel > .ap-figures { border-top: none; }
.ap-figure { padding: 14px 18px; border-right: 1px solid var(--line); }
.ap-figure:last-child { border-right: none; }
.ap-figure .k {
  font-size: 11.5px; color: var(--ink-3); font-weight: 600; letter-spacing: .01em;
}
.ap-figure .v {
  font-family: var(--font-mono); font-size: 21px; font-weight: 700;
  color: var(--ink); margin-top: 5px; white-space: nowrap;
}
.ap-figure .v .cur {
  font-family: var(--font-sans); font-size: 11px;
  color: var(--ink-3); font-weight: 600; margin-left: 3px;
}
.ap-figure-none { font-family: var(--font-sans); font-size: 15px; color: var(--ink-3); font-weight: 500; }

/* 일반 표 (알림 기록 등) ------------------------------------------------ */
.ap-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.ap-scroll .ap-simple { min-width: 780px; }
.ap-simple { width: 100%; border-collapse: collapse; }
.ap-simple th {
  background: var(--surface-subtle); border-bottom: 1px solid var(--line);
  padding: 10px 16px; text-align: left;
  font-size: 11.5px; font-weight: 700; color: var(--ink-3); letter-spacing: .01em;
}
.ap-simple td {
  padding: 12px 16px; border-bottom: 1px solid var(--line);
  font-size: 13px; color: var(--ink-2); vertical-align: top;
}
.ap-simple tr:last-child td { border-bottom: none; }
.ap-simple tbody tr:hover { background: var(--surface-subtle); }
.ap-simple td.num { text-align: right; }

/* Streamlit 위젯 -------------------------------------------------------- */
.stButton button, .stFormSubmitButton button, .stLinkButton a, .stDownloadButton button {
  border-radius: var(--r-ctl) !important;
  border: 1px solid var(--line) !important;
  background: var(--surface) !important;
  color: var(--ink-2) !important;
  font-weight: 600 !important;
  box-shadow: var(--shadow-xs) !important;
  min-height: 36px !important;
  padding: 4px 14px !important;
  transition: border-color .14s ease, background .14s ease, color .14s ease;
}
.stButton button:hover, .stFormSubmitButton button:hover, .stLinkButton a:hover {
  border-color: var(--line-strong) !important; background: var(--surface-subtle) !important; color: var(--ink) !important;
}
.stButton button p, .stFormSubmitButton button p, .stLinkButton a p, .stDownloadButton button p {
  font-size: 12.5px !important; font-weight: 600 !important;
}
button[kind="primary"], button[kind="primaryFormSubmit"],
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {
  background: var(--navy) !important; border-color: var(--navy) !important; color: #fff !important;
}
button[kind="primary"]:hover, button[kind="primaryFormSubmit"]:hover,
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover {
  background: var(--navy-hover) !important; border-color: var(--navy-hover) !important; color: #fff !important;
}
.stButton button:disabled { opacity: 0.48 !important; cursor: not-allowed !important; }

.stTextInput input, .stTextArea textarea, .stNumberInput input, .stDateInput input {
  border-radius: var(--r-ctl) !important;
  font-size: 13px !important;
}
.stTextInput input::placeholder, .stTextArea textarea::placeholder {
  font-size: 12.5px !important; color: var(--ink-3) !important;
}
.stNumberInput input, .stDateInput input { font-family: var(--font-mono) !important; font-size: 13px !important; }
[data-baseweb="select"] > div { border-radius: var(--r-ctl) !important; min-height: 36px !important; font-size: 13px !important; }
[data-baseweb="input"] { border-radius: var(--r-ctl) !important; min-height: 36px !important; font-size: 13px !important; }

/* 가로형 라디오 → 깔끔한 세그먼트 탭 */
div[data-testid="stRadio"] > div[role="radiogroup"] {
  background: var(--surface-2) !important;
  padding: 4px !important;
  border-radius: 10px !important;
  gap: 4px !important;
  display: inline-flex !important;
  flex-wrap: wrap !important;
  border: 1px solid var(--line) !important;
}
div[data-testid="stRadio"] label[data-baseweb="radio"] {
  background: transparent !important;
  padding: 6px 14px !important;
  border-radius: 7px !important;
  border: none !important;
  margin: 0 !important;
  cursor: pointer !important;
  transition: all .15s ease !important;
}
div[data-testid="stRadio"] label[data-baseweb="radio"]:hover {
  background: rgba(255, 255, 255, 0.85) !important;
}
div[data-testid="stRadio"] label[data-baseweb="radio"] > div:first-child,
div[data-testid="stRadio"] label[data-baseweb="radio"] input[type="radio"] {
  display: none !important;
}
div[data-testid="stRadio"] label[data-baseweb="radio"] p,
div[data-testid="stRadio"] label[data-baseweb="radio"] span {
  font-size: 13px !important;
  font-weight: 600 !important;
  color: var(--ink-2) !important;
  margin: 0 !important;
  white-space: nowrap !important;
}
div[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) {
  background: var(--navy) !important;
  box-shadow: 0 1px 4px rgba(15, 41, 66, 0.22) !important;
}
div[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) p,
div[data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) span {
  color: #ffffff !important;
  font-weight: 700 !important;
}

/* 빈 상태 카드 */
.ap-empty-card {
  background: var(--surface);
  border: 1px dashed var(--line-strong);
  border-radius: var(--r-box);
  padding: 36px 24px;
  text-align: center;
  margin: 12px 0;
}
.ap-empty-icon { font-size: 36px; margin-bottom: 10px; }
.ap-empty-title { font-size: 15.5px; font-weight: 700; color: var(--ink); margin-bottom: 6px; }
.ap-empty-desc { font-size: 13px; color: var(--ink-3); line-height: 1.55; max-width: 480px; margin: 0 auto; }

/* 테두리 컨테이너(st.container(border=True)) 카드 톤 통일 */
[data-testid="stVerticalBlockBorderWrapper"] {
  border-color: var(--line) !important;
  border-radius: var(--r-box) !important;
  background: var(--surface) !important;
  box-shadow: var(--shadow-xs);
}

[data-testid="stForm"] {
  border: 1px solid var(--line) !important; border-radius: var(--r-box) !important;
  background: var(--surface); padding: 20px 22px !important; box-shadow: var(--shadow-xs);
}
[data-testid="stExpander"] {
  border: 1px solid var(--line) !important; border-radius: var(--r-box) !important;
  background: var(--surface); box-shadow: none; overflow: hidden;
}
[data-testid="stExpander"] summary { font-size: 13px; font-weight: 600; color: var(--ink-2); }
[data-testid="stAlert"] { border-radius: var(--r-box) !important; }
[data-testid="stAlert"] p { font-size: 13px !important; }
[data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: var(--r-box); overflow: hidden; }
[data-testid="stCaptionContainer"] p { font-size: 12.5px !important; color: var(--ink-3) !important; }
hr { border-color: var(--line) !important; }

.stApp h2, .stApp h3, .stApp h4 { color: var(--ink); letter-spacing: -.02em; font-weight: 700; }
.ap-section {
  font-size: 13.5px; font-weight: 700; color: var(--ink); letter-spacing: -.01em;
  margin: 18px 0 10px; padding-bottom: 7px; border-bottom: 1px solid var(--line);
}
.ap-note { font-size: 12.5px; color: var(--ink-3); line-height: 1.65; margin-top: 10px; }

/* 반응형 --------------------------------------------------------------- */
@media (max-width: 1120px) {
  .st-key-ap_tabs [data-testid="stPageLink"] a,
  .ap-tab-active { padding: 0 9px !important; font-size: 12.5px !important; }
  .ap-thead, .ap-row { grid-template-columns: 136px minmax(0, 1fr) 96px 112px 88px 92px; gap: 10px; }
}
@media (max-width: 1023px) {
  .ap-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ap-tile:nth-child(2) { border-right: none; }
  .ap-tile:nth-child(3), .ap-tile:nth-child(4) { border-top: 1px solid var(--line); }
  .ap-tile .s { display: none; }
  .ap-figures { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ap-figure:nth-child(2) { border-right: none; }
  .ap-figure:nth-child(3), .ap-figure:nth-child(4) { border-top: 1px solid var(--line); }
  .ap-titlebar { flex-direction: column; align-items: flex-start; gap: 10px; }
  .ap-titlebar-side { width: 100%; justify-content: space-between; align-items: center; }
  .ap-metablock-inline { align-items: flex-start; }
  .st-key-ap_tabs {
    width: 100%; min-width: 0; overflow-x: auto;
    justify-content: flex-start; scrollbar-width: none;
  }
  .st-key-ap_tabs::-webkit-scrollbar { display: none; }
}
@media (max-width: 900px) {
  section[data-testid="stMain"] [data-testid="stHorizontalBlock"] { flex-wrap: wrap !important; }
  section[data-testid="stMain"] [data-testid="stColumn"] {
    flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important;
  }
  .ap-brand-name { display: none; }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important; gap: 6px;
  }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stColumn"]:first-child {
    flex: 0 0 34px !important; width: 34px !important; min-width: 34px !important;
  }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stColumn"]:nth-child(2) {
    flex: 1 1 auto !important; width: auto !important; min-width: 0 !important;
  }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stColumn"]:last-child {
    flex: 0 0 auto !important; width: auto !important; min-width: 0 !important;
  }
  .ap-thead, .ap-row { grid-template-columns: 120px minmax(0, 1fr) 104px 86px; gap: 8px; padding: 12px 12px; }
  .ap-c-spark, .ap-c-verdict { display: none !important; }
  .ap-verdict-inline { display: flex; }
  .ap-offer { grid-template-columns: 36px 130px minmax(0, 1fr) 120px; gap: 8px; padding: 10px 12px; }
  .ap-offer .ap-c-stops { display: none !important; }
  .ap-offer-round { grid-template-columns: 36px minmax(0, 1fr) 120px; gap: 8px; padding: 10px 12px; }
  .ap-times { font-size: 15px; }
}
@media (max-width: 640px) {
  /* 휴대폰: 1줄 = 로고 + 상태, 2줄~ = 메뉴 4칸 격자 (가로 스크롤·겹침 없음) */
  .st-key-ap_nav { padding: 8px 10px; }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important; row-gap: 8px !important; column-gap: 6px !important;
  }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stColumn"]:first-child { order: 1; }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stColumn"]:last-child {
    order: 2; margin-left: auto;
  }
  .st-key-ap_nav.st-key-ap_nav [data-testid="stColumn"]:nth-child(2) {
    order: 3; flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important;
  }
  .st-key-ap_nav.st-key-ap_nav .st-key-ap_tabs {
    display: grid !important; grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 4px !important; overflow: visible; width: 100%;
  }
  .st-key-ap_tabs > [data-testid="stElementContainer"] { width: 100% !important; min-width: 0; }
  .st-key-ap_tabs [data-testid="stMarkdown"],
  .st-key-ap_tabs [data-testid="stMarkdownContainer"],
  .st-key-ap_tabs [data-testid="stPageLink"] { width: 100%; }
  .st-key-ap_tabs [data-testid="stPageLink"] a,
  .ap-tab-active {
    width: 100%; justify-content: center; height: 34px;
    padding: 0 4px !important; font-size: 12.5px !important;
    background: var(--surface-subtle) !important;
  }
  .ap-tab-active { background: var(--navy) !important; }
  .st-key-ap_tabs [data-testid="stPageLink"] a p,
  .st-key-ap_tabs [data-testid="stPageLink"] a span { font-size: 12.5px !important; }
  /* Streamlit 마크다운의 음수 하단 여백(-1rem) 때문에 로고·상태 칸 높이가
     실제보다 작게 잡혀 아래 메뉴 줄과 겹치던 문제 방지 */
  .st-key-ap_nav [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
  .block-container { padding-top: 8px !important; padding-left: 14px !important; padding-right: 14px !important; }
  .ap-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .ap-tile { padding: 7px 10px; }
  .ap-tile .v { font-size: 14.5px; }
  .ap-thead, .ap-row { grid-template-columns: minmax(0, 1fr) 96px; gap: 6px; }
  .ap-c-route, .ap-c-spark, .ap-c-verdict, .ap-c-link { display: none !important; }
  .ap-offer { grid-template-columns: minmax(0, 1fr) 105px; }
  .ap-offer > *:first-child, .ap-offer .ap-c-stops { display: none !important; }
  .ap-offer-round { grid-template-columns: minmax(0, 1fr) 105px; }
  .ap-offer-round > *:first-child { display: none !important; }
}
@media (max-width: 370px) {
  /* iPhone SE 등 좁은 화면: '항공편 조회'가 칸 안에 들어가도록 */
  .st-key-ap_tabs [data-testid="stPageLink"] a,
  .ap-tab-active { padding: 0 2px !important; font-size: 11.5px !important; letter-spacing: -.03em; }
  .st-key-ap_tabs [data-testid="stPageLink"] a p,
  .st-key-ap_tabs [data-testid="stPageLink"] a span { font-size: 11.5px !important; letter-spacing: -.03em; }
}
</style>
"""


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# 캐시된 리소스
# ---------------------------------------------------------------------------
@st.cache_resource
def get_db() -> Database:
    db = Database(config.DB_PATH)
    db.init_schema()
    return db


@st.cache_resource(show_spinner=False)
def _gemini_for(api_key: str) -> GeminiService:
    """API 키별로 인스턴스를 분리해 캐시한다 (키가 바뀌면 새 인스턴스)."""
    return GeminiService()


def get_gemini() -> GeminiService:
    return _gemini_for(config.GEMINI_API_KEY or "")


@st.cache_resource
def _provider_for(serpapi_key: str) -> FlightProvider:
    if serpapi_key:
        return SerpApiFlightsProvider(serpapi_key)
    return GoogleFlightsProvider()


def get_provider() -> FlightProvider:
    return _provider_for(config.SERPAPI_API_KEY or "")


# ---------------------------------------------------------------------------
# GitHub 동기화
# ---------------------------------------------------------------------------
def _replace_local_db(data: bytes) -> None:
    p = Path(config.DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)


SYNC_MAX_ATTEMPTS = 3
_SYNC_FLASH_KEY = "_sync_flash"


def _set_sync_flash(level: str, msg: str) -> None:
    """rerun 뒤에도 사라지지 않는 동기화 알림을 세션에 보관한다."""
    try:
        st.session_state[_SYNC_FLASH_KEY] = {"level": level, "msg": msg}
    except Exception:  # noqa: BLE001
        pass


def _format_sync_error(exc: Exception, stage: str) -> str:
    raw = str(exc)
    if "401" in raw or "Bad credentials" in raw:
        return (
            "GitHub 토큰(`GITHUB_TOKEN`)이 만료되었거나 올바르지 않아 동기화에 실패했습니다 (401 Bad credentials). "
            "GitHub에서 새 토큰을 발급해 Streamlit Cloud의 **Manage app → Settings → Secrets**에서 "
            "`GITHUB_TOKEN` 값을 갱신해 주세요. (또는 **설정** 탭에서 새 토큰을 임시 입력해 바로 적용할 수 있습니다.)"
        )
    if "403" in raw or "Resource not accessible" in raw:
        return (
            "GitHub 토큰 권한이 부족해 동기화에 실패했습니다 (403). "
            "토큰에 저장소 쓰기 권한(`Contents: Read and write` 또는 Classic `repo`)이 있는지 확인해 주세요."
        )
    return f"{stage} ({raw})"


def edit_with_sync(edit_fn, commit_msg: str) -> bool:
    """원격 DB 최신본 기준으로 편집 후 GitHub에 커밋 (미설정 시 로컬만 수정).

    반환값:
        True  - 로컬 저장 및 원격 동기화 완료 (또는 로컬 전용 모드)
        False - 원격 동기화 실패/충돌 (경고 메시지는 rerun 후에도 유지됨)
    """
    if not github_sync.ready() or not hasattr(github_sync, "fetch_remote_db"):
        edit_fn(get_db())  # 로컬 전용 모드
        return True

    fetch_fn = getattr(github_sync, "fetch_remote_db_strict", github_sync.fetch_remote_db)

    with st.spinner("변경 사항을 저장하고 GitHub에 동기화하고 있습니다..."):
        for attempt in range(1, SYNC_MAX_ATTEMPTS + 1):
            try:
                remote = fetch_fn()
            except Exception as exc:  # noqa: BLE001
                _set_sync_flash(
                    "error" if ("401" in str(exc) or "Bad credentials" in str(exc)) else "warning",
                    _format_sync_error(exc, "원격 GitHub DB를 읽어오지 못해 동기화를 중단하였습니다."),
                )
                return False

            if remote.data is not None:
                _replace_local_db(remote.data)
                get_db.clear()
            elif attempt > 1:
                _set_sync_flash(
                    "warning",
                    "원격 저장소를 다시 읽지 못해 동기화를 중단하였습니다. 잠시 후 다시 시도하여 주십시오.",
                )
                return False

            edit_fn(get_db())

            try:
                github_sync.commit_db_bytes(
                    Path(config.DB_PATH).read_bytes(), commit_msg, expected_sha=remote.sha
                )
                return True
            except github_sync.RemoteChanged:
                if attempt >= SYNC_MAX_ATTEMPTS:
                    _set_sync_flash(
                        "warning",
                        f"자동 감시와 시점이 겹쳐 {SYNC_MAX_ATTEMPTS}회 재시도 후에도 저장소에 반영하지 못하였습니다. "
                        "잠시 후 다시 시도하여 주십시오.",
                    )
                    return False
            except Exception as exc:  # noqa: BLE001
                _set_sync_flash(
                    "error" if ("401" in str(exc) or "Bad credentials" in str(exc)) else "warning",
                    _format_sync_error(exc, "로컬에는 저장되었으나 GitHub 동기화에 실패하였습니다."),
                )
                return False
    return False


def sync_begin() -> str | None:
    """수동 조회 전에 원격 최신 DB로 로컬을 맞추고 기준 SHA를 반환한다."""
    if not github_sync.ready():
        return None
    remote = github_sync.fetch_remote_db()
    if remote.data is not None:
        _replace_local_db(remote.data)
        get_db.clear()
    return remote.sha


def sync_commit(commit_msg: str, base_sha: str | None) -> str:
    """수동 조회 결과 DB를 저장소에 커밋한다."""
    if not github_sync.ready():
        return "local"
    try:
        github_sync.commit_db_bytes(
            Path(config.DB_PATH).read_bytes(), commit_msg, expected_sha=base_sha
        )
        return "ok"
    except github_sync.RemoteChanged:
        return "conflict"
    except Exception as exc:  # noqa: BLE001
        return f"error: {exc}"


def sync_note(code: str) -> str | None:
    """sync_commit 결과를 사용자 메시지에 덧붙일 문장으로 바꾼다 (없으면 None)."""
    if code == "conflict":
        return ("다만 자동 감시와 시점이 겹쳐 이번 조회 이력은 저장소에 반영되지 "
                f"않았습니다. 다음 자동 주기({CHECK_INTERVAL_TEXT})에 다시 수집됩니다.")
    if code.startswith("error"):
        return f"다만 저장소 반영에는 실패하였습니다. ({code[7:]})"
    return None


# ---------------------------------------------------------------------------
# 접근 제어 (같은 브라우저 90일 자동 로그인 + 브라우저 비밀번호 자동완성)
# ---------------------------------------------------------------------------
_AUTH_FLAG = "_authenticated"
_AUTH_TOKEN = "_auth_token"
_AUTH_COOKIE = "afw_auth"
_AUTH_STORAGE_KEY = "afw_auth_token"
_AUTH_PERSIST_DAYS = 90
_AUTH_PERSIST_PENDING = "_auth_persist_pending"
_AUTH_CLEAR_PENDING = "_auth_clear_pending"
_AUTH_PERSISTED_ONCE = "_auth_persisted_once"


def _window_token(day: date) -> str:
    """해당 날짜에 유효한 단기 접속 토큰 (URL 공유·호환용, 당일+전일)."""
    pw = config.get_secret("APP_PASSWORD") or ""
    return hmac.new(pw.encode(), f"afw-auth:{day.isoformat()}".encode(),
                    hashlib.sha256).hexdigest()[:24]


def _persistent_token_sig(day: date) -> str:
    pw = config.get_secret("APP_PASSWORD") or ""
    return hmac.new(pw.encode(), f"afw-persist:{day.isoformat()}".encode(),
                    hashlib.sha256).hexdigest()[:28]


def _issue_persistent_token(day: date | None = None) -> str:
    """같은 브라우저 자동 로그인용 90일 무상태 HMAC 토큰 (비밀번호 변경 시 즉시 무효)."""
    d = day or date.today()
    return f"p.{d.isoformat()}.{_persistent_token_sig(d)}"


def _issue_auth_token() -> str:
    """로그인 성공 시 URL(?t=)에 실을 토큰. 당일+전일 유효(24~48시간)."""
    return _window_token(date.today())


def _token_valid(tok: str | None) -> bool:
    if not tok:
        return False
    t = str(tok).strip()
    # 1) 90일 장기 브라우저 토큰: p.<YYYY-MM-DD>.<sig>
    if t.startswith("p."):
        parts = t.split(".")
        if len(parts) != 3:
            return False
        issued = safe_date(parts[1])
        if issued is None:
            return False
        age = (date.today() - issued).days
        if age < -1 or age > _AUTH_PERSIST_DAYS:
            return False
        return hmac.compare_digest(parts[2], _persistent_token_sig(issued))
    # 2) 단기 토큰 (당일 + 전일)
    return any(
        hmac.compare_digest(t, _window_token(date.today() - timedelta(days=off)))
        for off in (0, 1)
    )


def auth_enabled() -> bool:
    return False if stale_config_reason() else bool(config.auth_enabled())


def config_default(key: str) -> str | None:
    return None if stale_config_reason() else config.default_for(key)


def auth_qs(prefix: str = "?") -> str:
    if not config.auth_enabled():
        return ""
    tok = st.session_state.get(_AUTH_TOKEN)
    return f"{prefix}t={tok}" if tok else ""


_REQUIRED_CONFIG_ATTRS = ("auth_enabled", "check_password", "default_for", "runtime_info")


def stale_config_reason() -> str | None:
    missing = [a for a in _REQUIRED_CONFIG_ATTRS if not hasattr(config, a)]
    return ", ".join(missing) if missing else None


def _keep_token_in_url() -> None:
    tok = st.session_state.get(_AUTH_TOKEN)
    if tok and "t" not in st.query_params:
        try:
            st.query_params["t"] = tok
        except Exception:  # noqa: BLE001
            pass


def _cookie_token() -> str | None:
    """Streamlit 요청 헤더의 브라우저 쿠키(afw_auth)에서 토큰을 읽는다."""
    try:
        cookies = getattr(getattr(st, "context", None), "cookies", None)
        if cookies and _AUTH_COOKIE in cookies:
            return str(cookies[_AUTH_COOKIE]).strip() or None
    except Exception:  # noqa: BLE001
        return None
    return None


def _render_auth_js(script: str) -> None:
    """보이지 않는 0px iframe으로 브라우저 쿠키·localStorage 동기화 스크립트를 실행한다."""
    try:
        import streamlit.components.v1 as components

        components.html(f"<script>{script}</script>", height=0, width=0)
    except Exception:  # noqa: BLE001
        pass


def _persist_browser_token_js(tok: str) -> None:
    """같은 브라우저의 cookie + localStorage 모두에 장기 로그인 토큰을 저장한다."""
    import json as _json

    tok_js = _json.dumps(tok)
    key_js = _json.dumps(_AUTH_STORAGE_KEY)
    ck_js = _json.dumps(_AUTH_COOKIE)
    max_age = _AUTH_PERSIST_DAYS * 86400
    _render_auth_js(f"""
    (function() {{
      var tok = {tok_js};
      var key = {key_js};
      var ck = {ck_js};
      var isHttps = (location.protocol === "https:");
      var attrs = "; path=/; max-age={max_age}" + (isHttps ? "; SameSite=None; Secure" : "; SameSite=Lax");
      function save(w) {{
        try {{ w.localStorage.setItem(key, tok); }} catch (e) {{}}
        try {{ w.sessionStorage.removeItem("afw_auto_tried"); }} catch (e) {{}}
        try {{ w.document.cookie = ck + "=" + encodeURIComponent(tok) + attrs; }} catch (e) {{}}
      }}
      save(window);
      try {{ if (window.parent && window.parent !== window) save(window.parent); }} catch (e) {{}}
    }})();
    """)


def _clear_browser_token_js() -> None:
    """로그아웃 또는 무효 토큰 정리 시 cookie + localStorage에서 토큰을 제거한다."""
    import json as _json

    key_js = _json.dumps(_AUTH_STORAGE_KEY)
    ck_js = _json.dumps(_AUTH_COOKIE)
    _render_auth_js(f"""
    (function() {{
      var key = {key_js};
      var ck = {ck_js};
      var isHttps = (location.protocol === "https:");
      var attrs = "; path=/; max-age=0" + (isHttps ? "; SameSite=None; Secure" : "; SameSite=Lax");
      function wipe(w) {{
        try {{ w.localStorage.removeItem(key); }} catch (e) {{}}
        try {{ w.sessionStorage.removeItem("afw_auto_tried"); }} catch (e) {{}}
        try {{ w.document.cookie = ck + "=" + attrs; }} catch (e) {{}}
      }}
      wipe(window);
      try {{ if (window.parent && window.parent !== window) wipe(window.parent); }} catch (e) {{}}
    }})();
    """)


def _autologin_and_autofill_js() -> None:
    """미인증 방문 시 localStorage/쿠키 토큰으로 자동 로그인하고, 입력창 자동완성 속성을 보강한다."""
    import json as _json

    key_js = _json.dumps(_AUTH_STORAGE_KEY)
    ck_js = _json.dumps(_AUTH_COOKIE)
    max_age = _AUTH_PERSIST_DAYS * 86400
    _render_auth_js(f"""
    (function() {{
      var key = {key_js};
      var ck = {ck_js};
      function readCookie(doc) {{
        try {{
          var m = (doc.cookie || "").match(new RegExp("(?:^|; )" + ck + "=([^;]*)"));
          return m ? decodeURIComponent(m[1]) : "";
        }} catch (e) {{ return ""; }}
      }}
      function getStored() {{
        var targets = [];
        try {{ if (window.parent && window.parent !== window) targets.push(window.parent); }} catch (e) {{}}
        targets.push(window);
        for (var i = 0; i < targets.length; i++) {{
          try {{
            var v = targets[i].localStorage.getItem(key);
            if (v) return v;
          }} catch (e) {{}}
          var cv = readCookie(targets[i].document);
          if (cv) return cv;
        }}
        return "";
      }}
      var targetWin = window;
      try {{ if (window.parent && window.parent !== window) targetWin = window.parent; }} catch (e) {{}}

      var tok = getStored();
      if (tok) {{
        var tried = "";
        try {{ tried = targetWin.sessionStorage.getItem("afw_auto_tried") || ""; }} catch (e) {{}}
        if (tried !== tok) {{
          try {{ targetWin.sessionStorage.setItem("afw_auto_tried", tok); }} catch (e) {{}}
          // 1) 쿠키 복구
          try {{
            var isHttps = (targetWin.location.protocol === "https:");
            var attrs = "; path=/; max-age={max_age}" + (isHttps ? "; SameSite=None; Secure" : "; SameSite=Lax");
            targetWin.document.cookie = ck + "=" + encodeURIComponent(tok) + attrs;
          }} catch (e) {{}}
          // 2) sandbox(allow-top-navigation 미허용)에서도 동작하도록 history.replaceState + popstate + 자동 로그인 입력 전달
          try {{
            var u = new URL(targetWin.location.href);
            if (u.searchParams.get("t") !== tok) {{
              u.searchParams.set("t", tok);
              targetWin.history.replaceState(null, "", u.toString());
              targetWin.dispatchEvent(new targetWin.PopStateEvent("popstate"));
            }}
          }} catch (e) {{}}
          // 3) 숨겨진 토큰 전달 입력창을 통해 Streamlit 백엔드에 즉시 전달 (iframe sandbox 완전 호환)
          function submitStoredToken() {{
            try {{
              var doc = targetWin.document;
              var wrap = doc.querySelector(".st-key-afw_auto_box");
              if (!wrap) return false;
              var inp = wrap.querySelector("input");
              var btn = wrap.querySelector("button");
              if (!inp || !btn) return false;
              var setter = Object.getOwnPropertyDescriptor(targetWin.HTMLInputElement.prototype, "value").set;
              setter.call(inp, tok);
              inp.dispatchEvent(new targetWin.Event("input", {{ bubbles: true }}));
              inp.dispatchEvent(new targetWin.Event("change", {{ bubbles: true }}));
              setTimeout(function() {{ btn.click(); }}, 60);
              return true;
            }} catch (e) {{ return false; }}
          }}
          if (!submitStoredToken()) {{
            setTimeout(submitStoredToken, 180);
            setTimeout(submitStoredToken, 450);
          }}
          return;
        }}
      }}
      // 브라우저 비밀번호 관리자 자동입력이 안정적으로 동작하도록 password input 속성 보강
      function enhancePw() {{
        try {{
          var doc = targetWin.document;
          var pw = doc.querySelector('input[type="password"]');
          if (pw) {{
            if (!pw.getAttribute("name")) pw.setAttribute("name", "password");
            pw.setAttribute("autocomplete", "current-password");
          }}
        }} catch (e) {{}}
      }}
      enhancePw();
      setTimeout(enhancePw, 250);
    }})();
    """)


def logout() -> None:
    """현재 브라우저의 자동 로그인 토큰과 세션을 모두 해제한다."""
    st.session_state.pop(_AUTH_FLAG, None)
    st.session_state.pop(_AUTH_TOKEN, None)
    st.session_state.pop(_AUTH_PERSIST_PENDING, None)
    st.session_state.pop(_AUTH_PERSISTED_ONCE, None)
    st.session_state[_AUTH_CLEAR_PENDING] = True
    try:
        if "t" in st.query_params:
            del st.query_params["t"]
    except Exception:  # noqa: BLE001
        pass


def authenticated() -> bool:
    if stale_config_reason():
        return True
    if not config.auth_enabled():
        return True
    if st.session_state.get(_AUTH_CLEAR_PENDING):
        return False
    if st.session_state.get(_AUTH_FLAG):
        _keep_token_in_url()
        if st.session_state.pop(_AUTH_PERSIST_PENDING, False):
            _persist_browser_token_js(st.session_state[_AUTH_TOKEN])
        return True

    # 1) URL 토큰 확인 (북마크 또는 재접속)
    url_token = st.query_params.get("t")
    if _token_valid(url_token):
        fresh_tok = _issue_persistent_token()
        st.session_state[_AUTH_FLAG] = True
        st.session_state[_AUTH_TOKEN] = fresh_tok
        _keep_token_in_url()
        if not st.session_state.get(_AUTH_PERSISTED_ONCE):
            st.session_state[_AUTH_PERSISTED_ONCE] = True
            _persist_browser_token_js(fresh_tok)
        return True

    # 2) 브라우저 쿠키 확인 (서버 사이드 즉시 인증 — 로그인 화면 깜빡임 없음)
    ck_token = _cookie_token()
    if _token_valid(ck_token):
        fresh_tok = _issue_persistent_token()
        st.session_state[_AUTH_FLAG] = True
        st.session_state[_AUTH_TOKEN] = fresh_tok
        _keep_token_in_url()
        if ck_token != fresh_tok and not st.session_state.get(_AUTH_PERSISTED_ONCE):
            st.session_state[_AUTH_PERSISTED_ONCE] = True
            _persist_browser_token_js(fresh_tok)
        return True

    return False


def require_auth() -> None:
    if authenticated():
        return

    # 방금 로그아웃했거나 URL에 만료/불일치 토큰이 들어온 경우 브라우저 저장 토큰을 정리한다
    invalid_url_tok = st.query_params.get("t")
    cleared_now = bool(st.session_state.pop(_AUTH_CLEAR_PENDING, False))

    # localStorage 자동 로그인 브리지 (화면에는 보이지 않도록 숨김)
    st.markdown(
        "<style>.st-key-afw_auto_box{position:fixed;left:-9999px;top:-9999px;"
        "width:1px;height:1px;overflow:hidden;opacity:0;}</style>",
        unsafe_allow_html=True,
    )
    with st.container(key="afw_auto_box"):
        auto_tok = st.text_input("auto_tok", key="_afw_auto_tok", label_visibility="collapsed")
        auto_go = st.button("auto_go", key="_afw_auto_go")

    if auto_go and auto_tok:
        if _token_valid(auto_tok):
            fresh_tok = _issue_persistent_token()
            st.session_state[_AUTH_FLAG] = True
            st.session_state[_AUTH_TOKEN] = fresh_tok
            st.session_state[_AUTH_PERSIST_PENDING] = True
            st.session_state[_AUTH_PERSISTED_ONCE] = True
            try:
                st.query_params["t"] = fresh_tok
            except Exception:  # noqa: BLE001
                pass
            st.rerun()
        else:
            cleared_now = True

    if cleared_now or invalid_url_tok:
        _clear_browser_token_js()
        if invalid_url_tok:
            try:
                del st.query_params["t"]
            except Exception:  # noqa: BLE001
                pass
    else:
        # 쿠키가 막힌 브라우저에서도 localStorage로 자동 로그인 + 비밀번호 자동완성 보강
        _autologin_and_autofill_js()

    st.markdown(
        '<div style="max-width:380px;margin:13vh auto 18px;text-align:center;">'
        '<div style="display:inline-grid;place-items:center;width:44px;height:44px;border-radius:11px;'
        'background:linear-gradient(135deg,#0f2942,#0284c7);margin-bottom:12px;">'
        f'{_MARK_SVG}</div>'
        '<div style="font-size:21px;font-weight:800;color:#0f172a;letter-spacing:-.02em;">Airplane Fare Watch</div>'
        '<div style="font-size:13px;color:#556274;margin-top:6px;">'
        '접근하려면 비밀번호를 입력하여 주십시오.</div></div>',
        unsafe_allow_html=True,
    )
    _, mid, _ = st.columns([1, 1.25, 1])
    with mid:
        with st.form("login_form", border=True):
            pw = st.text_input(
                "비밀번호",
                type="password",
                autocomplete="current-password",
                label_visibility="collapsed",
                placeholder="비밀번호 입력",
            )
            remember = st.checkbox("이 브라우저에서 자동 로그인 유지 (90일)", value=True)
            ok = st.form_submit_button("입장하기", type="primary", width="stretch")
        if ok:
            if config.check_password(pw):
                tok = _issue_persistent_token() if remember else _issue_auth_token()
                st.session_state[_AUTH_FLAG] = True
                st.session_state[_AUTH_TOKEN] = tok
                if remember:
                    st.session_state[_AUTH_PERSIST_PENDING] = True
                    st.session_state[_AUTH_PERSISTED_ONCE] = True
                try:
                    st.query_params["t"] = tok
                except Exception:  # noqa: BLE001
                    pass
                st.rerun()
            else:
                st.error("비밀번호가 올바르지 않습니다.")
    st.stop()


def mask(v: str | None) -> str:
    if not v:
        return "미설정"
    return f"설정됨 ({len(str(v))}자)"


# ---------------------------------------------------------------------------
# 서식 헬퍼
# ---------------------------------------------------------------------------
def safe_date(value: str | None) -> date | None:
    """'YYYY-MM-DD' 문자열을 date로. 값이 없거나 형식이 깨졌으면 None."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def is_expired(w: WatchCondition, ref_today: date | None = None) -> bool:
    """출발일이 오늘보다 이전(만료)인지 판별."""
    dep = safe_date(w.depart_date)
    if dep is None:
        return False
    return dep < (ref_today or date.today())


def watch_matches(w: WatchCondition, query: str | None, country: str | None = "전체") -> bool:
    """대시보드·추이·조건 관리 페이지가 공유하는 검색/국가 필터."""
    info = airport_info(w.destination)
    if country and country != "전체" and info["country"] != country:
        return False
    q = (query or "").strip().lower()
    if not q:
        return True
    terms = (
        w.origin, w.destination, w.label or "", w.route_label or "",
        info.get("city") or "", info.get("country") or "",
        watch_code(w),
    )
    return any(q in t.lower() for t in terms)


def num(v: Any, digits: int = 0, dash: str = "—") -> str:
    if v is None:
        return dash
    try:
        return f"{float(v):,.{digits}f}"
    except (TypeError, ValueError):
        return dash


def ts(value: str | None, dash: str = "기록 없음") -> str:
    if not value:
        return dash
    return str(value).replace("T", " ")[:16]


# ---------------------------------------------------------------------------
# 셸 (헤더 · 타이틀 바 · 유틸리티 바)
# ---------------------------------------------------------------------------
_MARK_SVG = (
    '<svg width="16" height="16" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg" '
    'aria-hidden="true"><path d="M2.4 13.9 21.2 4.8l-3.4 6.9-4.5 1.1-2.9 5.6-2 .5.4-4.7'
    '-4.7 1.2-1.7-1.5Z" fill="#ffffff"/></svg>'
)


def engine_state() -> dict[str, Any]:
    tg, gh, gm, sp = (
        config.telegram_ready(),
        github_sync.ready(),
        config.gemini_ready(),
        config.serpapi_ready(),
    )
    base = {"telegram": tg, "github": gh, "gemini": gm, "serpapi": sp}
    if tg and gh:
        return {**base, "dot": "dot-ok", "label": "감시 가동", "ready": True}
    if tg or gh:
        return {**base, "dot": "dot-warn", "label": "일부 연동", "ready": False}
    return {**base, "dot": "dot-idle", "label": "로컬 모드", "ready": False}


def render_header(active: str) -> None:
    """상단 헤더 (로고 · 페이지 탭 · 감시 상태)."""
    eng = engine_state()
    with st.container(key="ap_nav"):
        left, mid, right = st.columns([2.5, 7.7, 1.8], vertical_alignment="center")
        with left:
            st.markdown(
                f'<a href="/{auth_qs("?")}" target="_self" class="ap-brand">'
                f'<span class="ap-mark">{_MARK_SVG}</span>'
                f'<span class="ap-brand-name">{PRODUCT_NAME}</span></a>',
                unsafe_allow_html=True,
            )
        with mid:
            with st.container(key="ap_tabs"):
                for key, label, path in NAV:
                    if key == active:
                        st.markdown(f'<div class="ap-tab-active">{label}</div>',
                                    unsafe_allow_html=True)
                    else:
                        st.page_link(path, label=label)
        with right:
            st.markdown(
                f'<div class="ap-status">'
                f'<span class="ap-pill"><span class="ap-dot {eng["dot"]}"></span>'
                f'{eng["label"]}</span></div>',
                unsafe_allow_html=True,
            )


def boot(active: str, page_title: str) -> None:
    """모든 페이지의 첫 호출 - 페이지 설정 · 디자인 시스템 · 상단 헤더."""
    _reload_app_if_changed()
    st.set_page_config(
        page_title=f"{page_title} · {PRODUCT_SUB}",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    inject_css()

    stale = stale_config_reason()
    if stale:
        st.error(
            "**실행 중인 설정 모듈이 배포된 코드보다 오래되었습니다.** "
            f"(누락: `{stale}`)\n\n"
            "**[Manage app] → [⋮] → [Reboot app]** 으로 완전히 재시작하여 주십시오."
        )

    require_auth()
    render_header(active)

    # 직전 rerun에서 발생한 GitHub 동기화 경고/오류가 있으면 놓치지 않고 표시
    sync_flash = st.session_state.pop(_SYNC_FLASH_KEY, None)
    if sync_flash:
        lvl = sync_flash.get("level", "warning")
        (st.error if lvl == "error" else st.warning)(sync_flash["msg"])


def page_header(
    eyebrow: str,
    title: str,
    desc: str,
    meta_label: str | None = None,
    meta_value: str | None = None,
    cta_label: str | None = None,
    cta_href: str | None = None,
    attached: bool = True,
) -> None:
    """페이지 타이틀 바."""
    esc = html.escape
    side_parts = []
    if meta_label:
        side_parts.append(
            f'<div class="ap-metablock-inline"><span class="k">{esc(meta_label)}</span>'
            f'<span class="v mono">{esc(meta_value or "—")}</span></div>'
        )
    if cta_label and cta_href:
        internal = cta_href.startswith("/")
        target = ' target="_self"' if internal else ' target="_blank" rel="noopener"'
        href = cta_href + (auth_qs("&" if "?" in cta_href else "?") if internal else "")
        side_parts.append(f'<a class="ap-cta" href="{href}"{target}>{esc(cta_label)}</a>')
    side_html = f'<div class="ap-titlebar-side">{"".join(side_parts)}</div>' if side_parts else ""

    st.markdown(
        f'<div class="ap-titlebar{"" if attached else " solo"}">'
        f'<div class="ap-title-left">'
        f'<div class="ap-title-top">'
        f'<span class="ap-eyebrow-badge">{esc(eyebrow)}</span>'
        f'<h1 class="ap-title">{esc(title)}</h1>'
        f'</div>'
        f'<p class="ap-desc-inline">{esc(desc)}</p>'
        f'</div>{side_html}</div>',
        unsafe_allow_html=True,
    )


def util_bar():
    return st.container(key="ap_util")


def active_filters(values: list[Any], neutral: tuple[str, ...] = ("전체",)) -> list[str]:
    picked: list[str] = []
    for v in values:
        text = str(v).strip() if v is not None else ""
        if text and text not in neutral:
            picked.append(text)
    return picked


def filter_title(label: str, picked: list[str]) -> str:
    return f"🔎 {label}" + (f"  ·  {'  ·  '.join(picked)}" if picked else "")


@contextmanager
def filter_box(*state_keys: str, label: str = "검색 · 필터",
               neutral: tuple[str, ...] = ("전체",)):
    picked = active_filters([st.session_state.get(k) for k in state_keys], neutral)
    with st.container(key="ap_filterbox"):
        with st.expander(filter_title(label, picked), expanded=bool(picked)):
            yield


def section(label: str) -> None:
    st.markdown(f'<div class="ap-section">{html.escape(label)}</div>', unsafe_allow_html=True)


def tiles(items: list[dict[str, Any]]) -> None:
    """초슬림 1줄 KPI 요약 바."""
    default_icons = ["🛫", "🎯", "🔔", "⏱️"]
    cells = []
    for idx, it in enumerate(items):
        icon = it.get("icon") or (default_icons[idx % len(default_icons)])
        unit = f'<span class="u">{html.escape(it["unit"])}</span>' if it.get("unit") else ""
        sub_txt = str(it["sub"]) if it.get("sub") else ""
        title_attr = f' title="{html.escape(sub_txt)}"' if sub_txt else ""
        cells.append(
            f'<div class="ap-tile"{title_attr}>'
            f'<div class="ap-tile-head">'
            f'<span class="ico">{icon}</span>'
            f'<span class="k">{html.escape(it["label"])}</span>'
            f'</div>'
            f'<div class="ap-tile-val">'
            f'<span class="v">{it["value"]}{unit}</span>'
            f'</div>'
            f'</div>'
        )
    st.markdown(f'<div class="ap-tiles">{"".join(cells)}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# 입력 변환 헬퍼
# ---------------------------------------------------------------------------
def prefill_form(d: dict) -> None:
    """초안 dict를 상세 직접 입력 위젯 상태에 안전하게 주입한다 (과거 날짜 자동 보정)."""
    today = date.today()
    st.session_state["f_label"] = d.get("label") or ""
    origin = (d.get("origin") or "ICN").strip().upper()
    dest = (d.get("destination") or "DAD").strip().upper()

    orig_choice = choice_from_code(origin)
    dest_choice = choice_from_code(dest)
    st.session_state["f_origin"] = origin
    st.session_state["f_dest"] = dest
    st.session_state["f_origin_sel"] = orig_choice
    st.session_state["f_dest_sel"] = dest_choice
    if orig_choice.startswith("DIRECT"):
        st.session_state["f_orig_direct"] = origin
    if dest_choice.startswith("DIRECT"):
        st.session_state["f_dest_direct"] = dest

    st.session_state["f_trip"] = "왕복" if d.get("trip_type") == "round" else "편도"

    dep_d = safe_date(d.get("depart_date"))
    if dep_d is None or dep_d < today:
        dep_d = today + timedelta(days=14)
    st.session_state["f_depart"] = dep_d

    ret_d = safe_date(d.get("return_date"))
    if ret_d is None or ret_d <= dep_d:
        ret_d = dep_d + timedelta(days=3)
    st.session_state["f_return"] = ret_d

    st.session_state["f_adults"] = max(1, min(9, int(d.get("adults") or 1)))
    cur = (d.get("currency") or "KRW").upper()
    st.session_state["f_currency"] = cur if cur in CURRENCIES else "KRW"
    st.session_state["f_target"] = float(d.get("target_price") or 0)
    hf, ht = d.get("dep_hour_from"), d.get("dep_hour_to")
    st.session_state["f_depfrom"] = "제한없음" if hf is None else f"{int(hf):02d}시"
    st.session_state["f_depto"] = "제한없음" if ht is None else f"{int(ht):02d}시"
    rf, rt = d.get("ret_hour_from"), d.get("ret_hour_to")
    st.session_state["f_retfrom"] = "제한없음" if rf is None else f"{int(rf):02d}시"
    st.session_state["f_retto"] = "제한없음" if rt is None else f"{int(rt):02d}시"
    ms = d.get("max_stops")
    st.session_state["f_stops"] = {None: "전체", 0: "직항만", 1: "직항+1회경유"}.get(ms, "전체")


def hour_value(sel: str) -> int | None:
    return None if sel == "제한없음" else int(sel.replace("시", ""))


def hour_index(hour: int | None) -> int:
    return 0 if hour is None else HOUR_OPTIONS.index(f"{hour:02d}시")


def stops_value(sel: str) -> int | None:
    return {"전체": None, "직항만": 0, "직항+1회경유": 1}.get(sel)


def stops_index(max_stops: int | None) -> int:
    return {None: 0, 0: 1, 1: 2}.get(max_stops, 0)


def currency_index(currency: str | None) -> int:
    return CURRENCIES.index(currency) if currency in CURRENCIES else 0


def validate_watch_input(
    origin: str, dest: str, trip: str,
    depart: date, ret: date | None,
    dep_from_v: int | None, dep_to_v: int | None,
    ret_from_v: int | None, ret_to_v: int | None,
) -> list[str]:
    """등록·수정 폼 공통 입력 검증. 오류 메시지 목록을 반환합니다."""
    errors: list[str] = []
    if not re.fullmatch(r"[A-Z]{3}", origin or ""):
        errors.append("출발 공항 코드는 IATA 3글자여야 합니다. (예: ICN)")
    if not re.fullmatch(r"[A-Z]{3}", dest or ""):
        errors.append("도착 공항 코드는 IATA 3글자여야 합니다. (예: NRT)")
    if origin and dest and origin == dest:
        errors.append("출발지와 도착지가 같습니다.")
    if trip == "왕복" and ret and ret <= depart:
        errors.append("오는 날은 가는 날 이후여야 합니다.")
    if dep_from_v is not None and dep_to_v is not None and dep_from_v > dep_to_v:
        errors.append("출발 시간대 범위가 올바르지 않습니다. (이후 ≤ 까지)")
    if (trip == "왕복" and ret_from_v is not None and ret_to_v is not None
            and ret_from_v > ret_to_v):
        errors.append("귀국 시간대 범위가 올바르지 않습니다. (이후 ≤ 까지)")
    return errors


def stops_text(w: WatchCondition) -> str:
    return {None: "경유 무관", 0: "직항만", 1: "직항+1회경유"}.get(w.max_stops, "경유 무관")


def time_window_parts(hf: int | None, ht: int | None) -> str:
    if hf is None and ht is None:
        return "시간대 무관"
    parts = []
    if hf is not None:
        parts.append(f"{hf:02d}시부터")
    if ht is not None:
        parts.append(f"{ht:02d}시까지")
    return " ~ ".join(parts)


def time_window_text_w(w: WatchCondition) -> str:
    return time_window_parts(w.dep_hour_from, w.dep_hour_to)


def ret_window_text_w(w: WatchCondition) -> str:
    return time_window_parts(w.ret_hour_from, w.ret_hour_to)


def draft_to_watch(d: dict) -> WatchCondition:
    """초안 dict → 기본 규칙이 적용된 감시 조건."""
    return WatchCondition(
        label=d.get("label") or "",
        origin=d["origin"],
        destination=d["destination"],
        trip_type=d.get("trip_type") or "one-way",
        depart_date=d["depart_date"],
        return_date=d.get("return_date"),
        adults=int(d.get("adults") or 1),
        currency=d.get("currency") or "KRW",
        target_price=d.get("target_price"),
        dep_hour_from=d.get("dep_hour_from"),
        dep_hour_to=d.get("dep_hour_to"),
        ret_hour_from=d.get("ret_hour_from"),
        ret_hour_to=d.get("ret_hour_to"),
        max_stops=d.get("max_stops"),
        drop_percent=DEFAULT_DROP,
        percentile=DEFAULT_PCTILE,
        cooldown_hours=DEFAULT_COOLDOWN,
    )


# ---------------------------------------------------------------------------
# 표현 컴포넌트
# ---------------------------------------------------------------------------
def logo_urls(codes: list[str]) -> list[str]:
    return [LOGO_URL.format(code=c.upper()) for c in (codes or []) if c]


def logos_html(codes: list[str], size: int = 22) -> str:
    imgs = [
        f'<img src="{url}" width="{size}" height="{size}" '
        f'loading="lazy" alt="">'
        for url in logo_urls(codes)[:3]
    ]
    return f'<span class="ap-logos">{"".join(imgs)}</span>' if imgs else ""


def deal_text(deal: dict[str, Any]) -> str:
    return str(deal.get("label") or "").rstrip("!")


def deal_badge_html(deal: dict[str, Any]) -> str:
    cls, dot = LEVEL_STYLE.get(deal.get("level", "unknown"), LEVEL_STYLE["unknown"])
    return (f'<span class="ap-badge {cls}"><span class="ap-dot {dot}"></span>'
            f'{html.escape(deal_text(deal))}</span>')


def trend_html(trend_pct: float | None) -> str:
    if trend_pct is None:
        return '<span class="ap-trend flat">비교 기준 없음</span>'
    if trend_pct < -0.05:
        return f'<span class="ap-trend down mono">▼ {abs(trend_pct):.1f}%</span>'
    if trend_pct > 0.05:
        return f'<span class="ap-trend up mono">▲ {trend_pct:.1f}%</span>'
    return '<span class="ap-trend flat">변동 없음</span>'


def sparkline_svg(history: list[dict[str, Any]], width: int = 104, height: int = 32) -> str:
    vals = [float(h["price"]) for h in (history or []) if h.get("price") is not None]
    if len(vals) < 2:
        return '<span class="ap-nodata">데이터 부족</span>'
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1.0
    n, pad = len(vals), 4.0
    pts = [
        (pad + i / (n - 1) * (width - pad * 2),
         height - pad - (v - lo) / rng * (height - pad * 2))
        for i, v in enumerate(vals)
    ]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"{pts[0][0]:.1f},{height} {line} {pts[-1][0]:.1f},{height}"
    lx, ly = pts[-1]
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="최근 {n}회 가격 추이">'
        f'<polygon points="{area}" fill="rgba(2,132,199,.12)"/>'
        f'<polyline points="{line}" fill="none" stroke="#0369a1" stroke-width="1.7" '
        f'stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="2.8" fill="#0f2942"/></svg>'
    )


def flights_search_url(w: WatchCondition) -> str:
    from urllib.parse import quote

    q = f"Flights from {w.origin} to {w.destination} on {w.depart_date}"
    if w.trip_type == "round" and w.return_date:
        q += f" return {w.return_date}"
    return f"https://www.google.com/travel/flights?q={quote(q)}"


def skyscanner_search_url(w: WatchCondition) -> str:
    orig = (w.origin or "").lower().strip()
    dest = (w.destination or "").lower().strip()
    dep_yy = (w.depart_date or "").replace("-", "")[2:8]
    adults = max(1, int(w.adults or 1))
    direct_param = "&preferdirects=true" if w.max_stops == 0 else ""

    if w.trip_type == "round" and w.return_date:
        ret_yy = w.return_date.replace("-", "")[2:8]
        return (
            f"https://www.skyscanner.co.kr/transport/flights/{orig}/{dest}/{dep_yy}/{ret_yy}/"
            f"?adultsv2={adults}&cabinclass=economy{direct_param}&rtn=1"
        )
    return (
        f"https://www.skyscanner.co.kr/transport/flights/{orig}/{dest}/{dep_yy}/"
        f"?adultsv2={adults}&cabinclass=economy{direct_param}&rtn=0"
    )


def watch_code(w: WatchCondition) -> str:
    return f"WT-{(w.id or 0):03d}"


def route_title(w: WatchCondition) -> str:
    return w.label or destination_label(w.destination)


def schedule_text(w: WatchCondition) -> str:
    return w.depart_date + (f" ~ {w.return_date}" if w.return_date else "")


def schedule_compact(w: WatchCondition) -> str:
    if not w.return_date:
        return w.depart_date
    ret = w.return_date
    if ret[:4] == w.depart_date[:4]:
        ret = ret[5:]
    return f"{w.depart_date} ~ {ret}"


def _window_short(hf: int | None, ht: int | None) -> str:
    if hf is None and ht is None:
        return "전체 시간"
    if hf is not None and ht is not None:
        return f"{hf:02d}~{ht:02d}시"
    if hf is not None:
        return f"{hf:02d}시 이후"
    return f"{ht:02d}시 이전"


def _time_window_short(w: WatchCondition) -> str:
    return _window_short(w.dep_hour_from, w.dep_hour_to)


def watch_table_header() -> str:
    return ('<div class="ap-thead">'
            '<div class="ap-c-route">노선</div>'
            '<div class="ap-c-cond">조건 · 일정</div>'
            '<div class="ap-c-spark">30일 추이</div>'
            '<div class="ap-c-price ap-cell-price">현재가</div>'
            '<div class="ap-c-verdict ap-cell-verdict">판정</div>'
            '<div class="ap-c-link" style="text-align:right;">바로가기</div></div>')


def _fmt_leg_time(dep_str: str, arr_str: str) -> tuple[str, str, str]:
    dep_t = dep_str[-5:] if len(dep_str) >= 5 else "--:--"
    arr_t = arr_str[-5:] if len(arr_str) >= 5 else "--:--"
    plus_html = ""
    if len(dep_str) >= 10 and len(arr_str) >= 10 and dep_str[:10] != arr_str[:10]:
        try:
            days = (date.fromisoformat(arr_str[:10]) - date.fromisoformat(dep_str[:10])).days
            if days > 0:
                plus_html = f'<span class="pd">+{days}</span>'
        except ValueError:
            pass
    return dep_t, arr_t, plus_html


def flight_time_html(offers: list[dict[str, Any]], w: WatchCondition) -> str:
    esc = html.escape
    o = offers[0] if offers else None
    dep = str((o or {}).get("departure") or "")
    if not o or len(dep) < 5:
        return '<div class="ap-flight"><span class="ap-nodata">운항 시각 정보 없음</span></div>'

    dep_t, arr_t, plus = _fmt_leg_time(dep, str(o.get("arrival") or ""))
    airline = esc(str(o.get("airline") or "").strip())
    air = f'<span class="air">{airline}</span>' if airline else ""

    ret_dep = str(o.get("return_departure") or "")
    if w.trip_type == "round" and len(ret_dep) >= 5:
        ret_dep_t, ret_arr_t, ret_plus = _fmt_leg_time(ret_dep, str(o.get("return_arrival") or ""))
        ret_airline = esc(str(o.get("return_airline") or "").strip())
        ret_air = f'<span class="air">{ret_airline}</span>' if ret_airline else ""

        return (
            f'<div class="ap-flight ap-flight-round">'
            f'<div class="ap-fl-row">'
            f'<span class="lb">가는편</span>'
            f'<span class="tm mono">{esc(dep_t)}<span class="arw">→</span>{esc(arr_t)}{plus}</span>{air}'
            f'</div>'
            f'<div class="ap-fl-row">'
            f'<span class="lb" style="background:rgba(13,148,136,.12);color:#0f766e;">오는편</span>'
            f'<span class="tm mono">{esc(ret_dep_t)}<span class="arw">→</span>{esc(ret_arr_t)}{ret_plus}</span>{ret_air}'
            f'</div>'
            f'</div>'
        )

    return (f'<div class="ap-flight"><span class="lb">최저가편</span>'
            f'<span class="tm mono">{esc(dep_t)}<span class="arw">→</span>'
            f'{esc(arr_t)}{plus}</span>{air}</div>')


def watch_expandable_row_html(w: WatchCondition, d: dict[str, Any]) -> str:
    """감시 조건 1건을 클릭 시 상세 내용이 펼쳐지는 아코디언 행으로 렌더링."""
    esc = html.escape
    stats, deal, offers = d["stats"], d["deal"], d.get("offers") or []
    search_url = flights_search_url(w)
    sky_url = skyscanner_search_url(w)
    expired = is_expired(w)

    badges = [
        '<span class="ap-badge line">왕복</span>' if w.trip_type == "round"
        else '<span class="ap-badge line">편도</span>',
        f'<span class="ap-badge line">{esc(stops_text(w))}</span>',
    ]
    if expired:
        badges.append('<span class="ap-badge warn"><span class="ap-dot dot-warn"></span>출발일 경과</span>')
    elif not w.active:
        badges.append('<span class="ap-badge mute"><span class="ap-dot dot-idle"></span>감시 중지</span>')

    detail = [f'<span class="mono">{esc(schedule_compact(w))}</span>',
              f'출발 {esc(_time_window_short(w))}']
    if w.trip_type == "round" and (w.ret_hour_from is not None or w.ret_hour_to is not None):
        detail.append(f'귀국 {esc(_window_short(w.ret_hour_from, w.ret_hour_to))}')
    if w.adults > 1:
        detail.append(f'성인 {w.adults}명')
    detail.append(f'목표 <span class="mono">{num(w.target_price)}</span>'
                  if w.target_price else "목표 미설정")

    figures = [
        ("현재 최저가", num(stats.get("last")), w.currency),
        ("30일 최저", num(stats.get("min")), w.currency),
        ("30일 평균", num(stats.get("avg")), w.currency),
        ("첫 관측가", num(w.first_seen_price or stats.get("first")), w.currency),
    ]
    fig_cells = "".join(
        f'<div class="ap-figure"><div class="k">{k}</div>'
        f'<div class="v">{v}<span class="cur">{cur}</span></div></div>'
        for k, v, cur in figures
    )
    figures_html = f'<div class="ap-panel" style="margin-bottom:12px;"><div class="ap-figures">{fig_cells}</div></div>'

    filter_tags = [
        f"<b>노선</b> {w.origin} → {w.destination}",
        f"<b>일정</b> {schedule_text(w)}",
        f"<b>출발</b> {time_window_text_w(w)}",
    ]
    if w.trip_type == "round":
        filter_tags.append(f"<b>귀국</b> {ret_window_text_w(w)}")
    filter_tags += [
        f"<b>경유</b> {stops_text(w)}",
        f"<b>인원</b> 성인 {w.adults}명",
        f"<b>목표가</b> {num(w.target_price)} {w.currency}" if w.target_price else "<b>목표가</b> 미설정",
    ]
    qs = auth_qs("&")
    filters_html = (
        f'<div style="display:flex;justify-content:space-between;align-items:center;background:#ffffff;'
        f'border:1px solid var(--line);padding:10px 14px;border-radius:9px;margin-bottom:12px;flex-wrap:wrap;gap:10px;">'
        f'<div style="font-size:12.5px;color:#334155;line-height:1.7;">{" · ".join(filter_tags)}</div>'
        f'<div style="display:flex;gap:6px;flex-wrap:wrap;">'
        f'<a href="/flights?watch={w.id}{qs}" target="_self" class="ap-action-chip">🔍 항공편 조회</a>'
        f'<a href="/trend?watch={w.id}{qs}" target="_self" class="ap-action-chip">📈 가격 추이</a>'
        f'<a href="/watches?edit={w.id}{qs}" target="_self" class="ap-action-chip primary">✏️ 수정 · 관리</a>'
        f'</div></div>'
    )

    if not offers:
        offers_html = (
            '<div class="ap-panel" style="margin-bottom:4px;">'
            '<div class="ap-panel-h">항공편 조회 결과</div>'
            '<div class="ap-empty">조회된 항공편 기록이 없습니다.</div></div>'
        )
    else:
        offers_rows = "".join(
            offer_row_html(o, w.currency, search_url, rank, sky_url=sky_url)
            for rank, o in enumerate(offers[:5])
        )
        offers_html = (
            f'<div class="ap-panel" style="margin-bottom:4px;">'
            f'<div class="ap-panel-h">최근 조회 항공편 목록'
            f'<span class="n">{len(offers):,}건 중 상위 5건 · {ts(offers[0]["checked_at"])} 기준</span></div>'
            f'{offers_rows}</div>'
        )

    dest_info = airport_info(w.destination)
    flag = dest_info.get("flag") or "✈️"
    muted_cls = " is-muted" if (not w.active or expired) else ""

    return f"""
<details class="ap-details{muted_cls}">
  <summary class="ap-row" title="클릭하여 상세 항공편 및 가격 요약 펼치기">
    <div class="ap-c-route">
      <div class="ap-route mono"><span class="ap-chev">▸</span><span style="font-size:15px;margin-right:4px;">{flag}</span>{esc(w.origin)}<span class="arw">→</span>{esc(w.destination)}</div>
      <div class="ap-id">{esc(watch_code(w))}</div>
    </div>
    <div class="ap-c-cond">
      <div class="ap-planline">
        <span class="ap-plan">{esc(route_title(w))}</span>{"".join(badges)}
      </div>
      <div class="ap-sub">{" · ".join(detail)}</div>
      {flight_time_html(offers, w)}
    </div>
    <div class="ap-c-spark">{sparkline_svg(d['history'])}
      <div class="ap-sub" style="margin-top:2px;">관측 {stats.get('count', 0)}회</div>
    </div>
    <div class="ap-c-price ap-cell-price">
      <div class="ap-price">{num(stats.get('last'))}<span class="cur">{esc(w.currency)}</span></div>
      {trend_html(deal.get('trend_pct'))}
      <div class="ap-verdict-inline">{deal_badge_html(deal)}</div>
    </div>
    <div class="ap-c-verdict ap-cell-verdict">{deal_badge_html(deal)}</div>
    <div class="ap-c-link" style="text-align:right;white-space:nowrap;">
      <a class="ap-link" href="{esc(search_url)}" target="_blank" rel="noopener">구글 ↗</a>
      <span style="color:#cbd5e1;margin:0 4px;">·</span>
      <a class="ap-link" href="{esc(sky_url)}" target="_blank" rel="noopener">스카이 ↗</a>
    </div>
  </summary>
  <div class="ap-detail-body">
    {figures_html}
    {filters_html}
    {offers_html}
  </div>
</details>"""


def offer_row_html(o: dict[str, Any], currency: str, search_url: str, rank: int, sky_url: str = "") -> str:
    """항공편 1건을 결과 행으로 렌더링 (편도 및 왕복 2단 지원)."""
    esc = html.escape
    dep = str(o.get("departure") or "-")
    arr = str(o.get("arrival") or "-")
    dep_t, arr_t, plus = _fmt_leg_time(dep, arr)
    dep_date = dep[:10] if len(dep) >= 10 else ""
    stops = int(o.get("stops") or 0)
    stops_badge = ('<span class="ap-badge ok"><span class="ap-dot dot-ok"></span>직항</span>'
                   if stops == 0 else
                   f'<span class="ap-badge warn"><span class="ap-dot dot-warn"></span>'
                   f'경유 {stops}회</span>')
    rank_badge = ('<div class="ap-rank is-best">최저</div>' if rank == 0
                  else f'<div class="ap-rank">{rank + 1:02d}</div>')

    links = [f'<a class="ap-link" href="{esc(search_url)}" target="_blank" rel="noopener">구글 ↗</a>']
    if sky_url:
        links.append(f'<a class="ap-link" href="{esc(sky_url)}" target="_blank" rel="noopener">스카이 ↗</a>')
    links_html = ' <span style="color:#cbd5e1;">·</span> '.join(links)

    ret_dep = str(o.get("return_departure") or "")
    if len(ret_dep) >= 5 or o.get("return_airline"):
        ret_arr = str(o.get("return_arrival") or "-")
        ret_dep_t, ret_arr_t, ret_plus = _fmt_leg_time(ret_dep, ret_arr)
        ret_date = ret_dep[:10] if len(ret_dep) >= 10 else ""
        ret_stops = int(o.get("return_stops") or 0)
        ret_stops_badge = ('<span class="ap-badge ok"><span class="ap-dot dot-ok"></span>직항</span>'
                           if ret_stops == 0 else
                           f'<span class="ap-badge warn"><span class="ap-dot dot-warn"></span>'
                           f'경유 {ret_stops}회</span>')
        out_stops_badge = ('<span class="ap-badge ok"><span class="ap-dot dot-ok"></span>직항</span>'
                           if stops == 0 else
                           f'<span class="ap-badge warn"><span class="ap-dot dot-warn"></span>'
                           f'경유 {stops}회</span>')

        return f"""
<div class="ap-offer ap-offer-round">
  {rank_badge}
  <div class="ap-legs-box">
    <div class="ap-leg-item">
      <span class="ap-leg-tag dep">가는편</span>
      <div class="ap-air-mini">{logos_html(o.get('airline_codes') or [], size=20)}
        <span class="nm">{esc(o.get('airline') or '항공사 미상')}</span></div>
      <div class="ap-times mono">{esc(dep_t)}<span class="arw">→</span>{esc(arr_t)}{plus}</div>
      <div class="d">{esc(dep_date)}</div>
      <div class="ap-leg-stops">{out_stops_badge}</div>
    </div>
    <div class="ap-leg-item">
      <span class="ap-leg-tag ret">오는편</span>
      <div class="ap-air-mini">{logos_html(o.get('return_airline_codes') or [], size=20)}
        <span class="nm">{esc(o.get('return_airline') or '항공사 미상')}</span></div>
      <div class="ap-times mono">{esc(ret_dep_t)}<span class="arw">→</span>{esc(ret_arr_t)}{ret_plus}</div>
      <div class="d">{esc(ret_date)}</div>
      <div class="ap-leg-stops">{ret_stops_badge}</div>
    </div>
  </div>
  <div class="ap-cell-price">
    <div class="ap-price">{num(o.get('price'))}<span class="cur">{esc(currency)}</span></div>
    <div style="margin-top:5px;font-size:12px;">{links_html}</div>
  </div>
</div>"""

    return f"""
<div class="ap-offer">
  {rank_badge}
  <div>
    <div class="ap-times">{esc(dep_t)}<span class="arw">→</span>{esc(arr_t)}{plus}</div>
    <div class="d">{esc(dep_date)}</div>
  </div>
  <div class="ap-air">{logos_html(o.get('airline_codes') or [], size=24)}
    <span class="nm">{esc(o.get('airline') or '항공사 미상')}</span></div>
  <div class="ap-c-stops">{stops_badge}</div>
  <div class="ap-cell-price">
    <div class="ap-price">{num(o.get('price'))}<span class="cur">{esc(currency)}</span></div>
    <div style="margin-top:5px;font-size:12px;">{links_html}</div>
  </div>
</div>"""


# ---------------------------------------------------------------------------
# 데이터 조회 (표현용 묶음)
# ---------------------------------------------------------------------------
def load_watch_data(db: Database, w: WatchCondition) -> dict[str, Any]:
    hist = db.get_history(w.id, days=30)
    stats = db.price_stats(w.id, days=30, percentile=w.percentile, history=hist)
    offers = db.get_latest_offers(w.id)
    deal = deal_status(stats, hist)
    # 마지막 확인에서 조건에 맞는 항공편이 없었으면, 그 전에 조회된 항공편·가격을
    # 현재 결과처럼 보여 주지 않는다.
    latest_ts = offers[0].get("checked_at") if offers else None
    if w.last_checked_at and (latest_ts is None or latest_ts < w.last_checked_at):
        offers = []
        stats = dict(stats, last=None)
        deal = dict(deal, level="unknown", label="맞는 항공편 없음", trend_pct=None)
    return {
        "stats": stats,
        "history": hist,
        "deal": deal,
        "offers": offers,
    }


def watch_options(watches: list[WatchCondition]) -> dict[str, int]:
    def sort_key(w: WatchCondition) -> tuple[int, str, str, int]:
        info = airport_info(w.destination)
        return (0 if w.active else 1, info["country"], info["city"] or w.destination, w.id or 0)

    return {
        f"{watch_code(w)} · {w.origin}-{w.destination} · "
        f"{route_title(w)} · {w.depart_date}": w.id
        for w in sorted(watches, key=sort_key)
    }


def last_check_text(watches: list[WatchCondition]) -> str:
    stamps = [w.last_checked_at for w in watches if w.last_checked_at]
    return ts(max(stamps)) if stamps else "기록 없음"


def today_checked(watches: list[WatchCondition]) -> int:
    today = date.today().isoformat()
    return sum(1 for w in watches if w.last_checked_at and w.last_checked_at[:10] == today)


# ---------------------------------------------------------------------------
# 감시 조건 식별 · 중복 검사 · 복제 헬퍼
# ---------------------------------------------------------------------------
def watch_unique_key(origin: str, dest: str, depart_date: str, trip_type: str, return_date: str | None) -> tuple:
    return (
        (origin or "").strip().upper(),
        (dest or "").strip().upper(),
        (depart_date or "").strip(),
        trip_type,
        (return_date or "").strip() if trip_type == "round" else None,
    )


def find_duplicate_watch(
    watches: list[WatchCondition],
    origin: str,
    dest: str,
    depart_date: str,
    trip_type: str,
    return_date: str | None,
) -> WatchCondition | None:
    target_key = watch_unique_key(origin, dest, depart_date, trip_type, return_date)
    for w in watches:
        if watch_unique_key(w.origin, w.destination, w.depart_date, w.trip_type, w.return_date) == target_key:
            return w
    return None


def clone_watch_for_destination(
    base: WatchCondition,
    new_dest: str,
    new_label: str | None = None,
    new_target_price: float | None = None,
    new_depart_date: str | None = None,
    new_return_date: str | None = None,
) -> WatchCondition:
    """기존 WatchCondition의 일정·시간대·규칙을 유지하며 새 도착지(또는 새 일정)로 복제."""
    clean_dest = (new_dest or "").strip().upper()
    if new_label is None:
        new_label = suggest_cloned_label(base.label, base.origin, base.destination, clean_dest)

    target_price = base.target_price if new_target_price is None else new_target_price
    dep_date = new_depart_date or base.depart_date
    ret_date = (new_return_date if new_return_date is not None else base.return_date) if base.trip_type == "round" else None

    return WatchCondition(
        label=new_label,
        origin=base.origin,
        destination=clean_dest,
        trip_type=base.trip_type,
        depart_date=dep_date,
        return_date=ret_date,
        adults=base.adults,
        currency=base.currency,
        target_price=target_price,
        drop_percent=base.drop_percent,
        percentile=base.percentile,
        cooldown_hours=base.cooldown_hours,
        dep_hour_from=base.dep_hour_from,
        dep_hour_to=base.dep_hour_to,
        ret_hour_from=base.ret_hour_from if base.trip_type == "round" else None,
        ret_hour_to=base.ret_hour_to if base.trip_type == "round" else None,
        max_stops=base.max_stops,
        active=True,
    )


def render_empty_state(
    title: str,
    desc: str,
    icon: str = "✈️",
    cta_label: str | None = None,
    cta_page: str | None = None,
) -> None:
    html_content = f"""
    <div class="ap-empty-card">
      <div class="ap-empty-icon">{icon}</div>
      <div class="ap-empty-title">{html.escape(title)}</div>
      <div class="ap-empty-desc">{html.escape(desc)}</div>
    </div>
    """
    st.markdown(html_content, unsafe_allow_html=True)
    if cta_label and cta_page:
        _, bcol, _ = st.columns([1.2, 1.2, 1.2])
        with bcol:
            if st.button(cta_label, type="primary", width="stretch", key=f"empty_cta_{abs(hash(title))}"):
                st.switch_page(cta_page)
