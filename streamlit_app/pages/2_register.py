"""조건 등록 페이지 - AI 문장 등록(Gemini + 폴백), 상세 직접 입력, 기존 조건 복제."""
from __future__ import annotations

import html
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent.parent
HERE = Path(__file__).resolve().parent.parent
for _p in (str(HERE), str(ROOT)):
    while _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

import pandas as pd
import streamlit as st

import shared

_NEEDS_SHARED = "2026-12-02.03"
if getattr(shared, "SHARED_REVISION", "") < _NEEDS_SHARED:
    st.error(
        "**배포된 새 코드가 아직 적용되지 않았습니다.** "
        "**[Manage app] → [⋮] → [Reboot app]** 으로 앱을 완전히 재시작하여 주십시오."
    )
    st.stop()

shared.boot("register", "조건 등록")

db = shared.get_db()
registered = db.list_watches(active_only=False)
today = date.today()


def _watch_key(origin, dest, depart, trip, ret):
    return shared.watch_unique_key(origin, dest, depart, trip, ret)


def _find_same(origin, dest, depart, trip, ret):
    return shared.find_duplicate_watch(registered, origin, dest, depart, trip, ret)


def _check_newly_added(watch_ids: list[int]) -> tuple[int, int]:
    """방금 등록한 조건들에 대해 즉시 1회 가격 조회를 수행하고 커밋한다."""
    if not watch_ids:
        return 0, 0
    base_sha = shared.sync_begin()
    fresh_db = shared.get_db()
    provider = shared.get_provider()
    gemini = shared.get_gemini()
    ok_n, noti_n = 0, 0
    prog = st.progress(0, text="등록한 조건의 현재 가격을 조회하고 있습니다...")
    for idx, wid in enumerate(watch_ids):
        w = fresh_db.get_watch(wid)
        if not w:
            continue
        prog.progress((idx + 1) / len(watch_ids), text=f"조회 중 ({idx + 1}/{len(watch_ids)}): {w.origin}→{w.destination}")
        try:
            res = shared.check_watch(fresh_db, provider, gemini, w)
            if res.get("ok"):
                ok_n += 1
            if res.get("notified"):
                noti_n += 1
        except Exception:  # noqa: BLE001
            pass
    prog.empty()
    if ok_n:
        shared.sync_commit(f"chore: 신규 조건 {ok_n}건 초기 가격 조회", base_sha)
    return ok_n, noti_n


shared.page_header(
    eyebrow="Watch registration",
    title="감시 조건 등록",
    desc="자연어 문장으로 한 번에 등록하거나, 직접 입력·기존 조건 복제로 빠르게 추가합니다.",
    meta_label="등록된 조건",
    meta_value=f"{len(registered):,}건",
    attached=False,
)

# 직전 등록 결과 플래시 배너 (버튼 클릭이 정상 동작하도록 클릭/닫기 시에만 제거)
reg_flash = st.session_state.get("reg_flash")
if reg_flash:
    (st.success if reg_flash.get("ok", True) else st.warning)(reg_flash["msg"])
    fc1, fc2, fc3, _ = st.columns([1.2, 1.2, 0.7, 2.9])
    if fc1.button("대시보드 보기", key="flash_goto_home", type="primary", width="stretch"):
        st.session_state.pop("reg_flash", None)
        st.switch_page("app.py")
    if fc2.button("조건 관리 보기", key="flash_goto_watches", width="stretch"):
        st.session_state.pop("reg_flash", None)
        st.switch_page("pages/4_watches.py")
    if fc3.button("닫기", key="flash_dismiss", width="stretch"):
        st.session_state.pop("reg_flash", None)
        st.rerun()

# ---------------------------------------------------------------------------
# 등록 모드 전환 세그먼트
# ---------------------------------------------------------------------------
REG_MODES = [
    "💬 AI 문장 등록",
    "📝 상세 직접 입력",
    "🔄 기존 조건 복제",
]

# 구버전 모드명 호환 매핑
_LEGACY_MODE_MAP = {
    "💬 자연어 등록 (Gemini)": REG_MODES[0],
    "🔄 기존 조건 복제 등록 (다른 공항 추가)": REG_MODES[2],
    "📝 상세 직접 입력": REG_MODES[1],
}

req_mode = st.session_state.pop("reg_mode", None)
if req_mode:
    req_mode = _LEGACY_MODE_MAP.get(req_mode, req_mode)
    if req_mode in REG_MODES:
        st.session_state["reg_mode_radio"] = req_mode

if st.session_state.get("reg_mode_radio") not in REG_MODES:
    st.session_state["reg_mode_radio"] = REG_MODES[0]

cur_mode = st.radio(
    "등록 방식 선택",
    REG_MODES,
    key="reg_mode_radio",
    horizontal=True,
    label_visibility="collapsed",
)

st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)


