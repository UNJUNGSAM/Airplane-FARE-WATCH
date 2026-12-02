"""설정 페이지 - 연동 상태, 자동 깨우기(Keep-Alive) 안내 및 동작 방식."""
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

_NEEDS_SHARED = "2026-12-02.04"
if getattr(shared, "SHARED_REVISION", "") < _NEEDS_SHARED:
    st.error(
        "**배포된 새 코드가 아직 적용되지 않았습니다.** "
        "**[Manage app] → [⋮] → [Reboot app]** 으로 앱을 완전히 재시작하여 주십시오."
    )
    st.stop()

shared.boot("settings", "설정")

cfg = shared.config
eng = shared.engine_state()

shared.page_header(
    eyebrow="Settings",
    title="연동 상태 및 시스템 설정",
    desc="감시 파이프라인(SerpApi · Gemini · Telegram · GitHub) 연동 상태와 절전 방지 설정을 확인합니다.",
    meta_label="운영 상태",
    meta_value=eng["label"],
    attached=False,
)


def status_panel(name: str, ok: bool, ok_text: str, ng_text: str, rows: list[tuple]) -> str:
    dot = "dot-ok" if ok else "dot-warn"
    badge = ("ok", ok_text) if ok else ("warn", ng_text)
    body = "".join(f'<div class="ap-kv"><span>{k}</span><b>{v}</b></div>' for k, v in rows)
    return (f'<div class="ap-panel"><div class="ap-panel-h">{name}'
            f'<span class="ap-badge {badge[0]}"><span class="ap-dot {dot}"></span>'
            f'{badge[1]}</span></div><div class="ap-panel-b">{body}</div></div>')


r1c1, r1c2 = st.columns(2, gap="medium")
with r1c1:
    st.markdown(
        status_panel(
            "SerpApi 항공권 조회", shared.config.serpapi_ready(), "연동됨", "미설정",
            [("조회 엔진", '<span class="mono">Google Flights (SerpApi)</span>'),
             ("API 키", f'<span class="mono">{shared.mask(shared.config.SERPAPI_API_KEY)}</span>'),
             ("용도", "실시간 항공권 최저가 조회 (월 250회 무료)")],
        ),
        unsafe_allow_html=True,
    )
    if shared.config.serpapi_ready():
        if st.button("SerpApi 연결 · 잔여 횟수 확인", key="test_serpapi", type="primary", width="stretch"):
            with st.spinner("SerpApi 계정과 이번 달 잔여 횟수를 확인하고 있습니다..."):
                ok, msg = shared.check_serpapi_account(shared.config.SERPAPI_API_KEY or "")
            if ok:
                st.success(msg)
            else:
                st.error(msg)

with r1c2:
    st.markdown(
        status_panel(
            "Gemini AI", shared.config.gemini_ready(), "연동됨", "미설정",
            [("기본 모델", f'<span class="mono">{shared.config.GEMINI_MODEL}</span>'),
             ("API 키", f'<span class="mono">{shared.mask(shared.config.GEMINI_API_KEY)}</span>'),
             ("용도", "자연어 조건 분석 · 알림 요약")],
        ),
        unsafe_allow_html=True,
    )
    if shared.config.gemini_ready():
        if st.button("Gemini 호출 테스트", key="test_gemini", width="stretch"):
            with st.spinner("Gemini API 호출을 테스트하고 있습니다..."):
                try:
                    res = shared.get_gemini().parse_watch_query("다음 달 도쿄 3박 4일 직항 왕복 40만원 이하")
                    st.success(f"Gemini API 연동이 정상 작동합니다! ({res[0]['origin']}→{res[0]['destination']})")
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Gemini 호출 실패: {exc}")

