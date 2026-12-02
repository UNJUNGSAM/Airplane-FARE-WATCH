"""SerpApi Google Flights 제공자.

공식 SerpApi REST 엔드포인트(`https://serpapi.com/search.json?engine=google_flights`)를
사용해 Google Flights의 실시간 항공편 가격을 조회한다.

- 클라우드 IP(Streamlit Cloud · GitHub Actions)에서도 봇 차단 없이 안정적으로 동작한다.
- 1시간 내 동일 조건 재조회는 SerpApi 캐시가 무료로 응답해 월간 호출 한도를 절약한다.
- 왕복 조건도 1회 호출로 왕복 총액을 받아오므로 무료 한도(월 250회) 소모를 최소화한다.
"""
from __future__ import annotations

import logging
import re
from typing import Any

import requests

from app.models import FlightOffer, WatchCondition
from app.providers.base import FlightProvider
from app.providers.google_flights import parse_price

logger = logging.getLogger(__name__)

_SEARCH_URL = "https://serpapi.com/search.json"
_ACCOUNT_URL = "https://serpapi.com/account.json"
_FLIGHT_CODE_RE = re.compile(r"^([A-Z0-9]{2})\b")


class SerpApiFlightsError(RuntimeError):
    """SerpApi Google Flights 조회 실패."""


def _extract_airline_code(flight_number: Any) -> str | None:
    """편명('TW 123', 'KE483' 등)에서 IATA 2글자 항공사 코드를 추출한다."""
    text = str(flight_number or "").strip().upper()
    if not text:
        return None
    m = _FLIGHT_CODE_RE.match(text)
    if m:
        return m.group(1)
    if len(text) >= 2 and text[:2].isalnum():
        return text[:2]
    return None


def _hour_range_param(hour_from: int | None, hour_to: int | None) -> str | None:
    """출발/귀국 시간대 필터를 SerpApi `outbound_times`/`return_times` 문자열로 변환."""
    if hour_from is None and hour_to is None:
        return None
    start = 0 if hour_from is None else max(0, min(23, int(hour_from)))
    end = 23 if hour_to is None else max(0, min(23, int(hour_to)))
    if end < start:
        start, end = end, start
    return f"{start},{end}"


def _stops_param(max_stops: int | None) -> str | None:
    """WatchCondition.max_stops(0=직항, 1=1회 이하, 2=2회 이하) -> SerpApi stops 코드."""
    if max_stops is None:
        return None
    mapping = {0: "1", 1: "2", 2: "3"}
    return mapping.get(int(max_stops))


