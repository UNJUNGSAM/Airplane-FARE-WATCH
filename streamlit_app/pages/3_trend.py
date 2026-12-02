"""가격 추이 페이지 - 최근 30일 최저가 이력과 판정 규칙."""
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

import altair as alt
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

shared.boot("trend", "가격 추이")

db = shared.get_db()
watches = db.list_watches(active_only=False)

if not watches:
    shared.page_header(
        eyebrow="Price history",
        title="가격 추이",
        desc="표시할 감시 조건이 없습니다.",
        attached=False,
    )
    shared.render_empty_state(
        title="등록된 감시 조건이 없습니다",
        desc="가격 추이를 분석할 감시 조건이 아직 없습니다. 조건 등록 페이지에서 원하는 일정을 추가해 주세요.",
        icon="📈",
        cta_label="감시 조건 등록하기",
        cta_page="pages/2_register.py",
    )
    st.stop()

# 항공편 조회 / 대시보드에서 특정 조건으로 넘어온 경우 상단에 우선 표시
focus_id = st.session_state.pop("chart_watch_id", None)
_watch_param = st.query_params.get("watch")
if _watch_param:
    try:
        focus_id = int(_watch_param)
    except (TypeError, ValueError):
        pass
    try:
        del st.query_params["watch"]
    except KeyError:
        pass

countries = sorted({shared.airport_info(w.destination)["country"] for w in watches})

shared.page_header(
    eyebrow="Price history",
    title="가격 추이",
    desc="등록된 감시 조건의 가격 변동 추이와 목표가 기준선을 한눈에 확인합니다.",
    meta_label="등록 조건",
    meta_value=f"{len(watches):,}건",
)

with shared.util_bar():
    u1, u2, u3, u4 = st.columns([2.0, 1.2, 1.1, 2.0], vertical_alignment="bottom")
    sel_search = u1.text_input("검색", placeholder="도시명, 공항, 라벨...", key="trend_search")
    sel_country = u2.selectbox("국가", ["전체"] + countries, key="trend_country")
    sel_state = u3.selectbox("상태", ["전체", "가동 중", "중지"], key="trend_state")
    sel_period = u4.radio("조회 기간", ["7일", "14일", "30일", "전체"], index=2,
                          horizontal=True, key="trend_period")

period_days = {"7일": 7, "14일": 14, "30일": 30, "전체": 9999}.get(sel_period, 30)
shown_watches = [
    w for w in watches
    if shared.watch_matches(w, sel_search, sel_country)
    and (sel_state == "전체"
         or (sel_state == "가동 중" and w.active)
         or (sel_state == "중지" and not w.active))
]
if focus_id is not None:
    shown_watches.sort(key=lambda w: (0 if w.id == focus_id else 1, 0 if w.active else 1, w.id or 0))
else:
    shown_watches.sort(key=lambda w: (0 if w.active else 1, w.id or 0))

if not shown_watches:
    st.info("선택한 필터 조건에 일치하는 감시 조건이 없습니다.")
    st.stop()

INK3, LINE, BLUE, NAVY = "#64748b", "#e2e8f0", "#0284c7", "#0f2942"
MONO = "IBM Plex Mono, Consolas, monospace"