# ===========================================================================
# 1. AI 문장 등록 (Gemini + 규칙 기반 폴백 + 인라인 편집)
# ===========================================================================
if cur_mode == REG_MODES[0]:
    # 항상 미래 날짜로 동적 생성되는 추천 예시 문장
    ex1_dep = today + timedelta(days=28)
    ex1_ret = ex1_dep + timedelta(days=4)
    ex2_dep = today + timedelta(days=45)
    ex2_ret = ex2_dep + timedelta(days=3)
    ex3_dep = today + timedelta(days=60)
    ex3_ret = ex3_dep + timedelta(days=4)

    with st.container(border=True):
        st.markdown(
            '<div style="font-size:15px;font-weight:700;color:#0f172a;margin-bottom:4px;">'
            '원하는 항공권 조건을 편하게 문장으로 입력해 보세요</div>'
            '<div style="font-size:12.5px;color:#556274;margin-bottom:12px;">'
            '목적지 여러 곳, 왕복/편도, 직항, 출발 시간대, 목표 가격을 한 문장에 적으면 '
            'Gemini가 조건 카드로 자동 변환합니다. 변환된 값은 등록 전에 자유롭게 수정할 수 있습니다.</div>',
            unsafe_allow_html=True,
        )

        # 빠른 예시 버튼
        ec1, ec2, ec3 = st.columns(3)
        if ec1.button(
            f"다낭·나트랑 {ex1_dep.month}/{ex1_dep.day} 밤비행기 35만원",
            key="ex_btn_1", width="stretch",
        ):
            st.session_state["nl_text_input"] = (
                f"{ex1_dep.month}월 {ex1_dep.day}일 출발 {ex1_ret.month}월 {ex1_ret.day}일 귀국 "
                "다낭, 나트랑 직항 밤비행기 35만원 이하 왕복"
            )
            st.rerun()
        if ec2.button(
            f"도쿄·후쿠오카 {ex2_dep.month}/{ex2_dep.day} 3박4일 직항",
            key="ex_btn_2", width="stretch",
        ):
            st.session_state["nl_text_input"] = (
                f"{ex2_dep.month}월 {ex2_dep.day}일 출발 도쿄 또는 후쿠오카 3박 4일 직항 30만원 이하"
            )
            st.rerun()
        if ec3.button(
            f"방콕 {ex3_dep.month}/{ex3_dep.day} 4박5일 40만원 이하",
            key="ex_btn_3", width="stretch",
        ):
            st.session_state["nl_text_input"] = (
                f"{ex3_dep.month}월 {ex3_dep.day}일 출발 {ex3_ret.month}월 {ex3_ret.day}일 귀국 "
                "방콕 직항 왕복 40만원 이하"
            )
            st.rerun()

        nl_text = st.text_area(
            "일정 문장",
            placeholder=(
                f"예) {ex1_dep.month}월 {ex1_dep.day}일 오후 8시 이후 출발, {ex1_ret.month}월 {ex1_ret.day}일 귀국 "
                "다낭·나트랑·푸꾸옥 직항 왕복 35만원 이하면 알려줘"
            ),
            height=92,
            key="nl_text_input",
            label_visibility="collapsed",
        )

        ac1, ac2 = st.columns([2.2, 3.8], vertical_alignment="center")
        analyze_clicked = ac1.button("✨ AI로 조건 분석하기", type="primary", key="nl_analyze_btn", width="stretch")
        gemini_ready = shared.get_gemini().available
        ac2.markdown(
            (
                '<div style="font-size:12px;color:#047857;font-weight:600;">'
                '● Gemini AI 연동됨 (응답 지연 시 내장 파서 자동 보조)</div>'
                if gemini_ready else
                '<div style="font-size:12px;color:#b45309;font-weight:600;">'
                '● GEMINI_API_KEY 미설정 — 내장 한국어 파서로 분석합니다</div>'
            ),
            unsafe_allow_html=True,
        )

    if analyze_clicked:
        st.session_state.pop("reg_flash", None)
        if not (nl_text or "").strip():
            st.warning("분석할 문장을 먼저 입력하여 주십시오.")
        else:
            drafts: list[dict[str, Any]] = []
            source = "gemini"
            err_detail = ""
            if gemini_ready:
                with st.spinner("Gemini가 문장을 분석하여 조건을 생성하고 있습니다..."):
                    try:
                        drafts = shared.get_gemini().parse_watch_query(nl_text)
                    except Exception as exc:  # noqa: BLE001
                        err_detail = shared.summarize_gemini_error(exc)
                        source = "fallback"
            else:
                source = "fallback"

            if not drafts and source == "fallback":
                try:
                    drafts = shared.parse_watch_query_fallback(nl_text)
                except Exception as fb_exc:  # noqa: BLE001
                    if err_detail:
                        st.error(f"Gemini 분석 실패 ({err_detail}) 및 기본 파서 추출 실패 ({fb_exc})")
                    else:
                        st.error(f"문장에서 조건을 추출하지 못했습니다: {fb_exc}")
                    st.info("목적지 도시명(예: 다낭, 도쿄, 오사카, 방콕)을 포함해 다시 입력하거나, '상세 직접 입력' 탭을 이용해 주세요.")

            if drafts:
                gen = int(st.session_state.get("nl_gen", 0)) + 1
                st.session_state["nl_gen"] = gen
                st.session_state["nl_drafts"] = drafts
                st.session_state["nl_source"] = source
                st.session_state["nl_err"] = err_detail
                shared.prefill_form(drafts[0])
                st.rerun()

    # --- 분석 결과 검토 & 인라인 편집 ---
    drafts = st.session_state.get("nl_drafts")
    if drafts:
        gen = int(st.session_state.get("nl_gen", 0))
        nl_source = st.session_state.get("nl_source", "gemini")
        nl_err = st.session_state.get("nl_err", "")

        if nl_source == "fallback":
            if nl_err:
                st.warning(
                    f"Gemini 일시 오류({nl_err})로 **내장 한국어 파서**가 초안을 대신 만들었습니다. "
                    "아래 조건을 확인·수정한 뒤 등록해 주세요."
                )
            else:
                st.info("내장 한국어 파서로 초안을 생성했습니다. 아래 내용을 확인·수정한 뒤 등록해 주세요.")
        else:
            st.success(f"Gemini 분석 완료! 총 **{len(drafts):,}건**의 감시 조건 초안을 만들었습니다. 확인 후 바로 등록하거나 세부 항목을 고칠 수 있습니다.")

        airport_choices = shared.get_airport_choices()
        edited_selected: list[dict[str, Any]] = []
        validation_errors: list[str] = []

        for idx, d in enumerate(drafts):
            k = f"nld_{gen}_{idx}_"
            orig_c = shared.choice_from_code(d.get("origin"))
            dest_c = shared.choice_from_code(d.get("destination"))
            dep_d_init = shared.safe_date(d.get("depart_date")) or (today + timedelta(days=14))
            if dep_d_init < today:
                dep_d_init = today + timedelta(days=14)
            ret_d_init = shared.safe_date(d.get("return_date")) or (dep_d_init + timedelta(days=3))
            if ret_d_init <= dep_d_init:
                ret_d_init = dep_d_init + timedelta(days=3)

            # 위젯 기본값 초기화 (생성 세대별 1회)
            st.session_state.setdefault(k + "label", d.get("label") or "")
            st.session_state.setdefault(k + "orig", orig_c if orig_c in airport_choices else airport_choices[0])
            st.session_state.setdefault(k + "dest", dest_c if dest_c in airport_choices else airport_choices[0])
            st.session_state.setdefault(k + "orig_direct", d.get("origin") or "")
            st.session_state.setdefault(k + "dest_direct", d.get("destination") or "")
            st.session_state.setdefault(k + "trip", "왕복" if d.get("trip_type") == "round" else "편도")
            st.session_state.setdefault(k + "dep", dep_d_init)
            st.session_state.setdefault(k + "ret", ret_d_init)
            st.session_state.setdefault(k + "adults", max(1, min(9, int(d.get("adults") or 1))))
            cur_val = (d.get("currency") or "KRW").upper()
            st.session_state.setdefault(k + "cur", cur_val if cur_val in shared.CURRENCIES else "KRW")
            st.session_state.setdefault(k + "target", float(d.get("target_price") or 0.0))
            st.session_state.setdefault(k + "stops", {None: "전체", 0: "직항만", 1: "직항+1회경유"}.get(d.get("max_stops"), "전체"))
            st.session_state.setdefault(k + "df", "제한없음" if d.get("dep_hour_from") is None else f"{int(d['dep_hour_from']):02d}시")
            st.session_state.setdefault(k + "dt", "제한없음" if d.get("dep_hour_to") is None else f"{int(d['dep_hour_to']):02d}시")
            st.session_state.setdefault(k + "rf", "제한없음" if d.get("ret_hour_from") is None else f"{int(d['ret_hour_from']):02d}시")
            st.session_state.setdefault(k + "rt", "제한없음" if d.get("ret_hour_to") is None else f"{int(d['ret_hour_to']):02d}시")

            # 현재 위젯 값 기준 미리보기 계산
            cur_orig = (st.session_state[k + "orig_direct"].strip().upper()
                        if str(st.session_state[k + "orig"]).startswith("DIRECT")
                        else shared.code_from_choice(st.session_state[k + "orig"]))
            cur_dest = (st.session_state[k + "dest_direct"].strip().upper()
                        if str(st.session_state[k + "dest"]).startswith("DIRECT")
                        else shared.code_from_choice(st.session_state[k + "dest"]))
            cur_trip_v = "round" if st.session_state[k + "trip"] == "왕복" else "one-way"
            cur_dep_str = st.session_state[k + "dep"].isoformat()
            cur_ret_str = st.session_state[k + "ret"].isoformat() if cur_trip_v == "round" else None
            dup = _find_same(cur_orig, cur_dest, cur_dep_str, cur_trip_v, cur_ret_str)

            st.session_state.setdefault(k + "inc", dup is None)

            with st.container(border=True):
                hcol1, hcol2 = st.columns([0.55, 5.45], vertical_alignment="center")
                inc = hcol1.checkbox("선택", key=k + "inc", label_visibility="collapsed")

                dest_info = shared.airport_info(cur_dest)
                flag = dest_info.get("flag") or "✈️"
                sched_s = f"{cur_dep_str} ~ {cur_ret_str}" if cur_ret_str else cur_dep_str
                target_v = float(st.session_state[k + "target"] or 0.0)
                target_badge = (
                    f'<span class="ap-badge teal">목표 {target_v:,.0f} {html.escape(st.session_state[k + "cur"])}</span>'
                    if target_v > 0 else '<span class="ap-badge line">목표가 미설정</span>'
                )
                dup_badge = (
                    f'<span class="ap-badge warn">이미 등록됨 ({shared.watch_code(dup)})</span>'
                    if dup else '<span class="ap-badge ok">등록 가능</span>'
                )
                dep_win_s = shared.time_window_parts(
                    shared.hour_value(st.session_state[k + "df"]),
                    shared.hour_value(st.session_state[k + "dt"]),
                )

                hcol2.markdown(
                    f'<div class="ap-wcard-head">'
                    f'<div class="ap-wcard-route">'
                    f'<span>{flag}</span>'
                    f'<span class="mono">{html.escape(cur_orig)} → {html.escape(cur_dest)}</span>'
                    f'<span>{html.escape(st.session_state[k + "label"] or dest_info["city"])}</span>'
                    f'<span class="ap-badge line">{html.escape(st.session_state[k + "trip"])}</span>'
                    f'<span class="ap-badge line">{html.escape(st.session_state[k + "stops"])}</span>'
                    f'{target_badge} {dup_badge}'
                    f'</div></div>'
                    f'<div class="ap-wcard-meta">'
                    f'일정 <b class="mono">{html.escape(sched_s)}</b> · '
                    f'출발 <b>{html.escape(dep_win_s)}</b> · '
                    f'성인 <b>{int(st.session_state[k + "adults"])}명</b>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

                with st.expander("세부 항목 수정", expanded=(len(drafts) == 1)):
                    e1, e2, e3 = st.columns([2.2, 1.4, 1.0])
                    e1.text_input("라벨", key=k + "label")
                    e2.radio("여행 유형", ["왕복", "편도"], horizontal=True, key=k + "trip")
                    e3.number_input("성인", min_value=1, max_value=9, key=k + "adults")

                    a1, a2 = st.columns(2)
                    a1.selectbox("출발 공항", airport_choices, key=k + "orig")
                    a2.selectbox("도착 공항", airport_choices, key=k + "dest")
                    if str(st.session_state[k + "orig"]).startswith("DIRECT") or str(st.session_state[k + "dest"]).startswith("DIRECT"):
                        da1, da2 = st.columns(2)
                        if str(st.session_state[k + "orig"]).startswith("DIRECT"):
                            da1.text_input("출발 IATA (3글자)", key=k + "orig_direct")
                        if str(st.session_state[k + "dest"]).startswith("DIRECT"):
                            da2.text_input("도착 IATA (3글자)", key=k + "dest_direct")

                    d1, d2, d3 = st.columns([1.4, 1.4, 1.4])
                    dep_val = d1.date_input("가는 날", min_value=today, key=k + "dep")
                    is_round_d = (st.session_state[k + "trip"] == "왕복")
                    if is_round_d:
                        if st.session_state[k + "ret"] <= dep_val:
                            st.session_state[k + "ret"] = dep_val + timedelta(days=3)
                        d2.date_input("오는 날", min_value=dep_val + timedelta(days=1), key=k + "ret")
                    else:
                        d2.text_input("오는 날", value="편도 (해당 없음)", disabled=True, key=k + "ret_dis")
                    d3.selectbox("경유 조건", shared.STOP_OPTIONS, key=k + "stops")

                    t1, t2, t3, t4 = st.columns([1.1, 1.1, 1.5, 0.9])
                    t1.selectbox("출발(이후)", shared.HOUR_OPTIONS, key=k + "df")
                    t2.selectbox("출발(까지)", shared.HOUR_OPTIONS, key=k + "dt")
                    t3.number_input("목표가 (0=미설정)", min_value=0.0, step=10000.0, key=k + "target")
                    t4.selectbox("통화", shared.CURRENCIES, key=k + "cur")

                    if is_round_d:
                        rt1, rt2 = st.columns(2)
                        rt1.selectbox("귀국 출발(이후)", shared.HOUR_OPTIONS, key=k + "rf")
                        rt2.selectbox("귀국 출발(까지)", shared.HOUR_OPTIONS, key=k + "rt")

            if inc:
                fin_orig = (st.session_state[k + "orig_direct"].strip().upper()
                            if str(st.session_state[k + "orig"]).startswith("DIRECT")
                            else shared.code_from_choice(st.session_state[k + "orig"]))
                fin_dest = (st.session_state[k + "dest_direct"].strip().upper()
                            if str(st.session_state[k + "dest"]).startswith("DIRECT")
                            else shared.code_from_choice(st.session_state[k + "dest"]))
                fin_trip = st.session_state[k + "trip"]
                fin_dep = st.session_state[k + "dep"]
                fin_ret = st.session_state[k + "ret"] if fin_trip == "왕복" else None
                df_v = shared.hour_value(st.session_state[k + "df"])
                dt_v = shared.hour_value(st.session_state[k + "dt"])
                rf_v = shared.hour_value(st.session_state[k + "rf"]) if fin_trip == "왕복" else None
                rt_v = shared.hour_value(st.session_state[k + "rt"]) if fin_trip == "왕복" else None

                errs = shared.validate_watch_input(fin_orig, fin_dest, fin_trip, fin_dep, fin_ret, df_v, dt_v, rf_v, rt_v)
                if errs:
                    validation_errors.append(f"[{idx + 1}번 조건] " + " / ".join(errs))
                else:
                    edited_selected.append({
                        "label": str(st.session_state[k + "label"]).strip(),
                        "origin": fin_orig,
                        "destination": fin_dest,
                        "trip_type": "round" if fin_trip == "왕복" else "one-way",
                        "depart_date": fin_dep.isoformat(),
                        "return_date": fin_ret.isoformat() if fin_ret else None,
                        "adults": int(st.session_state[k + "adults"]),
                        "currency": st.session_state[k + "cur"],
                        "target_price": float(st.session_state[k + "target"]) if float(st.session_state[k + "target"] or 0) > 0 else None,
                        "dep_hour_from": df_v,
                        "dep_hour_to": dt_v,
                        "ret_hour_from": rf_v,
                        "ret_hour_to": rt_v,
                        "max_stops": shared.stops_value(st.session_state[k + "stops"]),
                    })

        for ve in validation_errors:
            st.error(ve)

        do_check_nl = st.checkbox("등록 직후 현재 가격 1회 바로 조회", value=False, key="nl_check_after")

        bcol1, bcol2, _ = st.columns([2.0, 1.2, 2.8])
        if bcol1.button(
            f"선택한 {len(edited_selected):,}건 감시 등록",
            key="bulk_register",
            type="primary",
            width="stretch",
            disabled=(not edited_selected or bool(validation_errors)),
        ):
            fresh, skipped, seen = [], [], set()
            for item in edited_selected:
                uk = _watch_key(item["origin"], item["destination"], item["depart_date"],
                                item["trip_type"], item["return_date"])
                if _find_same(*uk[:4], uk[4]) is not None or uk in seen:
                    skipped.append(item.get("label") or f"{item['origin']}→{item['destination']}")
                else:
                    seen.add(uk)
                    fresh.append(item)

            added_ids: list[int] = []
            synced = True
            if fresh:
                def _bulk(dbase, _items=tuple(fresh), _ids=added_ids):
                    _ids.clear()
                    for it in _items:
                        _ids.append(dbase.add_watch(shared.draft_to_watch(it)))

                synced = shared.edit_with_sync(_bulk, f"feat: AI 문장으로 감시 조건 {len(fresh)}건 추가")
                if synced and do_check_nl and added_ids:
                    _check_newly_added(added_ids)

            if fresh and synced:
                st.session_state.pop("nl_drafts", None)
                msg = f"감시 조건 {len(fresh):,}건을 등록하였습니다."
                if skipped:
                    msg += f" (중복 제외: {', '.join(skipped)})"
                st.session_state["reg_flash"] = {"ok": True, "msg": msg}
            elif not fresh:
                st.session_state["reg_flash"] = {
                    "ok": False,
                    "msg": f"선택한 조건이 모두 이미 등록되어 있습니다. ({', '.join(skipped)})",
                }
            st.rerun()

        if bcol2.button("초안 비우기", key="clear_drafts", width="stretch"):
            st.session_state.pop("nl_drafts", None)
            st.rerun()


# ===========================================================================
# 2. 상세 직접 입력 (반응형 — st.form 미사용으로 왕복/직접입력 즉시 반영)
# ===========================================================================
elif cur_mode == REG_MODES[1]:
    airport_choices = shared.get_airport_choices(with_groups=True)

    if st.session_state.pop("_reset_manual_form", False):
        for k in ("f_label", "f_target", "f_extra_dests", "f_orig_direct", "f_dest_direct"):
            st.session_state.pop(k, None)

    # 기본값 안전 초기화 (왕복 기본, 과거 날짜 자동 보정)
    st.session_state.setdefault("f_label", "")
    st.session_state.setdefault("f_currency", "KRW")
    st.session_state.setdefault("f_origin_sel", shared.choice_from_code("ICN"))
    st.session_state.setdefault("f_dest_sel", shared.choice_from_code("DAD"))
    st.session_state.setdefault("f_orig_direct", "")
    st.session_state.setdefault("f_dest_direct", "")
    st.session_state.setdefault("f_extra_dests", [])
    st.session_state.setdefault("f_trip", "왕복")
    st.session_state.setdefault("f_adults", 1)

    if "f_depart" not in st.session_state or not isinstance(st.session_state["f_depart"], date) or st.session_state["f_depart"] < today:
        st.session_state["f_depart"] = today + timedelta(days=14)
    if "f_return" not in st.session_state or not isinstance(st.session_state["f_return"], date) or st.session_state["f_return"] <= st.session_state["f_depart"]:
        st.session_state["f_return"] = st.session_state["f_depart"] + timedelta(days=3)

    st.session_state.setdefault("f_depfrom", "제한없음")
    st.session_state.setdefault("f_depto", "제한없음")
    st.session_state.setdefault("f_stops", "직항만")
    st.session_state.setdefault("f_retfrom", "제한없음")
    st.session_state.setdefault("f_retto", "제한없음")
    st.session_state.setdefault("f_target", 0.0)
    st.session_state.setdefault("f_drop", 15)
    st.session_state.setdefault("f_pctile", 10)
    st.session_state.setdefault("f_cooldown", 6)

    def _apply_duration(nights: int) -> None:
        dep_cur = st.session_state.get("f_depart")
        base_d = dep_cur if isinstance(dep_cur, date) else (today + timedelta(days=14))
        st.session_state["f_return"] = base_d + timedelta(days=nights)

    with st.container(border=True):
        st.markdown(
            '<div style="font-size:15px;font-weight:700;color:#0f172a;margin-bottom:4px;">'
            '노선 · 일정 · 필터를 직접 지정해 등록합니다</div>'
            '<div style="font-size:12.5px;color:#556274;margin-bottom:14px;">'
            '왕복/편도 전환과 직접 입력 칸이 즉시 반응합니다. 추가 도착 공항을 고르면 같은 일정으로 함께 등록됩니다. '
            '<b>「○○ · 모든 공항」</b>을 고르면 그 도시의 공항마다 조건이 하나씩 등록됩니다 '
            '(예: 서울 모든 공항 → 상하이 모든 공항 = 인천·김포 × 푸동·홍차오 4건).</div>',
            unsafe_allow_html=True,
        )

        # 1) 여행 유형 · 인원 · 라벨 · 통화
        r1, r2, r3 = st.columns([1.4, 2.2, 1.0])
        trip = r1.radio("여행 유형", ["왕복", "편도"], horizontal=True, key="f_trip")
        label = r2.text_input("라벨 (구분용 이름)", key="f_label", placeholder="예) 겨울방학 다낭 (비워두면 자동 생성)")
        currency = r3.selectbox("통화", shared.CURRENCIES, key="f_currency")

        # 2) 출발 / 도착 공항 (DIRECT 선택 시 즉시 입력창 표시)
        acol1, acol2 = st.columns(2)
        origin_sel = acol1.selectbox("출발 공항", airport_choices, key="f_origin_sel")
        dest_sel = acol2.selectbox("도착 공항 (주 목적지)", airport_choices, key="f_dest_sel")

        direct_orig = ""
        direct_dest = ""
        if origin_sel.startswith("DIRECT") or dest_sel.startswith("DIRECT"):
            dc1, dc2 = st.columns(2)
            if origin_sel.startswith("DIRECT"):
                direct_orig = dc1.text_input(
                    "출발 공항 IATA 3글자 직접 입력", key="f_orig_direct", placeholder="예) ICN"
                ).upper().strip()
            if dest_sel.startswith("DIRECT"):
                direct_dest = dc2.text_input(
                    "도착 공항 IATA 3글자 직접 입력", key="f_dest_direct", placeholder="예) NRT"
                ).upper().strip()

        origin_codes = [direct_orig] if origin_sel.startswith("DIRECT") else shared.codes_from_choice(origin_sel)
        main_dest_codes = [direct_dest] if dest_sel.startswith("DIRECT") else shared.codes_from_choice(dest_sel)
        origin_codes = [c for c in origin_codes if c]
        main_dest_codes = [c for c in main_dest_codes if c]
        # 단일 조건 기준 검증·라벨용 대표 공항
        resolved_origin = origin_codes[0] if origin_codes else ""
        resolved_dest = main_dest_codes[0] if main_dest_codes else ""

        extra_choices = [
            c for c in airport_choices
            if not c.startswith("DIRECT") and c != dest_sel and c != origin_sel
        ]
        # 현재 선택된 추가 공항 중 유효한 것만 유지
        st.session_state["f_extra_dests"] = [
            c for c in st.session_state.get("f_extra_dests", []) if c in extra_choices
        ]
        extra_dests = st.multiselect(
            "추가 도착 공항 (선택 — 같은 일정으로 함께 등록할 여행지)",
            options=extra_choices,
            key="f_extra_dests",
            placeholder="예: 나트랑, 푸꾸옥 등 함께 감시할 공항 추가",
        )

        # 3) 일정 + 빠른 기간 선택 버튼
        dcol1, dcol2, dcol3 = st.columns([1.5, 1.5, 1.0])
        depart = dcol1.date_input("가는 날", min_value=today, key="f_depart")
        if trip == "왕복":
            if st.session_state["f_return"] <= depart:
                st.session_state["f_return"] = depart + timedelta(days=3)
            ret = dcol2.date_input("오는 날", min_value=depart + timedelta(days=1), key="f_return")
        else:
            ret = None
            dcol2.text_input("오는 날", value="편도 (해당 없음)", disabled=True, key="f_return_disabled")
        adults = dcol3.number_input("성인 인원", min_value=1, max_value=9, key="f_adults")

        if trip == "왕복":
            qcols = st.columns([1.2, 1, 1, 1, 1, 2.5], vertical_alignment="center")
            qcols[0].markdown('<span style="font-size:12px;color:#556274;font-weight:600;">기간 빠른 설정:</span>', unsafe_allow_html=True)
            for qidx, (qlabel, nights) in enumerate((("2박 3일", 2), ("3박 4일", 3), ("4박 5일", 4), ("일주일", 7)), start=1):
                qcols[qidx].button(
                    qlabel, key=f"qdur_{nights}", width="stretch",
                    on_click=_apply_duration, args=(nights,),
                )

        # 4) 시간대 · 경유 · 목표가
        t1, t2, t3 = st.columns(3)
        dep_from_s = t1.selectbox("출발 시간 (이후 포함)", shared.HOUR_OPTIONS, key="f_depfrom")
        dep_to_s = t2.selectbox("출발 시간 (까지 포함)", shared.HOUR_OPTIONS, key="f_depto")
        stops_s = t3.selectbox("경유 조건", shared.STOP_OPTIONS, key="f_stops")

        if trip == "왕복":
            rt1, rt2 = st.columns(2)
            ret_from_s = rt1.selectbox("귀국 출발 시간 (이후 포함)", shared.HOUR_OPTIONS, key="f_retfrom")
            ret_to_s = rt2.selectbox("귀국 출발 시간 (까지 포함)", shared.HOUR_OPTIONS, key="f_retto")
        else:
            ret_from_s, ret_to_s = "제한없음", "제한없음"

        target = st.number_input(
            f"목표가 ({currency}, 0 입력 시 하락률·백분위 규칙만 적용)",
            min_value=0.0,
            step=10000.0,
            key="f_target",
        )

        with st.expander("고급 알림 규칙 (하락률 · 백분위 · 쿨다운)"):
            g1, g2, g3 = st.columns(3)
            drop_pct = g1.slider("첫 관측가 대비 하락률 (%)", 5, 50, key="f_drop")
            pctile = g2.slider("하위 백분위 (%)", 1, 30, key="f_pctile")
            cooldown = g3.slider("알림 쿨다운 (시간)", 1, 24, key="f_cooldown")

        # 등록될 노선 조합 (출발 공항들 × 도착 공항들) + 실시간 중복 확인
        _trip_v = "round" if trip == "왕복" else "one-way"
        _ret_iso = ret.isoformat() if (trip == "왕복" and ret) else None
        all_dest_codes: list[str] = list(main_dest_codes)
        for ech in extra_dests:
            for c in shared.codes_from_choice(ech):
                if c not in all_dest_codes:
                    all_dest_codes.append(c)
        route_pairs = [(o, d) for o in origin_codes for d in all_dest_codes if o != d]
        new_pairs: list[tuple[str, str]] = []
        dup_pairs: list[tuple[tuple[str, str], Any]] = []
        for o, d in route_pairs:
            same = _find_same(o, d, depart.isoformat(), _trip_v, _ret_iso)
            if same is None:
                new_pairs.append((o, d))
            else:
                dup_pairs.append(((o, d), same))
        _dup = dup_pairs[0][1] if (dup_pairs and not new_pairs) else None

        if len(route_pairs) > 1 and new_pairs:
            st.info(
                f"등록될 조건 **{len(new_pairs):,}건**: "
                + ", ".join(f"{o}→{d}" for o, d in new_pairs)
                + (f"  (이미 있는 조합 제외: {', '.join(f'{o}→{d}' for (o, d), _ in dup_pairs)})"
                   if dup_pairs and new_pairs else "")
            )
        if _dup is not None:
            st.warning(
                f"동일한 노선·일정 조건이 이미 등록되어 있습니다: "
                + ", ".join(f"**{shared.watch_code(s)}**" for _, s in dup_pairs)
                + ". 다른 날짜나 도착지를 선택하거나 '조건 관리'에서 수정해 주세요."
            )

        do_check_manual = st.checkbox("등록 직후 현재 가격 1회 바로 조회", value=False, key="manual_check_after")
        submitted = st.button("감시 조건 등록", type="primary", width="stretch", key="btn_manual_submit")

    if submitted:
        dep_from_v = shared.hour_value(dep_from_s)
        dep_to_v = shared.hour_value(dep_to_s)
        ret_from_v = shared.hour_value(ret_from_s)
        ret_to_v = shared.hour_value(ret_to_s)
        # 조합이 여러 개면 첫 신규 조합 기준으로 입력값 검증 (날짜·시간대는 모든 조합 공통)
        v_orig, v_dest = new_pairs[0] if new_pairs else (resolved_origin, resolved_dest)
        errors = shared.validate_watch_input(
            v_orig, v_dest, trip, depart, ret,
            dep_from_v, dep_to_v, ret_from_v, ret_to_v,
        )
        if _dup is not None:
            errors.append(f"같은 노선·날짜의 조건이 이미 있습니다 ({shared.watch_code(_dup)}).")
        elif not new_pairs and not errors:
            errors.append("출발 공항과 도착 공항이 같아 등록할 노선이 없습니다.")

        if errors:
            for e in errors:
                st.error(e)
        else:
            watches_to_add: list[shared.WatchCondition] = []
            dest_city = (shared.airport_info(v_dest).get("city") or v_dest).split("(")[0].strip()
            auto_label = label.strip() or (
                f"{dest_city} {depart.month}/{depart.day} ~ {ret.month}/{ret.day}"
                if (trip == "왕복" and ret) else f"{dest_city} {depart.month}/{depart.day}"
            )
            watch = shared.draft_to_watch({
                "label": auto_label,
                "origin": new_pairs[0][0],
                "destination": new_pairs[0][1],
                "trip_type": _trip_v,
                "depart_date": depart.isoformat(),
                "return_date": _ret_iso,
                "adults": int(adults),
                "currency": currency,
                "target_price": float(target) if target > 0 else None,
                "dep_hour_from": dep_from_v,
                "dep_hour_to": dep_to_v,
                "ret_hour_from": ret_from_v if trip == "왕복" else None,
                "ret_hour_to": ret_to_v if trip == "왕복" else None,
                "max_stops": shared.stops_value(stops_s),
            })
            watch.drop_percent = float(drop_pct)
            watch.percentile = float(pctile)
            watch.cooldown_hours = float(cooldown)
            watches_to_add.append(watch)

            # 나머지 조합: 같은 일정·규칙으로 출발·도착 공항만 바꿔 추가
            # (라벨은 기존 '추가 도착 공항'과 같은 규칙으로 도착 도시에 맞춤)
            for o, d in new_pairs[1:]:
                w2 = shared.clone_watch_for_destination(base=watch, new_dest=d)
                w2.origin = o
                watches_to_add.append(w2)
            skipped_extra = [f"{o}→{d}" for (o, d), _ in dup_pairs]

            added_ids: list[int] = []

            def _bulk_add(d, _ws=tuple(watches_to_add), _ids=added_ids):
                _ids.clear()
                for w in _ws:
                    _ids.append(d.add_watch(w))

            synced = shared.edit_with_sync(
                _bulk_add,
                f"feat: 감시 조건 {len(watches_to_add)}건 추가 [{watch.label or watch.route_label}]",
            )
            if synced:
                if do_check_manual and added_ids:
                    _check_newly_added(added_ids)
                msg = f"감시 조건 {len(watches_to_add):,}건을 등록하였습니다. ({watch.label})"
                if skipped_extra:
                    msg += f" (중복 제외: {', '.join(skipped_extra)})"
                st.session_state["reg_flash"] = {"ok": True, "msg": msg}
                st.session_state["_reset_manual_form"] = True
            st.rerun()


# ===========================================================================
# 3. 기존 조건 복제 (다른 공항 / 새 날짜로 일괄 추가)
# ===========================================================================
elif cur_mode == REG_MODES[2]:
    if not registered:
        shared.render_empty_state(
            title="복제할 기존 감시 조건이 없습니다",
            desc="먼저 'AI 문장 등록' 또는 '상세 직접 입력'으로 첫 감시 조건을 등록해 주세요.",
            icon="🛫",
        )
    else:
        clone_id = st.session_state.pop("clone_watch_id", None) or st.session_state.get("selected_clone_watch_id")
        sorted_watches = sorted(registered, key=lambda w: w.id or 0, reverse=True)
        watch_map: dict[str, Any] = {}
        default_idx = 0
        for idx, w in enumerate(sorted_watches):
            dest_info = shared.airport_info(w.destination)
            exp_tag = " [만료]" if shared.is_expired(w) else ""
            desc = (
                f"[{shared.watch_code(w)}] {w.origin} → {w.destination} ({dest_info['city']} {dest_info['flag']}) | "
                f"{shared.schedule_text(w)}{exp_tag} | {w.label or '라벨 없음'}"
            )
            watch_map[desc] = w
            if clone_id and w.id == clone_id:
                default_idx = idx

        selected_desc = st.selectbox(
            "복제할 기준 조건 선택",
            options=list(watch_map.keys()),
            index=default_idx,
            key="clone_base_select",
        )
        base_w = watch_map[selected_desc]
        prev_base_id = st.session_state.get("selected_clone_watch_id")
        st.session_state["selected_clone_watch_id"] = base_w.id

        # 기준 조건 일정 (만료된 조건이라면 새 미래 날짜를 기본 제안)
        base_dep = shared.safe_date(base_w.depart_date) or (today + timedelta(days=14))
        base_ret = shared.safe_date(base_w.return_date)
        orig_dur = (base_ret - base_dep).days if (base_ret and base_ret > base_dep) else 3
        base_expired = base_dep < today

        if prev_base_id != base_w.id or "clone_dep_date" not in st.session_state:
            new_dep_default = (today + timedelta(days=14)) if base_expired else base_dep
            st.session_state["clone_dep_date"] = new_dep_default
            st.session_state["clone_ret_date"] = new_dep_default + timedelta(days=orig_dur)

        if base_expired:
            st.warning(
                f"선택한 기준 조건({base_w.depart_date})은 출발일이 이미 지났습니다. "
                "아래에서 새로운 여행 날짜를 확인·조정해 복제해 주세요."
            )

        with st.container(border=True):
            st.markdown("##### 1. 일정 확인 (필요 시 날짜 변경)")
            dc1, dc2 = st.columns(2)
            clone_dep = dc1.date_input("가는 날", min_value=today, key="clone_dep_date")
            if base_w.trip_type == "round":
                if st.session_state["clone_ret_date"] <= clone_dep:
                    st.session_state["clone_ret_date"] = clone_dep + timedelta(days=orig_dur)
                clone_ret = dc2.date_input("오는 날", min_value=clone_dep + timedelta(days=1), key="clone_ret_date")
            else:
                clone_ret = None
                dc2.text_input("오는 날", value="편도", disabled=True, key="clone_ret_dis")

            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
            st.markdown("##### 2. 추가할 도착 공항 선택")
            st.caption("원클릭 권역 프리셋을 누르면 아래 선택 목록에 공항들이 즉시 추가됩니다.")

            presets = shared.get_popular_region_presets()
            pr_cols = st.columns(4)
            all_choices = [c for c in shared.get_airport_choices(with_groups=True) if not c.startswith("DIRECT")]
            avail_choices = [c for c in all_choices if not c.startswith(base_w.origin)]

            if st.session_state.pop("_reset_clone_sel", False):
                st.session_state["clone_dest_multisel"] = []
                st.session_state["clone_direct_dest"] = ""

            st.session_state.setdefault("clone_dest_multisel", [])
            # 유효 옵션만 보존
            st.session_state["clone_dest_multisel"] = [
                c for c in st.session_state["clone_dest_multisel"] if c in avail_choices
            ]

            for pidx, (pname, pcodes) in enumerate(presets.items()):
                short_name = pname.split(" (")[0]
                if pr_cols[pidx % 4].button(short_name, key=f"preset_btn_{pidx}", width="stretch"):
                    cur_sel = list(st.session_state.get("clone_dest_multisel", []))
                    for c in pcodes:
                        ch = shared.choice_from_code(c)
                        if ch in avail_choices and ch not in cur_sel:
                            cur_sel.append(ch)
                    st.session_state["clone_dest_multisel"] = cur_sel
                    st.rerun()

            selected_dest_choices = st.multiselect(
                "도착 공항 다중 선택",
                options=avail_choices,
                key="clone_dest_multisel",
                placeholder="나트랑, 방콕, 후쿠오카, 도쿄 등 검색하여 선택...",
            )

            direct_input = st.text_input(
                "목록에 없는 IATA 3자리 코드 직접 입력 (선택, 쉼표 구분)",
                placeholder="예) CNX, USM",
                key="clone_direct_dest",
            )

            dest_codes: list[str] = []
            for ch in selected_dest_choices:
                for code in shared.codes_from_choice(ch):  # '모든 공항'이면 소속 공항 전부
                    if code and code not in dest_codes and code != base_w.origin:
                        dest_codes.append(code)
            if direct_input.strip():
                for raw in direct_input.split(","):
                    c = raw.strip().upper()
                    if re.fullmatch(r"[A-Z]{3}", c) and c not in dest_codes and c != base_w.origin:
                        dest_codes.append(c)

            st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
            st.markdown("##### 3. 목표가 · 라벨 옵션")
            oc1, oc2 = st.columns(2)
            with oc1:
                price_mode = st.radio(
                    "목표가 적용 방식",
                    options=["기준 조건과 동일", "목표가 미설정", "새 목표가 지정"],
                    index=0 if base_w.target_price else 1,
                    horizontal=True,
                    key="clone_price_mode",
                )
                custom_target = 0.0
                if price_mode == "새 목표가 지정":
                    custom_target = st.number_input(
                        f"일괄 목표가 ({base_w.currency})",
                        min_value=0.0, step=10000.0,
                        value=float(base_w.target_price or 0.0),
                        key="clone_custom_target",
                    )
            with oc2:
                label_rule = st.radio(
                    "라벨 생성 방식",
                    options=["도시명 자동 치환", "도시명 + 날짜", "접두사 지정"],
                    index=1 if base_expired else 0,
                    horizontal=True,
                    key="clone_label_rule",
                )
                custom_prefix = ""
                if label_rule == "접두사 지정":
                    custom_prefix = st.text_input("라벨 접두사", value=base_w.label or "여행", key="clone_custom_prefix")

        if dest_codes:
            dep_iso = clone_dep.isoformat()
            ret_iso = clone_ret.isoformat() if (base_w.trip_type == "round" and clone_ret) else None

            candidates_to_add: list[shared.WatchCondition] = []
            preview_rows = []
            for dcode in dest_codes:
                dinfo = shared.airport_info(dcode)
                city_clean = (dinfo["city"] or dcode).split("(")[0].strip()

                if label_rule == "도시명 자동 치환":
                    cloned_label = shared.suggest_cloned_label(base_w.label, base_w.origin, base_w.destination, dcode)
                elif label_rule == "도시명 + 날짜":
                    cloned_label = (
                        f"{city_clean} {clone_dep.month}/{clone_dep.day} ~ {clone_ret.month}/{clone_ret.day}"
                        if clone_ret else f"{city_clean} {clone_dep.month}/{clone_dep.day}"
                    )
                else:
                    cloned_label = f"{custom_prefix.strip()} · {city_clean}"

                if price_mode == "기준 조건과 동일":
                    tp = base_w.target_price
                elif price_mode == "목표가 미설정":
                    tp = None
                else:
                    tp = float(custom_target) if custom_target > 0 else None

                dup = _find_same(base_w.origin, dcode, dep_iso, base_w.trip_type, ret_iso)
                status = "✅ 등록 가능" if dup is None else f"⚠️ 이미 등록됨 ({shared.watch_code(dup)})"
                preview_rows.append({
                    "노선": f"{base_w.origin} → {dcode}",
                    "여행지": f"{dinfo['city']} {dinfo['flag']}",
                    "일정": f"{dep_iso} ~ {ret_iso}" if ret_iso else dep_iso,
                    "라벨": cloned_label,
                    "목표가": f"{tp:,.0f} {base_w.currency}" if tp else "하락률 규칙만",
                    "상태": status,
                })
                if dup is None:
                    candidates_to_add.append(
                        shared.clone_watch_for_destination(
                            base=base_w,
                            new_dest=dcode,
                            new_label=cloned_label,
                            new_target_price=tp,
                            new_depart_date=dep_iso,
                            new_return_date=ret_iso,
                        )
                    )

            st.dataframe(pd.DataFrame(preview_rows), width="stretch", hide_index=True)

            b1, b2, _ = st.columns([2.2, 1.2, 2.6])
            if b1.button(
                f"선택한 {len(candidates_to_add):,}건 일괄 등록",
                type="primary",
                width="stretch",
                disabled=(len(candidates_to_add) == 0),
                key="btn_execute_clone",
            ):
                def _bulk_clone(dbase, _ws=tuple(candidates_to_add)):
                    for w in _ws:
                        dbase.add_watch(w)

                synced = shared.edit_with_sync(
                    _bulk_clone,
                    f"feat: [{base_w.destination}] 기준 {len(candidates_to_add)}개 공항 감시 조건 일괄 복제",
                )
                if synced:
                    st.session_state["_reset_clone_sel"] = True
                    st.session_state["reg_flash"] = {
                        "ok": True,
                        "msg": f"감시 조건 {len(candidates_to_add):,}건을 복제 등록하였습니다.",
                    }
                st.rerun()

            if b2.button("선택 비우기", width="stretch", key="btn_clear_clone"):
                st.session_state["_reset_clone_sel"] = True
                st.rerun()
        else:
            st.info("위에서 추가할 도착 공항을 1개 이상 선택하거나 권역 프리셋 버튼을 눌러 주세요.")
