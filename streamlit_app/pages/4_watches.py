"""감시 조건 관리 페이지 - 조건 검색·필터·수정·일괄 가동/중지·일괄/개별 삭제."""
from __future__ import annotations

import html
import sys
from datetime import date, timedelta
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

shared.boot("watches", "감시 조건")

db = shared.get_db()
watches = db.list_watches(active_only=False)
active_n = sum(1 for w in watches if w.active)
inactive = [w for w in watches if not w.active]
expired_list = [w for w in watches if shared.is_expired(w)]

# 대시보드에서 /watches?edit=<id> 로 넘어온 경우 처리
_edit_param = st.query_params.get("edit")
if _edit_param:
    try:
        st.session_state["edit_watch_id"] = int(_edit_param)
    except (TypeError, ValueError):
        pass
    try:
        del st.query_params["edit"]
    except KeyError:
        pass

edit_id = st.session_state.get("edit_watch_id")
confirm_del_id = st.session_state.get("confirm_del_id")

shared.page_header(
    eyebrow="Watch management",
    title="감시 조건 관리",
    desc="조건을 수정·복제하거나 여러 조건을 선택해 한 번에 가동·중지·삭제합니다.",
    meta_label="등록 조건",
    meta_value=f"전체 {len(watches):,}건 · 가동 {active_n:,}건",
    cta_label="+ 조건 등록",
    cta_href="/register",
)

# ---------------------------------------------------------------------------
# 필터 바 (검색 · 상태 · 국가)
# ---------------------------------------------------------------------------
countries = sorted({shared.airport_info(w.destination)["country"] for w in watches})
with shared.util_bar():
    f1, f2, f3 = st.columns([2.4, 1.5, 1.4], vertical_alignment="bottom")
    sel_search = f1.text_input("검색", placeholder="도시명, 공항 코드(DAD), 라벨, WT-번호...", key="watch_search")
    sel_state = f2.selectbox(
        "상태",
        ["전체", "가동 중", "감시 중지", "출발일 경과"],
        key="watch_state_filter",
    )
    sel_country = f3.selectbox("국가", ["전체"] + countries, key="watch_country_filter")

flash = st.session_state.pop("watch_flash", None)
if flash:
    (st.success if flash.get("ok", True) else st.error)(flash["msg"])

if not watches:
    shared.render_empty_state(
        title="등록된 감시 조건이 없습니다",
        desc="관리할 감시 조건이 아직 없습니다. 조건 등록 페이지에서 원하는 일정을 추가해 주세요.",
        icon="🛫",
        cta_label="감시 조건 등록하기",
        cta_page="pages/2_register.py",
    )
    st.stop()


def _matches_state(w) -> bool:
    if sel_state == "전체":
        return True
    if sel_state == "가동 중":
        return bool(w.active)
    if sel_state == "감시 중지":
        return not w.active
    if sel_state == "출발일 경과":
        return shared.is_expired(w)
    return True


filtered_watches = sorted(
    (
        w for w in watches
        if shared.watch_matches(w, sel_search, sel_country) and _matches_state(w)
    ),
    key=lambda w: (0 if w.active else 1, 1 if shared.is_expired(w) else 0, -(w.id or 0)),
)

# 현재 체크된 ID 수집 (존재하는 watch ID만 유지)
valid_ids = {w.id for w in watches}
selected_ids: list[int] = [
    w.id for w in filtered_watches
    if st.session_state.get(f"wsel_{w.id}", False) and w.id in valid_ids
]