def _render_trend_card(w, highlighted: bool = False):
    hist = db.get_history(w.id, days=period_days)
    stats = db.price_stats(w.id, days=period_days, percentile=w.percentile, history=hist)
    deal = shared.deal_status(stats, hist)
    search_url = shared.flights_search_url(w)
    sky_url = shared.skyscanner_search_url(w)

    dest_info = shared.airport_info(w.destination)
    flag = dest_info.get("flag") or "✈️"
    focus_badge = ' <span class="ap-badge navy">선택한 조건</span>' if highlighted else ""

    with st.container(border=True):
        h1, h2 = st.columns([3.5, 1.5], vertical_alignment="center")
        with h1:
            st.markdown(
                f'<div style="font-size:16px;font-weight:700;color:#0f172a;display:flex;align-items:center;gap:6px;flex-wrap:wrap;">'
                f'<span>{flag}</span>'
                f'<span class="mono" style="color:#0284c7;font-size:13px;">{shared.watch_code(w)}</span>'
                f'<span class="mono">{html.escape(w.origin)} → {html.escape(w.destination)}</span>'
                f'<span>{html.escape(shared.route_title(w))}</span>'
                f'<span style="font-size:12.5px;color:#64748b;font-weight:500;">({shared.schedule_text(w)})</span>'
                f'{shared.deal_badge_html(deal)}{focus_badge}'
                f'</div>',
                unsafe_allow_html=True,
            )
        with h2:
            st.markdown(
                f'<div style="display:flex;gap:10px;justify-content:flex-end;align-items:center;">'
                f'<a class="ap-link" href="{search_url}" target="_blank" rel="noopener">구글 항공권 ↗</a>'
                f'<span style="color:#cbd5e1;">·</span>'
                f'<a class="ap-link" href="{sky_url}" target="_blank" rel="noopener">스카이스캐너 ↗</a>'
                f'</div>',
                unsafe_allow_html=True,
            )

        if not hist:
            st.markdown(
                '<div style="padding:14px 4px;color:#64748b;font-size:13px;">'
                '아직 가격 데이터가 충분하지 않습니다. 항공편 조회 또는 대시보드에서 <b>지금 조회</b>를 누르시면 즉시 기록됩니다.</div>',
                unsafe_allow_html=True,
            )
            return

        df = pd.DataFrame(hist)
        df["checked_at"] = pd.to_datetime(df["checked_at"])
        df = df[["checked_at", "price"]].rename(columns={"checked_at": "시각", "price": "최저가"})

        base = alt.Chart(df).encode(
            x=alt.X("시각:T", title=None,
                    axis=alt.Axis(format="%m-%d", labelAngle=0, tickCount=6, grid=False)),
            y=alt.Y("최저가:Q", title=None,
                    scale=alt.Scale(zero=False, nice=True),
                    axis=alt.Axis(format=",.0f", tickCount=4, gridColor=LINE, gridDash=[2, 3])),
        )
        layers = [
            base.mark_area(color=BLUE, opacity=0.08),
            base.mark_line(color=BLUE, strokeWidth=2.2, interpolate="monotone"),
        ]
        if w.target_price:
            tdf = pd.DataFrame({"목표가": [float(w.target_price)]})
            layers.append(
                alt.Chart(tdf).mark_rule(color=NAVY, strokeDash=[6, 4], strokeWidth=1.4)
                .encode(y="목표가:Q")
            )
        last_df = df.tail(1)
        layers += [
            alt.Chart(last_df).mark_point(size=90, color=NAVY, filled=True, opacity=1)
            .encode(x="시각:T", y="최저가:Q",
                    tooltip=[alt.Tooltip("시각:T", format="%Y-%m-%d %H:%M"),
                             alt.Tooltip("최저가:Q", format=",.0f")]),
            base.mark_circle(size=60, opacity=0).encode(
                tooltip=[alt.Tooltip("시각:T", format="%Y-%m-%d %H:%M"),
                         alt.Tooltip("최저가:Q", format=",.0f")]),
        ]

        chart = (
            alt.layer(*layers)
            .properties(height=230, width="container")
            .configure_view(strokeWidth=0)
            .configure_axis(labelFont=MONO, labelColor=INK3, labelFontSize=11,
                            domainColor=LINE, tickColor=LINE)
        )

        chart_col, rule_col = st.columns([2.5, 1.0], gap="medium")
        with chart_col:
            st.altair_chart(chart, width="stretch")

        with rule_col:
            disc_first = deal.get("discount_first") or 0
            disc_avg = deal.get("discount_avg") or 0
            tp = deal.get("trend_pct")
            trend_cell = ('<b>비교 기준 없음</b>' if tp is None else
                          f'<b class="mono">{"▼" if tp < 0 else "▲"} {abs(tp):.1f}%</b>')
            st.markdown(
                '<div class="ap-slab" style="padding:12px 14px;">'
                f'<div class="kv"><span>판정 결과</span>'
                f'<span class="st">{shared.deal_text(deal)}</span></div>'
                f'<div class="kv"><span>직전 대비</span>{trend_cell}</div>'
                f'<div class="kv"><span>첫 관측가 대비</span>'
                f'<b class="mono">{"▼" if disc_first > 0 else "▲"} {abs(disc_first):.1f}%</b></div>'
                f'<div class="kv"><span>평균 대비</span>'
                f'<b class="mono">{"▼" if disc_avg > 0 else "▲"} {abs(disc_avg):.1f}%</b></div>'
                f'<div class="kv"><span>관측 횟수</span>'
                f'<b class="mono">{stats.get("count", 0):,}회</b></div>'
                '</div>',
                unsafe_allow_html=True,
            )

        figures = [
            ("현재가", shared.num(stats.get("last")), True),
            (f"{sel_period} 최저", shared.num(stats.get("min")), True),
            (f"{sel_period} 평균", shared.num(stats.get("avg")), True),
            ("목표가",
             shared.num(w.target_price) if w.target_price
             else '<span class="ap-figure-none">미설정</span>',
             bool(w.target_price)),
        ]
        st.markdown(
            '<div class="ap-panel" style="margin-top:8px;margin-bottom:0;"><div class="ap-figures">'
            + "".join(
                f'<div class="ap-figure"><div class="k">{k}</div>'
                f'<div class="v">{v}'
                + (f'<span class="cur">{w.currency}</span>' if show_cur else "")
                + '</div></div>'
                for k, v, show_cur in figures
            )
            + "</div></div>",
            unsafe_allow_html=True,
        )


for w in shown_watches:
    _render_trend_card(w, highlighted=(focus_id is not None and w.id == focus_id))
