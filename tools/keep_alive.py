"""Streamlit Community Cloud 절전(휴면 / 'in the oven') 방지 Keep-Alive 스크립트.

Streamlit Community Cloud는 일정 시간 브라우저(WebSocket) 접속이 없으면
컨테이너를 절전 상태로 전환하고, 재접속 시 "Your app is in the oven..."
(재기동/베이크) 화면을 표시한다. 단순 curl(HTTP GET)은 정적 HTML만 받아가므로
절전 타이머가 초기화되지 않는다.

이 스크립트는 Headless Chromium(Playwright)으로 실제 브라우저 세션을 열어
1) 앱이 절전 상태면 "Yes, get this app back up!" 버튼을 자동 클릭해 깨우고,
2) Streamlit WebSocket 연결이 완료될 때까지 대기한 뒤 일정 시간 머물러
   Community Cloud의 비활성 타이머를 정상적으로 초기화한다.

사용법:
    STREAMLIT_APP_URL="https://my-app.streamlit.app" python tools/keep_alive.py
    python tools/keep_alive.py https://app1.streamlit.app https://app2.streamlit.app
"""
from __future__ import annotations

import logging
import os
import re
import sys
import time
from typing import Iterable

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("keep-alive")

WAKE_BUTTON_SELECTORS = (
    'button[data-testid="wakeup-button-owner"]',
    'button[data-testid="wakeup-button-viewer"]',
    'button:has-text("Yes, get this app back up")',
    'button:has-text("get this app back up")',
    'button:has-text("Wake up")',
)


def parse_urls(args: Iterable[str]) -> list[str]:
    """CLI 인자 또는 환경변수에서 유효한 http(s) URL 목록을 중복 없이 추출."""
    raw_items: list[str] = list(args)
    if not raw_items:
        for env_key in ("STREAMLIT_APP_URLS", "STREAMLIT_APP_URL"):
            val = os.environ.get(env_key, "").strip()
            if val:
                raw_items.append(val)
                break

    urls: list[str] = []
    for chunk in raw_items:
        for part in re.split(r"[\s,;]+", chunk.strip()):
            u = part.strip()
            if u.startswith(("http://", "https://")) and u not in urls:
                urls.append(u)
    return urls


def _find_and_click_wake(page) -> bool:
    """메인 페이지 및 iframe 안에서 Streamlit 절전 해제 버튼을 찾아 클릭."""
    frames = [page] + [f for f in page.frames if f != page.main_frame]
    for frame in frames:
        for sel in WAKE_BUTTON_SELECTORS:
            try:
                loc = frame.locator(sel).first
                if loc.is_visible(timeout=800):
                    logger.info("절전 화면 감지 (%s) -> 깨우기 버튼 클릭", sel)
                    loc.click(timeout=5000)
                    return True
            except Exception:  # noqa: BLE001
                continue
    return False


def _app_is_ready(page) -> bool:
    """Streamlit 앱 본체(stApp)가 렌더링되었는지 확인."""
    frames = [page] + [f for f in page.frames if f != page.main_frame]
    for frame in frames:
        try:
            if frame.locator('[data-testid="stApp"]').first.is_visible(timeout=500):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _is_baking(page) -> bool:
    """'in the oven' 등 기동 중 안내 화면인지 판별 (메인 + iframe 포함)."""
    frames = [page] + [f for f in page.frames if f != page.main_frame]
    for frame in frames:
        try:
            body = (frame.inner_text("body", timeout=1000) or "").lower()
            if any(k in body for k in ("in the oven", "getting your app ready", "spinning up", "waking up")):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def ping_url(browser, url: str, wake_wait_sec: int = 180, dwell_sec: int = 15) -> tuple[bool, str]:
    """URL 1개를 실제 브라우저로 방문하여 활성 상태를 유지한다."""
    context = browser.new_context(
        viewport={"width": 1280, "height": 800},
        user_agent=(
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
    )
    page = context.new_page()
    ws_connected = False

    def _on_ws(ws) -> None:
        nonlocal ws_connected
        if "_stcore/stream" in (ws.url or ""):
            ws_connected = True

    page.on("websocket", _on_ws)
    try:
        logger.info("접속 시작: %s", url)
        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        time.sleep(4)

        woken = _find_and_click_wake(page)
        deadline = time.monotonic() + (wake_wait_sec if (woken or _is_baking(page)) else 45)

        ready = False
        while time.monotonic() < deadline:
            if _app_is_ready(page):
                ready = True
                break
            if not woken and _find_and_click_wake(page):
                woken = True
                deadline = max(deadline, time.monotonic() + wake_wait_sec)
            elif _is_baking(page):
                deadline = max(deadline, time.monotonic() + 60)
            time.sleep(3)

        if ready:
            # 실제 브라우저 활동 신호(마우스 이동·스크롤)를 보내 Community Cloud 비활성 타이머를 확실히 초기화
            try:
                page.mouse.move(320, 260)
                page.mouse.wheel(0, 120)
            except Exception:  # noqa: BLE001
                pass
            logger.info(
                "앱 렌더링 확인 완료 (%s, ws=%s) — WebSocket 활성 유지 %d초 대기",
                url, "연결됨" if ws_connected else "확인중", dwell_sec,
            )
            time.sleep(dwell_sec)
            status = "WOKEN_UP" if woken else "ALIVE"
            logger.info("[%s] %s (ws=%s)", status, url, ws_connected)
            return True, status

        title = ""
        try:
            title = page.title()
        except Exception:  # noqa: BLE001
            pass
        logger.warning("앱 본체 확인 타임아웃 (%s, title=%r) — 연결은 시도됨", url, title)
        return False, "TIMEOUT"
    except Exception as exc:  # noqa: BLE001
        logger.error("접속 실패 (%s): %s", url, exc)
        return False, f"ERROR: {exc}"
    finally:
        context.close()


def main(argv: list[str] | None = None) -> int:
    urls = parse_urls(argv if argv is not None else sys.argv[1:])
    if not urls:
        logger.info(
            "설정된 Streamlit 앱 URL이 없어 Keep-Alive를 건너뜁니다. "
            "GitHub 저장소 Settings -> Secrets and variables -> Actions -> Variables 에 "
            "STREAMLIT_APP_URL (또는 여러 개인 경우 STREAMLIT_APP_URLS)을 등록해 주세요."
        )
        return 0

    from playwright.sync_api import sync_playwright

    ok_count = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for url in urls:
                ok, status = ping_url(browser, url)
                if ok:
                    ok_count += 1
                logger.info("결과: %s -> %s", url, status)
        finally:
            browser.close()

    logger.info("Keep-Alive 완료: %d / %d 성공", ok_count, len(urls))
    return 0 if ok_count > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