class SerpApiFlightsProvider(FlightProvider):
    """SerpApi Google Flights API 기반 항공권 가격 제공자."""

    name = "serpapi-google-flights"

    def __init__(self, api_key: str, timeout: int = 30) -> None:
        self.api_key = (api_key or "").strip()
        self.timeout = timeout

    def _build_params(self, watch: WatchCondition) -> dict[str, Any]:
        is_round = watch.trip_type == "round"
        if is_round and not watch.return_date:
            raise ValueError("왕복 감시 조건에는 return_date가 필요합니다.")

        params: dict[str, Any] = {
            "engine": "google_flights",
            "api_key": self.api_key,
            "departure_id": watch.origin.upper(),
            "arrival_id": watch.destination.upper(),
            "outbound_date": watch.depart_date,
            "type": "1" if is_round else "2",
            "adults": max(1, int(watch.adults or 1)),
            "currency": (watch.currency or "KRW").upper(),
            "hl": "ko",
            "gl": "kr",
        }
        if is_round:
            params["return_date"] = watch.return_date

        stops = _stops_param(watch.max_stops)
        if stops:
            params["stops"] = stops

        out_times = _hour_range_param(watch.dep_hour_from, watch.dep_hour_to)
        if out_times:
            params["outbound_times"] = out_times

        if is_round:
            ret_times = _hour_range_param(watch.ret_hour_from, watch.ret_hour_to)
            if ret_times:
                params["return_times"] = ret_times

        return params

    def search(self, watch: WatchCondition) -> list[FlightOffer]:
        if not self.api_key:
            raise SerpApiFlightsError("SERPAPI_API_KEY가 설정되지 않았습니다.")

        params = self._build_params(watch)
        try:
            resp = requests.get(_SEARCH_URL, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            raise SerpApiFlightsError(f"SerpApi 네트워크 오류: {exc}") from exc

        if resp.status_code in (401, 403):
            raise SerpApiFlightsError(
                "SerpApi API 키가 올바르지 않습니다. SERPAPI_API_KEY를 다시 확인해 주세요."
            )
        if resp.status_code == 429:
            raise SerpApiFlightsError(
                "SerpApi 월간 호출 한도를 모두 사용했습니다. (무료 플랜 월 250회)"
            )

        try:
            payload = resp.json()
        except ValueError as exc:
            raise SerpApiFlightsError(
                f"SerpApi 응답 파싱 실패 (HTTP {resp.status_code})"
            ) from exc

        err = payload.get("error")
        if err:
            err_text = str(err)
            if "hasn't returned any results" in err_text.lower() or "no results" in err_text.lower():
                logger.info("[%s] SerpApi 조회 결과 없음: %s", watch.id, err_text)
                return []
            if "invalid api key" in err_text.lower():
                raise SerpApiFlightsError(
                    "SerpApi API 키가 유효하지 않습니다. Dashboard의 Private API Key를 확인해 주세요."
                )
            if "run out of searches" in err_text.lower():
                raise SerpApiFlightsError(
                    "SerpApi 이번 달 검색 한도를 모두 소진했습니다."
                )
            raise SerpApiFlightsError(f"SerpApi 오류: {err_text}")

        if resp.status_code >= 400:
            raise SerpApiFlightsError(f"SerpApi HTTP {resp.status_code} 오류")

        currency = (watch.currency or "KRW").upper()
        offers = self._parse_payload(payload, currency=currency)
        offers.sort(key=lambda o: o.price)
        return offers

    @staticmethod
    def _parse_payload(payload: dict[str, Any], currency: str) -> list[FlightOffer]:
        offers: list[FlightOffer] = []
        groups = (
            (payload.get("best_flights") or [], True),
            (payload.get("other_flights") or [], False),
        )
        for entries, is_best in groups:
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                price = parse_price(entry.get("price"))
                if price is None or price <= 0:
                    continue

                legs = entry.get("flights") or []
                if not isinstance(legs, list) or not legs:
                    continue

                airlines: list[str] = []
                codes: list[str] = []
                for leg in legs:
                    if not isinstance(leg, dict):
                        continue
                    al = str(leg.get("airline") or "").strip()
                    if al and al not in airlines:
                        airlines.append(al)
                    code = _extract_airline_code(leg.get("flight_number"))
                    if code and code not in codes:
                        codes.append(code)

                first_leg = legs[0] if isinstance(legs[0], dict) else {}
                last_leg = legs[-1] if isinstance(legs[-1], dict) else {}
                dep_info = first_leg.get("departure_airport") or {}
                arr_info = last_leg.get("arrival_airport") or {}
                departure = str(dep_info.get("time") or "").strip()
                arrival = str(arr_info.get("time") or "").strip()

                layover_ids: list[str] = []
                for lay in (entry.get("layovers") or []):
                    if isinstance(lay, dict):
                        lid = str(lay.get("id") or lay.get("name") or "").strip()
                        if lid and lid not in layover_ids:
                            layover_ids.append(lid)
                if not layover_ids and len(legs) > 1:
                    for leg in legs[:-1]:
                        if isinstance(leg, dict):
                            mid = str((leg.get("arrival_airport") or {}).get("id") or "").strip()
                            if mid and mid not in layover_ids:
                                layover_ids.append(mid)

                offers.append(
                    FlightOffer(
                        airline=", ".join(airlines),
                        airline_codes=codes,
                        price=float(price),
                        currency=currency,
                        departure=departure,
                        arrival=arrival,
                        stops=max(0, len(legs) - 1),
                        layovers=", ".join(layover_ids) or None,
                        is_best=is_best,
                    )
                )
        return offers


def check_serpapi_account(api_key: str, timeout: int = 12) -> tuple[bool, str]:
    """SerpApi 계정 상태와 잔여 무료 호출 횟수를 확인한다 (검색 크레딧 미차감)."""
    key = (api_key or "").strip()
    if not key:
        return False, "SERPAPI_API_KEY가 설정되지 않았습니다."
    try:
        resp = requests.get(_ACCOUNT_URL, params={"api_key": key}, timeout=timeout)
    except requests.RequestException as exc:
        return False, f"SerpApi 서버에 연결하지 못했습니다: {exc}"

    try:
        data = resp.json()
    except ValueError:
        return False, f"SerpApi 응답 오류 (HTTP {resp.status_code})"

    if resp.status_code >= 400 or data.get("error"):
        err = data.get("error") or f"HTTP {resp.status_code}"
        return False, f"SerpApi 키 확인 실패: {err}"

    plan = data.get("plan_name") or "Free Plan"
    left = data.get("total_searches_left")
    monthly = data.get("searches_per_month")
    if left is not None and monthly is not None:
        return True, f"SerpApi 연동 정상! ({plan} · 이번 달 잔여 {int(left):,} / {int(monthly):,}회)"
    return True, f"SerpApi 연동 정상! ({plan})"