r2c1, r2c2 = st.columns(2, gap="medium")
with r2c1:
    st.markdown(
        status_panel(
            "Telegram 알림", shared.config.telegram_ready(), "연동됨", "미설정",
            [("봇 토큰", f'<span class="mono">{shared.mask(shared.config.TELEGRAM_BOT_TOKEN)}</span>'),
             ("Chat ID", f'<span class="mono">{shared.config.TELEGRAM_CHAT_ID or "미설정"}</span>'),
             ("용도", "핫딜 판정 시 즉시 알림")],
        ),
        unsafe_allow_html=True,
    )
    if shared.config.telegram_ready():
        if st.button("텔레그램 테스트 메시지 발송", key="test_telegram", width="stretch"):
            with st.spinner("텔레그램으로 테스트 메시지를 전송하고 있습니다..."):
                ok, msg = shared.notifier.send_test_message()
            if ok:
                st.success(msg)
            else:
                st.error(msg)

with r2c2:
    st.markdown(
        status_panel(
            "GitHub 동기화", shared.github_sync.ready(), "연동됨", "로컬 모드",
            [("저장소", f'<span class="mono">{shared.config.GITHUB_REPO or "미설정"}</span>'),
             ("브랜치", f'<span class="mono">{shared.config.GITHUB_BRANCH or "-"}</span>'),
             ("토큰", f'<span class="mono">{shared.mask(shared.config.GITHUB_TOKEN)}</span>')],
        ),
        unsafe_allow_html=True,
    )
    if shared.github_sync.ready():
        if st.button("GitHub 토큰 연결 테스트", key="test_github", width="stretch"):
            with st.spinner("GitHub 토큰과 저장소 권한을 확인하고 있습니다..."):
                ok, msg = shared.github_sync.test_connection()
            if ok:
                st.success(msg)
            else:
                st.error(msg)

if not shared.config.serpapi_ready():
    st.warning(
        "**SerpApi API 키(`SERPAPI_API_KEY`)가 미설정 상태입니다.** "
        "Streamlit Cloud에서는 Google 직접 조회가 차단되므로, "
        "**Manage app → Settings → Secrets**에 `SERPAPI_API_KEY = \"내_API_키\"`를 추가하거나 "
        "아래 임시 입력 칸에 넣어 바로 테스트해 주세요."
    )

if not shared.github_sync.ready():
    st.info(
        "GitHub 동기화가 설정되지 않아 로컬 모드로 동작합니다. 클라우드 배포 시 조건 변경을 "
        "자동 감시에 반영하려면 저장소 토큰 설정이 필요합니다."
    )

if not shared.auth_enabled():
    st.error(
        "**접근 비밀번호가 설정되지 않았습니다.** 지금은 이 주소를 아는 누구나 감시 조건을 "
        "추가·삭제하고 텔레그램 발송까지 시킬 수 있습니다. Secrets에 `APP_PASSWORD` 를 추가하여 주십시오."
    )
else:
    ac1, ac2 = st.columns([3.8, 1.2], vertical_alignment="center")
    ac1.success("🔒 **접근 비밀번호 보호 활성** — 같은 브라우저에서는 90일간 자동 로그인됩니다.")
    if ac2.button("이 브라우저 로그아웃", key="btn_browser_logout", width="stretch"):
        shared.logout()
        st.rerun()