# ---------------------------------------------------------------------------
# 일괄 선택 · 일괄 작업 툴바
# ---------------------------------------------------------------------------
with st.container(border=True):
    st.markdown(
        f'<div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">'
        f'<div style="font-size:13px;font-weight:700;color:#0f172a;">일괄 관리'
        f'<span style="font-weight:500;color:#556274;margin-left:8px;">'
        f'표시 {len(filtered_watches):,}건 · 선택됨 <b style="color:#0369a1;">{len(selected_ids):,}건</b> · '
        f'중지 {len(inactive):,}건 · 만료 {len(expired_list):,}건</span></div>'
        f'</div>',
        unsafe_allow_html=True,
    )
    b1, b2, b3, b4, b5, b6, b7 = st.columns([1.15, 1.25, 1.0, 1.05, 1.05, 1.3, 1.25])

    if b1.button("표시 전체 선택", key="btn_sel_all", width="stretch", disabled=not filtered_watches):
        for w in filtered_watches:
            st.session_state[f"wsel_{w.id}"] = True
        st.rerun()

    if b2.button("중지·만료 선택", key="btn_sel_inactive", width="stretch",
                 disabled=not any((not w.active or shared.is_expired(w)) for w in filtered_watches)):
        for w in filtered_watches:
            st.session_state[f"wsel_{w.id}"] = (not w.active) or shared.is_expired(w)
        st.rerun()

    if b3.button("선택 해제", key="btn_sel_none", width="stretch", disabled=not selected_ids):
        for w in watches:
            st.session_state[f"wsel_{w.id}"] = False
        st.session_state.pop("confirm_bulk_del", None)
        st.rerun()

    if b4.button("선택 가동", key="btn_bulk_on", width="stretch", disabled=not selected_ids):
        def _bulk_on(dbase, _ids=tuple(selected_ids)):
            for _id in _ids:
                dbase.set_active(_id, True)
        synced = shared.edit_with_sync(_bulk_on, f"chore: 감시 조건 {len(selected_ids)}건 일괄 가동")
        if synced:
            for _id in selected_ids:
                st.session_state[f"wsel_{_id}"] = False
            st.session_state["watch_flash"] = {"ok": True, "msg": f"선택한 {len(selected_ids):,}건을 감시 가동으로 전환하였습니다."}
        st.rerun()

    if b5.button("선택 중지", key="btn_bulk_off", width="stretch", disabled=not selected_ids):
        def _bulk_off(dbase, _ids=tuple(selected_ids)):
            for _id in _ids:
                dbase.set_active(_id, False)
        synced = shared.edit_with_sync(_bulk_off, f"chore: 감시 조건 {len(selected_ids)}건 일괄 중지")
        if synced:
            for _id in selected_ids:
                st.session_state[f"wsel_{_id}"] = False
            st.session_state["watch_flash"] = {"ok": True, "msg": f"선택한 {len(selected_ids):,}건을 감시 중지로 전환하였습니다."}
        st.rerun()

    if b6.button(
        f"🗑️ 선택 삭제 ({len(selected_ids)})",
        key="btn_bulk_del",
        type="primary" if selected_ids else "secondary",
        width="stretch",
        disabled=not selected_ids,
    ):
        st.session_state["confirm_bulk_del"] = list(selected_ids)
        st.session_state.pop("confirm_reset", None)
        st.session_state.pop("confirm_inactive", None)
        st.rerun()

    if b7.button(
        f"중지 일괄 삭제 ({len(inactive)})",
        key="btn_del_inactive",
        width="stretch",
        disabled=(len(inactive) == 0),
        help="감시 중지 상태인 모든 조건을 한 번에 삭제합니다.",
    ):
        st.session_state["confirm_inactive"] = True
        st.session_state.pop("confirm_bulk_del", None)
        st.session_state.pop("confirm_reset", None)
        st.rerun()

# 확인 배너들
bulk_del_ids = st.session_state.get("confirm_bulk_del")
if bulk_del_ids:
    st.error(f"선택한 감시 조건 **{len(bulk_del_ids):,}건**과 가격 이력을 삭제합니다. 되돌릴 수 없습니다. 진행하시겠습니까?")
    yc, nc, _ = st.columns([1.2, 1.0, 4.0])
    if yc.button(f"{len(bulk_del_ids):,}건 삭제 확정", key="bulk_del_yes", type="primary", width="stretch"):
        def _wipe_selected(dbase, _ids=tuple(bulk_del_ids)):
            for _id in _ids:
                dbase.delete_watch(_id)
        synced = shared.edit_with_sync(_wipe_selected, f"chore: 감시 조건 {len(bulk_del_ids)}건 일괄 삭제")
        st.session_state.pop("confirm_bulk_del", None)
        if synced:
            for _id in bulk_del_ids:
                st.session_state.pop(f"wsel_{_id}", None)
            if edit_id in bulk_del_ids:
                st.session_state.pop("edit_watch_id", None)
            st.session_state["watch_flash"] = {"ok": True, "msg": f"감시 조건 {len(bulk_del_ids):,}건을 삭제하였습니다."}
        st.rerun()
    if nc.button("취소", key="bulk_del_no", width="stretch"):
        st.session_state.pop("confirm_bulk_del", None)
        st.rerun()

