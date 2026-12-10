"""항공권 가격 감시 콘솔 - 대시보드 (진입점).

멀티페이지 앱의 메인 스크립트입니다. 상단 헤더의 탭으로 각 페이지를 이동하며,
Streamlit Cloud 배포 시 Main file path 를 streamlit_app/app.py 로 지정하십시오.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(ROOT)):
    while _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

import streamlit as st

import shared

_NEEDS_SHARED = "2026-12-02.01"
if getattr(shared, "SHARED_REVISION", "") < _NEEDS_SHARED:
    st.error(
        "**배포된 새 코드가 아직 적용되지 않았습니다.** "
        "**[Manage app] → [⋮] → [Reboot app]** 으로 앱을 완전히 재시작하여 주십시오."
    )
    st.stop()

shared.boot("home", "대시보드")

db = shared.get_db()
watches = db.list_watches(active_only=False)

shared.page_header(
    eyebrow="Dashboard",
    title="감시 현황",
    desc=f"등록된 감시 조건 {len(watches):,}건의 최근 가격과 판정 결과를 한눈에 확인합니다.",
    meta_label="최근 감시 시각",
    meta_value=shared.last_check_text(watches),
    cta_label="+ 조건 등록",
    cta_href="/register",
)

# ---------------------------------------------------------------------------
# 유틸리티 바 - 검색 · 필터 · 전체 재조회 (데스크톱에서 바로 접근)
# ---------------------------------------------------------------------------
countries = sorted({shared.airport_info(w.destination)["country"] for w in watches})
with shared.util_bar():
    f1, f2, f3, f4 = st.columns([2.4, 1.4, 1.3, 1.4], vertical_alignment="bottom")
    sel_search = f1.text_input("검색", placeholder="도시명, 공항 코드, 라벨...", key="dash_search")
    sel_country = f2.selectbox("국가", ["전체"] + countries, key="dash_country")
    sel_state = f3.selectbox("감시 상태", ["전체", "가동", "중지"], key="dash_state")
    recheck = f4.button(
        "🔄 전체 다시 조회", width="stretch",
        type="primary" if any(w.active for w in watches) else "secondary",
        disabled=not any(w.active for w in watches),
        help="가동 중인 모든 조건의 가격을 지금 다시 조회합니다.",
    )

if recheck:
    try:
        st.cache_resource.clear()
    except Exception:
        pass

    base_sha = shared.sync_begin()
    db = shared.get_db()
    active_watches = [w for w in db.list_watches(active_only=True)]
    total_w = len(active_watches)
    prog_bar = st.progress(0, text=f"가동 중인 조건 {total_w}건 조회를 시작합니다...")
    ok_cnt, noti_cnt = 0, 0
    first_err = ""
    provider = shared.get_provider()
    gemini = shared.get_gemini()
    for idx, w in enumerate(active_watches):
        prog_bar.progress(
            (idx + 1) / max(1, total_w),
            text=f"조회 중 ({idx + 1}/{total_w}): {w.origin}→{w.destination} ({w.label or w.route_label})",
        )
        try:
            res = shared.check_watch(db, provider, gemini, w)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "error": str(exc)}
        if res.get("ok"):
            ok_cnt += 1
        elif not first_err:
            first_err = str(res.get("error") or "조회 실패")
        if res.get("notified"):
            noti_cnt += 1
    prog_bar.empty()
    sync = shared.sync_commit("chore: 수동 전체 가격 조회", base_sha) if ok_cnt else "local"
    st.session_state["dash_cycle"] = {
        "total": total_w, "ok": ok_cnt, "notified": noti_cnt,
        "sync": sync, "error": first_err,
    }
    st.rerun()

cycle = st.session_state.pop("dash_cycle", None)
if cycle:
    msg = (f"전체 {cycle['total']:,}건 중 {cycle['ok']:,}건을 조회하였습니다."
           f" 핫딜 알림 {cycle['notified']:,}건을 발송하였습니다.")
    if cycle.get("ok", 0) < cycle.get("total", 0) and cycle.get("error"):
        msg += f"\n\n실패 사유: {cycle['error']}"
    note = shared.sync_note(cycle.get("sync", "local"))
    if note:
        msg += " " + note
    (st.success if cycle["ok"] == cycle["total"] and not note else st.warning)(msg)

# ---------------------------------------------------------------------------
# 데이터 적재 & 지표 타일
# ---------------------------------------------------------------------------
data = {w.id: shared.load_watch_data(db, w) for w in watches}
notis = db.list_notifications(limit=200)

active_n = sum(1 for w in watches if w.active)
expired_n = sum(1 for w in watches if shared.is_expired(w))
best_n = sum(1 for d in data.values() if d["deal"]["level"] == "best")
checked_n = shared.today_checked(watches)

shown = [
    w for w in watches
    if shared.watch_matches(w, sel_search, sel_country)
    and (sel_state == "전체"
         or (sel_state == "가동" and w.active)
         or (sel_state == "중지" and not w.active))
]

shared.tiles([
    {"label": "감시 중인 조건", "value": f"{active_n:,}", "unit": "건",
     "sub": f"전체 {len(watches):,}건 중 가동", "icon": "🛫"},
    {"label": "최저가 구간", "value": f"{best_n:,}", "unit": "건",
     "sub": "최근 30일 이력 기준", "icon": "🎯"},
    {"label": "누적 알림 발송", "value": f"{len(notis):,}", "unit": "건",
     "sub": "텔레그램 발송 기록", "icon": "🔔"},
    {"label": "오늘 확인", "value": f"{checked_n:,}/{active_n:,}", "unit": "건",
     "sub": f"자동 감시 {shared.CHECK_INTERVAL_TEXT} 주기", "icon": "⏱️"},
])

# 레거시 ?edit=<id> 파라미터 리다이렉트 처리
legacy_edit = st.query_params.get("edit")
if legacy_edit:
    try:
        st.session_state["edit_watch_id"] = int(legacy_edit)
    except (TypeError, ValueError):
        pass
    try:
        del st.query_params["edit"]
    except KeyError:
        pass
    st.switch_page("pages/4_watches.py")

flash = st.session_state.pop("dash_watch_flash", None)
if flash:
    (st.success if flash.get("ok", True) else st.error)(flash["msg"])

# 출발일이 지난 조건이 있고 활성 조건이 없을 때 빠른 정리 유도
if watches and expired_n > 0 and active_n == 0:
    st.info(
        f"현재 등록된 조건 중 **{expired_n:,}건**의 출발일이 지났습니다. "
        "**조건 관리**에서 일괄 삭제하거나 새 일정으로 수정·복제해 보세요."
    )

# ---------------------------------------------------------------------------
# 감시 조건 표
# ---------------------------------------------------------------------------
if not watches:
    table_body = (
        '<div class="ap-empty-card">'
        '<div class="ap-empty-icon">🛫</div>'
        '<div class="ap-empty-title">등록된 감시 조건이 없습니다</div>'
        '<div class="ap-empty-desc">관심 있는 여행지와 일정을 등록하면 백그라운드 엔진이 최저가를 주기적으로 추적하여 핫딜 발생 시 텔레그램으로 알려드립니다.</div>'
        f'<div style="margin-top:16px;"><a href="/register{shared.auth_qs("?")}" target="_self" class="ap-cta">지금 첫 감시 조건 등록하기 →</a></div>'
        '</div>'
    )
elif not shown:
    table_body = (
        '<div class="ap-empty-card">'
        '<div class="ap-empty-icon">🔍</div>'
        '<div class="ap-empty-title">일치하는 감시 조건이 없습니다</div>'
        '<div class="ap-empty-desc">검색어 또는 국가·상태 필터를 조정하여 주십시오.</div>'
        '</div>'
    )
else:
    groups: dict[str, list] = {}
    for w in shown:
        groups.setdefault(shared.airport_info(w.destination)["country"], []).append(w)

    parts = [
        f'<div class="ap-panel-h">감시 조건 목록'
        f'<span class="n">표시 {len(shown):,} / 전체 {len(watches):,}건 · 행 클릭 시 상세 펼침</span></div>',
        shared.watch_table_header(),
    ]
    for country, ws in sorted(groups.items(), key=lambda kv: kv[0]):
        # 가동 중인 조건을 위로 정렬
        ws_sorted = sorted(ws, key=lambda x: (0 if x.active else 1, x.depart_date, x.id or 0))
        parts.append(f'<div class="ap-group">{html.escape(country)}'
                     f'<span class="n">{len(ws_sorted):,}건</span></div>')
        parts += [shared.watch_expandable_row_html(w, data[w.id]) for w in ws_sorted]
    table_body = f'<div class="ap-table">{"".join(parts)}</div>'

# ---------------------------------------------------------------------------
# 우측 레일 (최근 알림 + 엔진 상태)
# ---------------------------------------------------------------------------
recent = notis[:5]
if recent:
    noti_rows = "".join(
        f'<div class="ap-noti"><div class="t mono">{shared.ts(n["sent_at"])}</div>'
        f'<div class="l">{html.escape(str(n["label"] or "-"))}</div>'
        f'<div class="p"><span class="mono">{shared.num(n["price"])}</span>'
        f' · {html.escape(str(n["reason"] or "-"))}</div></div>'
        for n in recent
    )
    noti_panel = (f'<div class="ap-panel"><div class="ap-panel-h">최근 알림'
                  f'<span class="n">{len(notis):,}건</span></div>'
                  f'<div class="ap-panel-b">{noti_rows}</div></div>')
else:
    noti_panel = ('<div class="ap-panel"><div class="ap-panel-h">최근 알림</div>'
                  '<div class="ap-empty">발송된 알림이 없습니다. 핫딜로 판정되면 '
                  '텔레그램으로 발송한 뒤 이곳에 기록합니다.</div></div>')

eng = shared.engine_state()


def _state(ok: bool, on: str = "연동", off: str = "미설정") -> str:
    dot = "dot-ok" if ok else "dot-idle"
    return f'<span class="st"><span class="ap-dot {dot}"></span>{on if ok else off}</span>'


slab = (
    '<div class="ap-slab"><h2>감시 엔진 상태</h2>'
    f'<div class="kv"><span>운영 상태</span>'
    f'<span class="st"><span class="ap-dot {eng["dot"]}"></span>{eng["label"]}</span></div>'
    f'<div class="kv"><span>자동 감시 주기</span><b class="mono">{shared.CHECK_INTERVAL_TEXT}</b></div>'
    f'<div class="kv"><span>오늘 확인</span>'
    f'<b class="mono">{checked_n:,} / {active_n:,}건</b></div>'
    f'<div class="kv"><span>최근 감시 시각</span>'
    f'<b class="mono">{shared.last_check_text(watches)}</b></div>'
    f'<div class="kv"><span>가격 조회 (SerpApi)</span>{_state(eng.get("serpapi", False))}</div>'
    f'<div class="kv"><span>텔레그램 알림</span>{_state(eng["telegram"])}</div>'
    f'<div class="kv"><span>GitHub 동기화</span>{_state(eng["github"])}</div>'
    f'<div class="kv"><span>Gemini 분석</span>{_state(eng["gemini"])}</div>'
    '</div>'
)

col_main, col_rail = st.columns([2.85, 1.0], gap="medium")
with col_main:
    st.markdown(table_body, unsafe_allow_html=True)

with col_rail:
    st.markdown(noti_panel, unsafe_allow_html=True)
    st.markdown(slab, unsafe_allow_html=True)
    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    if st.button("🛠️ 조건 일괄 관리 · 삭제", key="rail_goto_watches", width="stretch"):
        st.switch_page("pages/4_watches.py")
    if st.button("💬 AI 문장으로 새 조건 등록", key="rail_goto_register", type="primary", width="stretch"):
        st.session_state["reg_mode"] = "💬 AI 문장 등록"
        st.switch_page("pages/2_register.py")
