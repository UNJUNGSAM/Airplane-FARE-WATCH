"""항공편 조회 페이지 - 감시 조건별 즉시 조회와 최근 조회 결과."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HERE = Path(__file__).resolve().parent.parent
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

shared.boot("flights", "항공편 조회")

db = shared.get_db()
watches = db.list_watches(active_only=False)

if not watches:
    shared.page_header(
        eyebrow="Flight search",
        title="항공편 조회",
        desc="조회할 감시 조건이 없습니다.",
        attached=False,
    )
    shared.render_empty_state(
        title="등록된 감시 조건이 없습니다",
        desc="항공편을 조회할 감시 조건이 아직 없습니다. 조건 등록 페이지에서 원하는 일정을 추가해 주세요.",
        icon="🛫",
        cta_label="감시 조건 등록하기",
        cta_page="pages/2_register.py",
    )
    st.stop()

opts = shared.watch_options(watches)
labels = list(opts.keys())

# 대시보드에서 /flights?watch=<id> 로 넘어온 경우 해당 조건 자동 선택
_watch_param = st.query_params.get("watch")
if _watch_param:
    try:
        req_wid = int(_watch_param)
        for lbl, oid in opts.items():
            if oid == req_wid:
                st.session_state["flt_watch"] = lbl
                break
    except (TypeError, ValueError):
        pass
    try:
        del st.query_params["watch"]
    except KeyError:
        pass

picked = st.session_state.get("flt_watch")
if picked not in opts:
    picked = labels[0]
    st.session_state["flt_watch"] = picked
wid = opts[picked]
w = next((x for x in watches if x.id == wid), watches[0])
d = shared.load_watch_data(db, w)
deal, stats = d["deal"], d["stats"]

shared.page_header(
    eyebrow="Flight search",
    title="항공편 조회",
    desc="선택한 감시 조건으로 즉시 조회하거나, 마지막 조회 결과를 확인합니다.",
    meta_label="마지막 조회",
    meta_value=shared.ts(w.last_checked_at),
    cta_label="구글 항공권 열기 ↗",
    cta_href=shared.flights_search_url(w),
    attached=False,
)

left, right = st.columns([1, 2.55], gap="medium")

with left:
    with st.container(key="ap_filters"):
        st.markdown('<div class="ap-panel-title">조회 대상</div>', unsafe_allow_html=True)
        st.selectbox("감시 조건", labels, key="flt_watch", label_visibility="collapsed")
        refresh = st.button("🔍 지금 조회", type="primary", width="stretch")
        if st.button("📈 가격 추이 보기", width="stretch"):
            st.session_state["chart_watch_id"] = wid
            st.switch_page("pages/3_trend.py")

        rows = [
            ("노선", f'<span class="mono">{w.origin} → {w.destination}</span>'),
            ("일정", f'<span class="mono">{shared.schedule_text(w)}</span>'),
            ("여행 유형", "왕복" if w.trip_type == "round" else "편도"),
            ("가는 편 시간대", shared.time_window_text_w(w)),
        ]
        if w.trip_type == "round":
            rows.append(("귀국 시간대", shared.ret_window_text_w(w)))
        rows += [
            ("경유 조건", shared.stops_text(w)),
            ("인원 · 통화", f"성인 {w.adults}명 · {w.currency}"),
            ("목표가", (f'<span class="mono">{shared.num(w.target_price)}</span> {w.currency}'
                     if w.target_price else "미설정")),
            ("알림 규칙", f'하락 {w.drop_percent:.0f}% · 하위 {w.percentile:.0f}%'),
        ]
        st.markdown(
            '<div class="ap-panel-title" style="margin-top:16px;">적용 필터</div>'
            + "".join(f'<div class="ap-kv"><span>{k}</span><b>{v}</b></div>' for k, v in rows),
            unsafe_allow_html=True,
        )
        if w.trip_type == "round":
            st.markdown(
                '<div class="ap-note" style="margin-top:12px;">왕복 조건이므로 '
                '표시 가격은 왕복 총액입니다.</div>',
                unsafe_allow_html=True,
            )

if refresh:
    base_sha = shared.sync_begin()
    db = shared.get_db()
    w = db.get_watch(wid) or w
    with st.spinner("구글 항공권을 조회하고 있습니다..."):
        try:
            res = shared.check_watch(db, shared.get_provider(), shared.get_gemini(), w)
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "error": str(exc)}
    with right:
        if res["ok"]:
            msg = f"조회를 완료하였습니다. 최저가 {res['price']:,.0f} {w.currency}입니다."
            if res["notified"]:
                msg += " 핫딜로 판정하여 텔레그램 알림을 발송하였습니다."
            note = shared.sync_note(shared.sync_commit(
                f"chore: 수동 가격 조회 [{shared.watch_code(w)}]", base_sha))
            if note:
                msg += " " + note
            (st.success if not note else st.warning)(msg)
            d = shared.load_watch_data(db, w)
            deal, stats = d["deal"], d["stats"]
        else:
            st.error(res.get("error") or "조회에 실패하였습니다.")

with right:
    figures = [
        ("현재 최저가", shared.num(stats.get("last")), w.currency),
        ("30일 최저", shared.num(stats.get("min")), w.currency),
        ("30일 평균", shared.num(stats.get("avg")), w.currency),
        ("첫 관측가", shared.num(stats.get("first")), w.currency),
    ]
    fig_html = "".join(
        f'<div class="ap-figure"><div class="k">{k}</div>'
        f'<div class="v">{v}<span class="cur">{cur}</span></div></div>'
        for k, v, cur in figures
    )
    st.markdown(
        f'<div class="ap-panel"><div class="ap-panel-h">가격 요약'
        f'<span class="n">관측 {stats.get("count", 0):,}회 · '
        f'{shared.deal_text(deal)}</span></div>'
        f'<div class="ap-figures">{fig_html}</div></div>',
        unsafe_allow_html=True,
    )

    offers = d["offers"]
    if not offers:
        if w.last_checked_at:
            empty_msg = (f'마지막 확인({shared.ts(w.last_checked_at)})에서 조건에 맞는 항공편을 '
                         '찾지 못했습니다. 경유·출발 시간대 조건을 넓히면 결과가 나올 수 있습니다.')
        else:
            empty_msg = '조회 기록이 없습니다. 왼쪽의 <b>지금 조회</b>를 눌러 주십시오.'
        st.markdown(
            '<div class="ap-panel">'
            '<div class="ap-panel-h">조회 결과</div>'
            f'<div class="ap-empty">{empty_msg}</div></div>',
            unsafe_allow_html=True,
        )
    else:
        search_url = shared.flights_search_url(w)
        sky_url = shared.skyscanner_search_url(w)
        rows_html = "".join(
            shared.offer_row_html(o, w.currency, search_url, rank, sky_url=sky_url)
            for rank, o in enumerate(offers)
        )
        st.markdown(
            f'<div class="ap-panel">'
            f'<div class="ap-panel-h">조회 결과'
            f'<span class="n">{len(offers):,}건 · '
            f'{shared.ts(offers[0]["checked_at"])}</span></div>'
            f'{rows_html}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="ap-note">가격은 조회 시점 기준이며 실제 예약 화면과 다를 수 '
            '있습니다. 각 행의 <b>구글 · 스카이</b> 링크에서 최종 확인하여 주십시오.</div>',
            unsafe_allow_html=True,
        )