if st.session_state.get("confirm_inactive"):
    st.error(f"감시 중지 상태인 조건 **{len(inactive):,}건**을 모두 삭제합니다. 진행하시겠습니까?")
    yc, nc, _ = st.columns([1.2, 1.0, 4.0])
    if yc.button(f"중지 {len(inactive):,}건 삭제", key="inactive_yes", type="primary", width="stretch"):
        def _wipe_inactive(dbase, _ids=tuple(w.id for w in inactive)):
            for _id in _ids:
                dbase.delete_watch(_id)
        synced = shared.edit_with_sync(_wipe_inactive, f"chore: 비활성 감시 조건 {len(inactive)}건 삭제")
        st.session_state.pop("confirm_inactive", None)
        if synced:
            st.session_state["watch_flash"] = {"ok": True, "msg": f"중지된 조건 {len(inactive):,}건을 삭제하였습니다."}
        st.rerun()
    if nc.button("취소", key="inactive_no", width="stretch"):
        st.session_state.pop("confirm_inactive", None)
        st.rerun()

if st.session_state.get("confirm_reset"):
    st.error(f"등록된 **모든 감시 조건({len(watches):,}건)**과 가격 기록을 삭제합니다. 되돌릴 수 없습니다. 진행하시겠습니까?")
    yc, nc, _ = st.columns([1.2, 1.0, 4.0])
    if yc.button("전체 삭제 확정", key="reset_yes", type="primary", width="stretch"):
        def _wipe_all(dbase):
            dbase.delete_all_watches()
        synced = shared.edit_with_sync(_wipe_all, "chore: 감시 조건 전체 초기화")
        st.session_state.pop("confirm_reset", None)
        if synced:
            st.session_state.pop("edit_watch_id", None)
            st.session_state["watch_flash"] = {"ok": True, "msg": "모든 감시 조건을 초기화하였습니다."}
        st.rerun()
    if nc.button("취소", key="reset_no", width="stretch"):
        st.session_state.pop("confirm_reset", None)
        st.rerun()