# ---------------------------------------------------------------------------
# 브라우저 세션 임시 키 입력
# ---------------------------------------------------------------------------
_ready_all = cfg.serpapi_ready() and cfg.gemini_ready() and cfg.telegram_ready()
with st.expander("⚙️ 이 브라우저 세션에서만 키를 임시로 적용하기", expanded=not _ready_all):
    st.markdown(
        '<div style="font-size:13px;color:#475569;margin-bottom:12px;">'
        '아래 입력값은 <b>지금 이 브라우저 세션에서만</b> 사용됩니다. 상시 운영에는 Streamlit Cloud의 '
        '<b>Secrets</b> 또는 로컬 <code>.env</code>를 사용하여 주십시오.</div>',
        unsafe_allow_html=True,
    )

    def _ph(key: str) -> str:
        return "이미 설정됨 - 바꿀 때만 입력" if cfg.get_secret(key) else "미설정 - 여기에 붙여넣기"

    with st.form("quick_keys_form", border=False):
        k0, k1 = st.columns(2)
        in_serp = k0.text_input("SerpApi API 키 (항공권 조회)", value="", type="password",
                                placeholder=_ph("SERPAPI_API_KEY"))
        in_gemini = k1.text_input("Gemini API 키 (AIza...)", value="", type="password",
                                  placeholder=_ph("GEMINI_API_KEY"))

        k2, k3 = st.columns(2)
        in_tg_tok = k2.text_input("텔레그램 봇 토큰 (123456:ABC...)", value="", type="password",
                                  placeholder=_ph("TELEGRAM_BOT_TOKEN"))
        in_tg_cid = k3.text_input("텔레그램 Chat ID (숫자)", value="",
                                  placeholder=_ph("TELEGRAM_CHAT_ID"))

        k4, k5 = st.columns(2)
        in_gh_repo = k4.text_input("GitHub 저장소 (아이디/저장소명)", value="",
                                   placeholder=_ph("GITHUB_REPO") + " (예: UNJUNGSAM/Airplane-FARE-WATCH)")
        in_gh_tok = k5.text_input("GitHub 토큰 (선택, ghp_...)", value="", type="password",
                                  placeholder=_ph("GITHUB_TOKEN"))

        b1, b2 = st.columns([3, 1])
        btn_save = b1.form_submit_button("💾 이 세션에 임시 적용", type="primary", width="stretch")
        btn_clear = b2.form_submit_button("임시값 해제", width="stretch")

    if btn_save:
        applied = []
        for label, key, raw in (
            ("SerpApi", "SERPAPI_API_KEY", in_serp),
            ("Gemini", "GEMINI_API_KEY", in_gemini),
            ("텔레그램 토큰", "TELEGRAM_BOT_TOKEN", in_tg_tok),
            ("텔레그램 Chat ID", "TELEGRAM_CHAT_ID", in_tg_cid),
            ("GitHub 저장소", "GITHUB_REPO", in_gh_repo),
            ("GitHub 토큰", "GITHUB_TOKEN", in_gh_tok),
        ):
            if raw.strip():
                cfg.set_session_override(key, raw)
                applied.append(label)
        if applied:
            st.success("이번 세션에 적용하였습니다: " + ", ".join(applied))
            st.rerun()
        else:
            st.info("입력된 값이 없습니다.")

    if btn_clear:
        cfg.clear_session_overrides()
        st.success("세션 임시값을 모두 해제하였습니다.")
        st.rerun()

