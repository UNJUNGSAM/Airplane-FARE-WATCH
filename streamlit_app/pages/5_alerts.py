"""알림 기록 페이지 - 발송된 핫딜 알림 이력."""
from __future__ import annotations

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HERE = Path(__file__).resolve().parent.parent
for _p in (str(HERE), str(ROOT)):
    while _p in sys.path:
        sys.path.remove(_p)
    sys.path.insert(0, _p)

import pandas as pd
import streamlit as st

import shared

_NEEDS_SHARED = "2026-12-02.01"
if getattr(shared, "SHARED_REVISION", "") < _NEEDS_SHARED:
    st.error(
        "**배포된 새 코드가 아직 적용되지 않았습니다.** "
        "**[Manage app] → [⋮] → [Reboot app]** 으로 앱을 완전히 재시작하여 주십시오."
    )
    st.stop()

shared.boot("alerts", "알림 기록")

db = shared.get_db()
notis = db.list_notifications(limit=200)
routes = sorted({str(n["label"] or "-") for n in notis})

shared.page_header(
    eyebrow="Alert log",
    title="알림 발송 기록",
    desc="핫딜로 판정하여 텔레그램으로 발송한 알림의 이력을 조회하고 CSV로 내보냅니다.",
    meta_label="최근 발송",
    meta_value=shared.ts(notis[0]["sent_at"]) if notis else "기록 없음",
)

with shared.util_bar():
    a1, a2, a3 = st.columns([2.0, 2.2, 1.4], vertical_alignment="bottom")
    sel_route = a1.selectbox("노선 필터", ["전체"] + routes, key="alert_route")
    sel_kw = a2.text_input("판정 사유/키워드 검색", placeholder="예: 목표가, 하락, 백분위...", key="alert_kw")
    df_export = pd.DataFrame(notis) if notis else pd.DataFrame()
    if not df_export.empty:
        csv_data = df_export.to_csv(index=False).encode("utf-8-sig")
        a3.download_button(
            "📥 CSV 다운로드",
            data=csv_data,
            file_name="flight_alerts_log.csv",
            mime="text/csv",
            width="stretch",
        )
    else:
        a3.button("📥 CSV 다운로드", disabled=True, width="stretch", key="csv_dis")

if not notis:
    shared.render_empty_state(
        title="발송된 알림 기록이 없습니다",
        desc="조건에 부합하는 핫딜(목표가 이하 또는 급락)이 발생하면 텔레그램으로 즉시 알림을 발송하고 이곳에 상세 기록을 보관합니다.",
        icon="🔔",
        cta_label="감시 현황 대시보드로 이동",
        cta_page="app.py",
    )
    st.stop()

kw = (sel_kw or "").strip().lower()
shown = [
    n for n in notis
    if (sel_route == "전체" or str(n["label"] or "-") == sel_route)
    and (not kw or kw in str(n.get("reason") or "").lower() or kw in str(n.get("label") or "").lower())
]

if not shown:
    st.info("선택한 노선 또는 키워드에 해당하는 알림 기록이 없습니다.")
else:
    rows = "".join(
        f'<tr><td class="mono">{shared.ts(n["sent_at"])}</td>'
        f'<td><b>{html.escape(str(n["label"] or "-"))}</b></td>'
        f'<td class="num mono" style="font-weight:700;color:#0f172a;">{shared.num(n["price"])}</td>'
        f'<td>{html.escape(str(n["reason"] or "-"))}</td></tr>'
        for n in shown
    )
    st.markdown(
        f'<div class="ap-panel"><div class="ap-panel-h">알림 기록'
        f'<span class="n">{len(shown):,} / 전체 {len(notis):,}건</span></div>'
        f'<div class="ap-scroll"><table class="ap-simple"><thead><tr>'
        f'<th style="width:165px;">발송 시각</th><th style="width:210px;">노선</th>'
        f'<th class="num" style="width:120px;">가격</th>'
        f'<th>판정 사유</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></div></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="ap-note">누적 {len(notis):,}건의 알림을 텔레그램으로 발송하였습니다. '
        '판정 기준은 조건별 목표가·하락률·백분위 규칙을 따릅니다.</div>',
        unsafe_allow_html=True,
    )