# ---------------------------------------------------------------------------
# 반응형 조건 수정 패널 (st.form 미사용 — 왕복/편도·직접입력 즉시 반응)
# ---------------------------------------------------------------------------
def render_edit_form(w) -> None:
    """등록된 조건 1건의 반응형 수정 패널."""
    today = date.today()
    cur_depart = shared.safe_date(w.depart_date) or today
    cur_return = shared.safe_date(w.return_date) or (cur_depart + timedelta(days=3))
    k = f"e{w.id}_"

    airport_choices = shared.get_airport_choices()
    orig_choice = shared.choice_from_code(w.origin)
    dest_choice = shared.choice_from_code(w.destination)

    # 수정 대상이 바뀔 때만 위젯 초기값 주입
    if st.session_state.get("_edit_loaded_id") != w.id:
        st.session_state["_edit_loaded_id"] = w.id
        st.session_state[k + "label"] = w.label or ""
        st.session_state[k + "cur"] = w.currency if w.currency in shared.CURRENCIES else "KRW"
        st.session_state[k + "orig_sel"] = orig_choice if orig_choice in airport_choices else airport_choices[-1]
        st.session_state[k + "dest_sel"] = dest_choice if dest_choice in airport_choices else airport_choices[-1]
        st.session_state[k + "orig_direct"] = w.origin if orig_choice.startswith("DIRECT") else ""
        st.session_state[k + "dest_direct"] = w.destination if dest_choice.startswith("DIRECT") else ""
        st.session_state[k + "trip"] = "왕복" if w.trip_type == "round" else "편도"
        st.session_state[k + "adults"] = max(1, min(9, int(w.adults)))
        st.session_state[k + "depart"] = cur_depart
        st.session_state[k + "return"] = cur_return if cur_return > cur_depart else (cur_depart + timedelta(days=3))
        st.session_state[k + "df"] = shared.HOUR_OPTIONS[shared.hour_index(w.dep_hour_from)]
        st.session_state[k + "dt"] = shared.HOUR_OPTIONS[shared.hour_index(w.dep_hour_to)]
        st.session_state[k + "st"] = shared.STOP_OPTIONS[shared.stops_index(w.max_stops)]
        st.session_state[k + "rf"] = shared.HOUR_OPTIONS[shared.hour_index(w.ret_hour_from)]
        st.session_state[k + "rt"] = shared.HOUR_OPTIONS[shared.hour_index(w.ret_hour_to)]
        st.session_state[k + "target"] = float(w.target_price or 0.0)
        st.session_state[k + "drop"] = int(w.drop_percent)
        st.session_state[k + "pct"] = int(w.percentile)
        st.session_state[k + "cd"] = int(w.cooldown_hours)
        st.session_state[k + "check"] = True
        st.session_state[k + "reset"] = False

    st.markdown(
        f'<div style="font-size:14px;font-weight:800;color:#0f2942;margin-bottom:10px;">'
        f'✏️ {shared.watch_code(w)} 조건 수정</div>',
        unsafe_allow_html=True,
    )

    c1, c2, c3 = st.columns([1.4, 2.2, 1.0])
    trip = c1.radio("여행 유형", ["왕복", "편도"], horizontal=True, key=k + "trip")
    label = c2.text_input("라벨 (구분용 이름)", key=k + "label")
    currency = c3.selectbox("통화", shared.CURRENCIES, key=k + "cur")

    a1, a2 = st.columns(2)
    origin_sel = a1.selectbox("출발 공항", airport_choices, key=k + "orig_sel")
    dest_sel = a2.selectbox("도착 공항", airport_choices, key=k + "dest_sel")

    direct_orig, direct_dest = "", ""
    if origin_sel.startswith("DIRECT") or dest_sel.startswith("DIRECT"):
        d1, d2 = st.columns(2)
        if origin_sel.startswith("DIRECT"):
            direct_orig = d1.text_input("출발 IATA (3글자)", key=k + "orig_direct").upper().strip()
        if dest_sel.startswith("DIRECT"):
            direct_dest = d2.text_input("도착 IATA (3글자)", key=k + "dest_direct").upper().strip()

    dt1, dt2, dt3 = st.columns([1.5, 1.5, 1.0])
    depart = dt1.date_input("가는 날", min_value=min(cur_depart, today), key=k + "depart")
    if trip == "왕복":
        if st.session_state[k + "return"] <= depart:
            st.session_state[k + "return"] = depart + timedelta(days=3)
        ret = dt2.date_input("오는 날", min_value=depart + timedelta(days=1), key=k + "return")
    else:
        ret = None
        dt2.text_input("오는 날", value="편도 (해당 없음)", disabled=True, key=k + "ret_dis")
    adults = dt3.number_input("성인 인원", min_value=1, max_value=9, key=k + "adults")

    t1, t2, t3 = st.columns(3)
    dep_from_s = t1.selectbox("출발 시간 (이후 포함)", shared.HOUR_OPTIONS, key=k + "df")
    dep_to_s = t2.selectbox("출발 시간 (까지 포함)", shared.HOUR_OPTIONS, key=k + "dt")
    stops_s = t3.selectbox("경유 조건", shared.STOP_OPTIONS, key=k + "st")

    if trip == "왕복":
        r1c, r2c = st.columns(2)
        ret_from_s = r1c.selectbox("귀국 출발 시간 (이후 포함)", shared.HOUR_OPTIONS, key=k + "rf")
        ret_to_s = r2c.selectbox("귀국 출발 시간 (까지 포함)", shared.HOUR_OPTIONS, key=k + "rt")
    else:
        ret_from_s, ret_to_s = "제한없음", "제한없음"

    target = st.number_input(
        f"목표가 ({currency}, 0 입력 시 하락률·백분위 규칙만 적용)",
        min_value=0.0, step=10000.0, key=k + "target",
    )

    with st.expander("고급 알림 규칙"):
        g1, g2, g3 = st.columns(3)
        drop_pct = g1.slider("첫 관측가 대비 하락률 (%)", 5, 50, key=k + "drop")
        pctile = g2.slider("하위 백분위 (%)", 1, 30, key=k + "pct")
        cooldown = g3.slider("알림 쿨다운 (시간)", 1, 24, key=k + "cd")

    o1, o2 = st.columns(2)
    do_check = o1.checkbox("저장 후 바로 가격 조회", key=k + "check")
    reset_base = o2.checkbox(
        "알림·판정 기준 초기화",
        key=k + "reset",
        help="노선·일정·시간대·경유 조건을 바꾸면 이전 가격 기록과 판정 기준이 자동으로 초기화됩니다. 조건은 그대로 두고 기준만 다시 잡고 싶을 때 체크하세요.",
    )

    sc1, sc2, _ = st.columns([1.6, 1.0, 3.4])
    submitted = sc1.button("변경 사항 저장", key=f"save_{w.id}", type="primary", width="stretch")
    if sc2.button("취소", key=f"cancel_{w.id}", width="stretch"):
        st.session_state.pop("edit_watch_id", None)
        st.session_state.pop("_edit_loaded_id", None)
        st.rerun()

    if not submitted:
        return

    origin = direct_orig if origin_sel.startswith("DIRECT") else shared.code_from_choice(origin_sel)
    dest = direct_dest if dest_sel.startswith("DIRECT") else shared.code_from_choice(dest_sel)

    dep_from_v = shared.hour_value(dep_from_s)
    dep_to_v = shared.hour_value(dep_to_s)
    ret_from_v = shared.hour_value(ret_from_s)
    ret_to_v = shared.hour_value(ret_to_s)
    errors = shared.validate_watch_input(
        origin, dest, trip, depart, ret, dep_from_v, dep_to_v, ret_from_v, ret_to_v
    )
    if errors:
        for e in errors:
            st.error(e)
        return

    fields = {
        "label": label.strip(),
        "origin": origin,
        "destination": dest,
        "trip_type": "round" if trip == "왕복" else "one-way",
        "depart_date": depart.isoformat(),
        "return_date": ret.isoformat() if (trip == "왕복" and ret) else None,
        "adults": int(adults),
        "currency": currency,
        "target_price": float(target) if target > 0 else None,
        "dep_hour_from": dep_from_v,
        "dep_hour_to": dep_to_v,
        "ret_hour_from": ret_from_v if trip == "왕복" else None,
        "ret_hour_to": ret_to_v if trip == "왕복" else None,
        "max_stops": shared.stops_value(stops_s),
        "drop_percent": float(drop_pct),
        "percentile": float(pctile),
        "cooldown_hours": float(cooldown),
    }
    # 만료됐던 조건을 미래 날짜로 바꿨다면 자동으로 다시 가동
    if not w.active and depart >= today and shared.is_expired(w):
        fields["active"] = 1
    if reset_base:
        fields["first_seen_price"] = None
        fields["last_notified_price"] = None

    synced = shared.edit_with_sync(
        lambda dbase, _id=w.id, _f=fields: dbase.edit_watch(_id, **_f),
        f"feat: 감시 조건 수정 [{shared.watch_code(w)}]",
    )

    msg = f"{shared.watch_code(w)} 조건을 저장하였습니다."
    ok = synced
    if do_check:
        base_sha = shared.sync_begin()
        fresh_db = shared.get_db()
        fresh = fresh_db.get_watch(w.id)
        if fresh is not None:
            with st.spinner("변경한 조건으로 가격을 조회하고 있습니다..."):
                try:
                    res = shared.check_watch(fresh_db, shared.get_provider(), shared.get_gemini(), fresh)
                except Exception as exc:  # noqa: BLE001
                    res = {"ok": False, "error": str(exc)}
            if res["ok"]:
                msg += f" 최저가 {res['price']:,.0f} {fresh.currency}."
                if res["notified"]:
                    msg += " 핫딜 알림을 발송하였습니다."
                note = shared.sync_note(shared.sync_commit(
                    f"chore: 수동 가격 조회 [{shared.watch_code(fresh)}]", base_sha))
                if note:
                    msg += " " + note
            else:
                ok = False
                msg += f" (조회 실패: {res.get('error') or '원인 불명'})"

    st.session_state["watch_flash"] = {"ok": ok, "msg": msg}
    st.session_state.pop("edit_watch_id", None)
    st.session_state.pop("_edit_loaded_id", None)
    st.rerun()