# ---------------------------------------------------------------------------
# 사이트 절전('in the oven' / 베이크) 방지 Keep-Alive 안내
# ---------------------------------------------------------------------------
shared.section("사이트 절전 방지 (Keep-Alive)")
st.markdown(
    """
    <div class="ap-panel">
      <div class="ap-panel-h">
        Streamlit Cloud 자동 깨우기 워크플로우
        <span class="ap-badge ok"><span class="ap-dot dot-ok"></span>6시간마다 자동 접속</span>
      </div>
      <div class="ap-panel-b" style="padding-top:12px;font-size:13px;line-height:1.7;color:#334155;">
        Streamlit Community Cloud는 일정 시간 방문이 없으면 앱을 절전 상태로 전환하며, 다시 열 때
        <b>"Your app is in the oven..."(베이크/재기동)</b> 화면이 1~2분간 표시됩니다.<br>
        이를 막기 위해 <code>.github/workflows/keep-alive.yml</code>이 <b>6시간마다 실제 헤드리스 브라우저(Chromium)로 앱에 접속</b>해
        WebSocket 세션을 유지하고, 혹시 절전 상태라면 깨우기 버튼을 자동으로 눌러 줍니다.<br><br>
        <b>최초 1회 설정 방법:</b> GitHub 저장소 → <b>Settings</b> → <b>Secrets and variables</b> → <b>Actions</b> →
        <b>Variables</b> 탭 → <b>New repository variable</b>:<br>
        • Name: <code>STREAMLIT_APP_URL</code> (앱이 여러 개면 <code>STREAMLIT_APP_URLS</code>에 쉼표로 구분)<br>
        • Value: 이 사이트 주소 (예: <code>https://내-앱-주소.streamlit.app</code>)
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.expander("🔍 연동 상태 진단 도우미 (클릭하여 확인)"):
    info = cfg.runtime_info()
    st.markdown("**0. 지금 실행 중인 설정 모듈:**")
    st.code(
        f"config 리비전 : {info['revision']}\n"
        f"shared 리비전 : {shared.SHARED_REVISION}\n"
        f"config 파일   : {info['file']}\n"
        f"작업 디렉터리 : {info['cwd']}"
    )

    st.markdown("**1. Streamlit Secrets에 등록된 키 목록:**")
    sec_keys = []
    try:
        if hasattr(st, "secrets") and st.secrets is not None:
            sec_keys = list(st.secrets.keys())
    except Exception as e:  # noqa: BLE001
        sec_keys = [f"조회 에러: {e}"]

    if not sec_keys:
        st.warning(
            "현재 Streamlit Secrets가 비어 있습니다. [Manage app] → [⋮] → [Settings] → "
            "[Secrets]에 입력 후 [Save]를 눌러주세요."
        )
    elif shared.auth_enabled():
        st.success(f"현재 인식된 Secrets 키 목록: `{', '.join(str(k) for k in sec_keys)}`")
    else:
        st.info(f"Secrets {len(sec_keys)}개를 인식하였습니다. "
                "키 이름은 비밀번호(APP_PASSWORD) 설정 후에 표시합니다.")

    st.markdown("**2. 각 항목별 실제 감지 여부와 출처:**")
    lines = []
    for key, optional in (
        ("SERPAPI_API_KEY", False),
        ("GEMINI_API_KEY", False),
        ("GEMINI_MODEL", True),
        ("TELEGRAM_BOT_TOKEN", False),
        ("TELEGRAM_CHAT_ID", False),
        ("GITHUB_REPO", True),
        ("GITHUB_TOKEN", True),
        ("APP_PASSWORD", True),
    ):
        val = cfg.get_secret(key)
        if val:
            shown = str(val) if key in ("TELEGRAM_CHAT_ID", "GEMINI_MODEL") else shared.mask(val)
            lines.append(f"• {key}: 연동 완료 ({shown}) ← {cfg.secret_source(key)}")
        else:
            default = shared.config_default(key)
            if default:
                lines.append(f"• {key}: 미설정 - 기본값 사용 ({default})")
            else:
                lines.append(f"• {key}: {'미설정 (선택)' if optional else '미인식 (None)'}")
    st.code("\n".join(lines))

# ---------------------------------------------------------------------------
shared.section("동작 방식")

steps = [
    ("01", "자동 수집",
     f"GitHub Actions가 {shared.CHECK_INTERVAL_TEXT}마다 monitor.py를 실행하여 "
     "모든 가동 조건의 구글 항공권 최저가와 상위 항공편을 기록합니다."),
    ("02", "판정",
     "규칙 엔진이 목표가 도달·첫 관측가 대비 하락·하위 백분위 세 가지를 검사합니다."),
    ("03", "알림",
     "하나라도 충족하면 텔레그램으로 즉시 발송하고 알림 기록에 남깁니다."),
    ("04", "반영",
     "갱신된 DB는 저장소에 커밋되며, 콘솔에서 조건을 변경하면 다음 주기부터 적용합니다."),
]
st.markdown(
    '<div class="ap-panel">'
    + "".join(
        f'<div class="ap-row" style="grid-template-columns:56px 150px minmax(0,1fr);">'
        f'<div class="ap-rank">{no}</div>'
        f'<div style="font-size:13.5px;font-weight:700;color:#0f172a;">{title}</div>'
        f'<div class="ap-sub" style="margin-top:0;">{body}</div></div>'
        for no, title, body in steps
    )
    + "</div>",
    unsafe_allow_html=True,
)