# ---------------------------------------------------------------------------
# 조건 카드 목록
# ---------------------------------------------------------------------------
shared.section(f"조건 목록 ({len(filtered_watches):,}건)")

if not filtered_watches:
    st.info("검색 또는 상태 필터 조건에 일치하는 감시 조건이 없습니다.")
else:
    for w in filtered_watches:
        d = shared.load_watch_data(db, w)
        stats, deal = d["stats"], d["deal"]
        dest_info = shared.airport_info(w.destination)
        flag = dest_info.get("flag") or "✈️"
        expired = shared.is_expired(w)
        editing = (edit_id == w.id)
        asking_del = (confirm_del_id == w.id)

        with st.container(border=True):
            if editing:
                render_edit_form(w)
                continue

            top_chk, top_info, top_price = st.columns([0.45, 4.35, 1.4], vertical_alignment="center")
            top_chk.checkbox("선택", key=f"wsel_{w.id}", label_visibility="collapsed")

            status_badge = (
                '<span class="ap-badge warn"><span class="ap-dot dot-warn"></span>출발일 경과</span>'
                if expired else (
                    '<span class="ap-badge ok"><span class="ap-dot dot-ok"></span>가동 중</span>'
                    if w.active else
                    '<span class="ap-badge mute"><span class="ap-dot dot-idle"></span>감시 중지</span>'
                )
            )
            trip_badge = '<span class="ap-badge line">왕복</span>' if w.trip_type == "round" else '<span class="ap-badge line">편도</span>'
            stops_badge = f'<span class="ap-badge line">{html.escape(shared.stops_text(w))}</span>'

            meta_parts = [
                f'일정 <b class="mono">{html.escape(shared.schedule_text(w))}</b>',
                f'출발 <b>{html.escape(shared.time_window_text_w(w))}</b>',
            ]
            if w.trip_type == "round" and (w.ret_hour_from is not None or w.ret_hour_to is not None):
                meta_parts.append(f'귀국 <b>{html.escape(shared.ret_window_text_w(w))}</b>')
            meta_parts.append(f'성인 <b>{w.adults}명</b>')
            meta_parts.append(
                f'목표가 <b class="mono">{shared.num(w.target_price)} {html.escape(w.currency)}</b>'
                if w.target_price else '목표가 <b>미설정</b>'
            )
            meta_parts.append(f'최근 확인 <b class="mono">{shared.ts(w.last_checked_at)}</b>')

            top_info.markdown(
                f'<div class="ap-wcard-head">'
                f'<div class="ap-wcard-route">'
                f'<span>{flag}</span>'
                f'<span class="mono" style="color:#0369a1;font-size:12.5px;">{shared.watch_code(w)}</span>'
                f'<span class="mono">{html.escape(w.origin)} → {html.escape(w.destination)}</span>'
                f'<span>{html.escape(shared.route_title(w))}</span>'
                f'{status_badge} {trip_badge} {stops_badge}'
                f'</div></div>'
                f'<div class="ap-wcard-meta">{" · ".join(meta_parts)}</div>',
                unsafe_allow_html=True,
            )

            top_price.markdown(
                f'<div style="text-align:right;">'
                f'<div class="ap-price" style="font-size:18px;">{shared.num(stats.get("last"))}'
                f'<span class="cur">{html.escape(w.currency)}</span></div>'
                f'<div style="margin-top:3px;">{shared.deal_badge_html(deal)}</div>'
                f'</div>',
                unsafe_allow_html=True,
            )

            # 1클릭 액션 버튼 줄
            ac1, ac2, ac3, ac4, ac5, ac6 = st.columns([1.15, 0.95, 1.1, 1.05, 1.1, 0.95])
            if ac1.button("🔍 지금 조회", key=f"check_{w.id}", width="stretch"):
                base_sha = shared.sync_begin()
                fresh_db = shared.get_db()
                fresh = fresh_db.get_watch(w.id) or w
                with st.spinner(f"{w.origin}→{w.destination} 항공권을 조회하고 있습니다..."):
                    try:
                        res = shared.check_watch(fresh_db, shared.get_provider(), shared.get_gemini(), fresh)
                    except Exception as exc:  # noqa: BLE001
                        res = {"ok": False, "error": str(exc)}
                if res["ok"]:
                    msg = f"[{shared.watch_code(fresh)}] 최저가 {res['price']:,.0f} {fresh.currency}입니다."
                    if res["notified"]:
                        msg += " 핫딜 알림을 발송하였습니다."
                    note = shared.sync_note(shared.sync_commit(
                        f"chore: 수동 가격 조회 [{shared.watch_code(fresh)}]", base_sha))
                    if note:
                        msg += " " + note
                    st.session_state["watch_flash"] = {"ok": True, "msg": msg}
                else:
                    st.session_state["watch_flash"] = {
                        "ok": False,
                        "msg": f"[{shared.watch_code(fresh)}] 조회 실패: {res.get('error') or '원인 불명'}",
                    }
                st.rerun()

            if ac2.button("✏️ 수정", key=f"edit_{w.id}", width="stretch"):
                st.session_state["edit_watch_id"] = w.id
                st.session_state.pop("_edit_loaded_id", None)
                st.session_state.pop("confirm_del_id", None)
                st.rerun()

            if ac3.button("📋 복제", key=f"clone_multi_{w.id}", width="stretch",
                          help="이 조건의 설정으로 다른 공항이나 새 날짜 조건을 빠르게 추가합니다."):
                st.session_state["clone_watch_id"] = w.id
                st.session_state["reg_mode"] = "🔄 기존 조건 복제"
                st.switch_page("pages/2_register.py")

            toggle_lbl = "⏸️ 중지" if w.active else "▶️ 가동"
            if ac4.button(toggle_lbl, key=f"tog_{w.id}", width="stretch"):
                new_state = not w.active
                synced = shared.edit_with_sync(
                    lambda d_, _id=w.id, _a=new_state: d_.set_active(_id, _a),
                    f"chore: 감시 {'활성' if new_state else '중지'} [{shared.watch_code(w)}]",
                )
                if synced:
                    st.session_state["watch_flash"] = {
                        "ok": True,
                        "msg": f"{shared.watch_code(w)} 조건을 {'가동' if new_state else '중지'} 상태로 변경하였습니다.",
                    }
                st.rerun()

            ac5.link_button("구글 항공권 ↗", shared.flights_search_url(w), width="stretch")

            if ac6.button("🗑️ 삭제", key=f"del_{w.id}", width="stretch"):
                st.session_state["confirm_del_id"] = w.id
                st.rerun()

            if asking_del:
                dc1, dc2, dc3 = st.columns([3.2, 1.0, 0.9], vertical_alignment="center")
                dc1.warning(f"**{shared.watch_code(w)} ({shared.route_title(w)})** 조건과 가격 기록을 삭제하시겠습니까?")
                if dc2.button("삭제 확인", key=f"del_yes_{w.id}", type="primary", width="stretch"):
                    synced = shared.edit_with_sync(
                        lambda d_, _id=w.id: d_.delete_watch(_id),
                        f"chore: 감시 조건 삭제 [{shared.watch_code(w)}]",
                    )
                    st.session_state.pop("confirm_del_id", None)
                    if synced:
                        st.session_state.pop(f"wsel_{w.id}", None)
                        st.session_state["watch_flash"] = {
                            "ok": True,
                            "msg": f"{shared.watch_code(w)} ({shared.route_title(w)}) 조건을 삭제하였습니다.",
                        }
                    st.rerun()
                if dc3.button("취소", key=f"del_no_{w.id}", width="stretch"):
                    st.session_state.pop("confirm_del_id", None)
                    st.rerun()

# 하단 위험 구역 (전체 초기화는 실수 방지를 위해 하단에 분리)
st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
with st.expander("⚠️ 고급 정리 (전체 초기화)"):
    st.caption("등록된 모든 감시 조건과 가격 이력·알림 기록을 한 번에 비웁니다.")
    if st.button("모든 감시 조건 초기화", key="btn_reset_all"):
        st.session_state["confirm_reset"] = True
        st.session_state.pop("confirm_bulk_del", None)
        st.session_state.pop("confirm_inactive", None)
        st.rerun()
