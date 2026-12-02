"""Gemini 서비스.

1. 자연어 감시 조건 파싱: "다낭, 나트랑, 푸꾸옥 티켓 중 가격이 다운되면 알려줘"
   → 구조화된 감시 조건 초안 **배열** (목적지·날짜·시간대 대안마다 객체 1개)
2. 핫딜 알림 시 가격 추세 분석 문장 생성
3. Gemini 일시 장애/할당량 초과 시에도 문장을 초안으로 변환하는 한국어 규칙 기반 폴백 파서

호출 안정성:
- API 키에서 실제로 사용 가능한 모델 목록을 캐시 조회해 404 낭비를 막는다.
- 단순 구조화 추출은 thinking(사고 토큰)을 최소화/비활성화해 1~3초 안에 응답받는다.
- 503(혼잡)·429(할당량) 같은 일시 오류는 백오프 재시도 + 대체 모델 폴백으로 처리한다.
"""
from __future__ import annotations

import calendar
import json
import logging
import re
import time
import urllib.request
from datetime import date, datetime, timedelta
from typing import Any, Optional

from app import config
from app.airports import _AIRPORTS, airport_info
from app.models import WatchCondition

logger = logging.getLogger(__name__)

# 설정 모델 실패 시 순차 시도할 대체 모델 (빠르고 안정적인 Flash 우선)
FALLBACK_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
]

# 무료 티어에서 504 DEADLINE_EXCEEDED가 잦은 느린 기본 모델
_SLOW_DEFAULT_MODELS = {"gemini-3.6-flash", "gemini-3.5-flash"}

_MAX_ATTEMPTS_PER_MODEL = 2
REQUEST_TIMEOUT_MS = 12_000
MAX_TOTAL_SECONDS = 32.0

_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
_MODEL_LIST_CACHE: dict[str, tuple[float, list[str]]] = {}

# 한글 별칭 → IATA 매핑 (airports._AIRPORTS 외 자주 쓰이는 줄임말/표기 보강)
_CITY_ALIASES: dict[str, str] = {
    "서울": "ICN", "인천": "ICN", "인천공항": "ICN", "김포": "GMP", "김포공항": "GMP",
    "부산": "PUS", "김해": "PUS", "김해공항": "PUS", "제주": "CJU", "제주도": "CJU",
    "대구": "TAE", "청주": "CJJ", "무안": "MWX",
    "도쿄": "NRT", "동경": "NRT", "나리타": "NRT", "하네다": "HND",
    "오사카": "KIX", "간사이": "KIX", "후쿠오카": "FUK", "삿포로": "CTS", "훗카이도": "CTS", "홋카이도": "CTS",
    "오키나와": "OKA", "나고야": "NGO", "센다이": "SDJ", "구마모토": "KMJ", "히로시마": "HIJ",
    "다낭": "DAD", "나트랑": "CXR", "냐짱": "CXR", "푸꾸옥": "PQC", "푸꿕": "PQC",
    "하노이": "HAN", "호치민": "SGN", "호찌민": "SGN", "달랏": "DLI", "하이퐁": "HPH",
    "방콕": "BKK", "수완나품": "BKK", "돈므앙": "DMK", "치앙마이": "CNX", "푸켓": "HKT", "푸껫": "HKT", "코사무이": "USM", "크라비": "KBV",
    "타이베이": "TPE", "타이페이": "TPE", "대만": "TPE", "가오슝": "KHH", "타이중": "RMQ",
    "홍콩": "HKG", "마카오": "MFM", "싱가포르": "SIN", "싱가폴": "SIN",
    "세부": "CEB", "보라카이": "KLO", "칼리보": "KLO", "마닐라": "MNL", "클라크": "CRK", "보홀": "TAG",
    "발리": "DPS", "덴파사르": "DPS", "자카르타": "CGK",
    "코타키나발루": "BKI", "쿠알라룸푸르": "KUL", "페낭": "PEN",
    "괌": "GUM", "사이판": "SPN",
    "베이징": "PEK", "북경": "PEK", "상하이": "PVG", "상해": "PVG", "칭다오": "TAO", "광저우": "CAN", "선전": "SZX",
    "파리": "CDG", "런던": "LHR", "로마": "FCO", "밀라노": "MXP", "베네치아": "VCE",
    "바르셀로나": "BCN", "마드리드": "MAD", "프랑크푸르트": "FRA", "뮌헨": "MUC",
    "프라하": "PRG", "빈": "VIE", "비엔나": "VIE", "취리히": "ZRH", "스위스": "ZRH",
    "암스테르담": "AMS", "이스탄불": "IST", "두바이": "DXB", "도하": "DOH", "리스본": "LIS",
    "뉴욕": "JFK", "로스앤젤레스": "LAX", "엘에이": "LAX", "샌프란시스코": "SFO",
    "시애틀": "SEA", "시카고": "ORD", "하와이": "HNL", "호놀룰루": "HNL",
    "밴쿠버": "YVR", "토론토": "YYZ",
    "시드니": "SYD", "멜버른": "MEL", "브리즈번": "BNE", "오클랜드": "AKL",
}


def _build_city_lookup() -> dict[str, str]:
    table = dict(_CITY_ALIASES)
    for code, (city, _country, _flag) in _AIRPORTS.items():
        base = city.split("(")[0].strip()
        if base and base not in table:
            table[base] = code
        if city and city not in table:
            table[city] = code
    return table


_CITY_LOOKUP = _build_city_lookup()
_WEEKDAY_KO = ("월", "화", "수", "목", "금", "토", "일")


def _is_retryable(exc: Exception) -> bool:
    """503 혼잡 / 429 할당량 등 짧은 백오프로 회복 가능한 오류만 동일 모델 재시도.

    504 DEADLINE_EXCEEDED · TIMEOUT 은 해당 모델이 이미 응답 지연 상태이므로
    같은 모델을 다시 기다리지 않고 즉시 다음 모델로 전환한다.
    """
    s = str(exc).upper()
    if any(k in s for k in ("504", "DEADLINE", "TIMEOUT", "TIMED OUT")):
        return False
    return any(k in s for k in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED",
                                "OVERLOADED", "HIGH DEMAND"))


def _is_auth_error(exc: Exception) -> bool:
    """API 키 오류 등 재시도해도 무의미한 오류 판별."""
    s = str(exc).upper()
    return any(k in s for k in ("401", "403", "API_KEY_INVALID", "API KEY NOT", "PERMISSION_DENIED"))


def summarize_gemini_error(exc: Exception) -> str:
    """사용자에게 보여 줄 간결한 Gemini 오류 요약."""
    s = str(exc)
    u = s.upper()
    if "504" in u or "DEADLINE" in u or "TIMEOUT" in u:
        return "Gemini 서버 응답 시간 초과(504)"
    if "429" in u or "RESOURCE_EXHAUSTED" in u:
        return "Gemini 무료 호출 한도 초과(429)"
    if "503" in u or "UNAVAILABLE" in u or "OVERLOADED" in u:
        return "Gemini 서버 일시 혼잡(503)"
    if _is_auth_error(exc):
        return "Gemini API 키 오류(401/403)"
    return s[:120]


def _discover_available_models(api_key: str) -> list[str]:
    """API 키로 실제 generateContent 가능한 모델 목록을 조회(1시간 캐시)."""
    hit = _MODEL_LIST_CACHE.get(api_key)
    if hit and time.monotonic() - hit[0] < 3600:
        return hit[1]
    try:
        req = urllib.request.Request(f"{_API_BASE}/models?pageSize=1000&key={api_key}")
        with urllib.request.urlopen(req, timeout=6) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        names = [
            m["name"].split("/", 1)[1]
            for m in payload.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
            and "/" in m.get("name", "")
        ]
        if names:
            _MODEL_LIST_CACHE[api_key] = (time.monotonic(), names)
            return names
    except Exception as exc:  # noqa: BLE001
        logger.debug("모델 목록 사전 조회 생략: %s", exc)
    return []


_PARSE_PROMPT_TEMPLATE = """오늘 날짜는 {today} ({weekday}요일)입니다.
아래 한국어 요청을 항공권 가격 감시 조건(JSON 배열)으로 변환하세요.

요청: "{text}"

변환 규칙:
- 출력은 반드시 JSON 배열([...])만 반환합니다. 객체로 감싸거나 설명·마크다운을 붙이지 마세요.
- 목적지가 여러 개 언급되면("다낭, 나트랑, 푸꾸옥" 등) 각 목적지마다 객체를 하나씩 만듭니다.
- 출발 날짜나 시간대 대안이 여러 개면("23일 저녁 또는 24일 오전" 등) 조합마다 객체를 따로 만듭니다. (최대 8개)
- 출발지 언급이 없으면 반드시 origin="ICN" (인천)으로 채웁니다.
- 도시명은 대표 공항 IATA 3자리 코드로 변환합니다.
  (예: 서울/인천→ICN, 김포→GMP, 부산→PUS, 제주→CJU, 도쿄→NRT, 하네다→HND, 오사카→KIX, 후쿠오카→FUK,
   삿포로→CTS, 오키나와→OKA, 방콕→BKK, 치앙마이→CNX, 푸켓→HKT, 타이베이→TPE, 홍콩→HKG, 싱가포르→SIN,
   다낭→DAD, 나트랑→CXR, 푸꾸옥→PQC, 하노이→HAN, 세부→CEB, 보라카이→KLO, 발리→DPS, 괌→GUM, 사이판→SPN,
   파리→CDG, 런던→LHR, 로마→FCO, 바르셀로나→BCN, 뉴욕→JFK, LA→LAX, 하와이→HNL, 시드니→SYD)
- 상대적 날짜("다음 달", "9월 말", "이번 주말", "크리스마스" 등)는 오늘({today}) 기준 YYYY-MM-DD로 계산합니다.
- 중요: 과거 날짜(오늘 {today} 이전)는 절대 출력하지 마세요! 언급된 월/일이 오늘보다 이전이면 내년({next_year}년)으로 계산하세요.
- 날짜 언급이 전혀 없으면 오늘로부터 30일 뒤({default_depart})를 depart_date로 사용합니다.
- 왕복 요청("귀국", "돌아오는", "왕복", "N박 M일" 등)이면 trip_type="round"이고 return_date를 반드시 채웁니다.
  ("3박 4일" → depart_date + 3일. 왕복인데 귀국일·박수 언급이 없으면 기본 3박 4일 = depart_date + 3일로 계산하세요.)
  편도 요청이 명확할 때만 trip_type="one-way"와 return_date=null로 합니다. (언급이 없으면 기본 "round" + 3일)
- 가는 날·오는 날 옵션이 여러 개면 순서대로 자연스럽게 페어링합니다.
- 가는 편 출발 시간대는 dep_hour_from(이후 포함) / dep_hour_to(까지 포함, 0~23 정수)에 넣습니다.
  (예: "밤비행기"/"저녁"→19~23, "오후 8시 이후"→20~23, "새벽"→0~6, "오전"→6~12, "오후"→12~18, 언급 없으면 null)
  주의: dep_hour_from <= dep_hour_to 를 반드시 지킵니다.
- 귀국편 출발 시간대는 ret_hour_from / ret_hour_to에 넣습니다. (언급 없으면 null)
- 경유 조건은 max_stops에 넣습니다. ("직항"/"직항만"→0, "1회 경유"→1, 언급 없으면 null)
- 금액 언급 시 currency(기본 KRW)와 숫자 target_price를 채웁니다. ("35만원"→350000, "40만 이하"→400000, "$300"→300 USD)
- 인원 언급이 없으면 adults=1입니다.
- label은 "[도시명] M/D ~ M/D" 또는 "[도시명] M/D" 형태의 짧은 한국어로 작성합니다. (시간대·직항 문구 제외)

출력 예시:
[
  {{"origin": "ICN", "destination": "DAD", "depart_date": "{next_year}-09-23", "return_date": "{next_year}-09-27",
    "trip_type": "round", "adults": 1, "target_price": 350000, "currency": "KRW",
    "dep_hour_from": 19, "dep_hour_to": 23, "ret_hour_from": null, "ret_hour_to": null,
    "max_stops": 0, "label": "다낭 9/23 ~ 9/27"}}
]"""

_ANALYZE_PROMPT_TEMPLATE = """당신은 항공권 가격 분석가입니다. 아래 데이터를 보고
현재 가격이 좋은 딜인지 한국어로 최대 2문장으로 평가하세요. 숫자 근거를 반드시 포함하세요.

노선: {origin} → {destination} ({depart_date}{return_part})
현재 최저가: {current:,.0f} {currency}
최근 30일 데이터: 관측 {count}회 / 최저 {min_price} / 평균 {avg_price} / 첫 관측가 {first_price}

평가 예시: "최근 30일 평균 512,000원보다 18% 낮고 첫 관측가와 비교해서도 하락 중이라 지금이 좋은 타이밍으로 보입니다."
"""


def _norm_iata(v: Any) -> Optional[str]:
    """IATA 코드 또는 한글 도시명/괄호 표기에서 3글자 IATA 코드를 추출."""
    if v in (None, "", "null"):
        return None
    raw = str(v).strip()
    upper = raw.upper()
    if re.fullmatch(r"[A-Z]{3}", upper):
        return upper
    # "다낭 (DAD)" 또는 "DAD · 다낭" 형태
    m = re.search(r"\b([A-Z]{3})\b", upper)
    if m and m.group(1) in _AIRPORTS:
        return m.group(1)
    # 한글 도시명 매핑
    clean_ko = re.sub(r"\s+", "", raw)
    if clean_ko in _CITY_LOOKUP:
        return _CITY_LOOKUP[clean_ko]
    for name, code in sorted(_CITY_LOOKUP.items(), key=lambda kv: -len(kv[0])):
        if name in clean_ko:
            return code
    if m:
        return m.group(1)
    raise ValueError(f"IATA 공항 코드 형식이 아닙니다: {v!r}")


def _norm_date(v: Any) -> Optional[str]:
    if v in (None, "", "null"):
        return None
    s = str(v).strip().replace(".", "-").replace("/", "-")[:10]
    datetime.strptime(s, "%Y-%m-%d")  # 유효성 검증
    return s


def _norm_hour(v: Any) -> Optional[int]:
    if v in (None, "", "null"):
        return None
    try:
        h = int(float(str(v).strip().replace("시", "")))
    except (TypeError, ValueError):
        return None
    if h == 24:
        return 23
    return h if 0 <= h <= 23 else None


def _norm_stops(v: Any) -> Optional[int]:
    if v in (None, "", "null"):
        return None
    s_raw = str(v).strip()
    if s_raw in ("직항", "직항만", "direct", "nonstop"):
        return 0
    try:
        s = int(float(s_raw))
    except (TypeError, ValueError):
        return None
    return s if 0 <= s <= 2 else None


def _norm_price(v: Any) -> Optional[float]:
    """숫자, '350,000', '35만원', '₩400,000' 등에서 양수 금액 추출."""
    if v in (None, "", "null"):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v > 0 else None
    s = str(v).strip().replace(",", "").replace(" ", "")
    m_man = re.search(r"(\d+(?:\.\d+)?)\s*만", s)
    if m_man:
        val = float(m_man.group(1)) * 10_000
        return val if val > 0 else None
    cleaned = re.sub(r"[^\d.]", "", s)
    if not cleaned:
        return None
    try:
        val = float(cleaned)
        return val if val > 0 else None
    except ValueError:
        return None


def _norm_hour_pair(hf: Optional[int], ht: Optional[int]) -> tuple[Optional[int], Optional[int]]:
    if hf is not None and ht is not None and hf > ht:
        # "밤 8시~새벽 2시"처럼 자정을 넘긴 경우 저녁 구간(hf~23)으로 보정
        if hf >= 18 and ht <= 5:
            return hf, 23
        return ht, hf
    return hf, ht


def _extract_json_items(raw: str) -> list[Any]:
    """Gemini 응답 문자열에서 JSON 배열 또는 래핑된 리스트를 안전하게 추출."""
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()

    def _loads(s: str) -> Any:
        try:
            return json.loads(s, strict=False)
        except json.JSONDecodeError:
            # 후행 쉼표 제거 후 재시도
            fixed = re.sub(r",\s*([}\]])", r"\1", s)
            return json.loads(fixed, strict=False)

    data: Any = None
    try:
        data = _loads(text)
    except json.JSONDecodeError:
        a, b = text.find("["), text.rfind("]")
        if a >= 0 and b > a:
            data = _loads(text[a:b + 1])
        else:
            a, b = text.find("{"), text.rfind("}")
            if a >= 0 and b > a:
                data = _loads(text[a:b + 1])
            else:
                raise

    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        # {"conditions": [...]} / {"watches": [...]} / {"items": [...]} 등 래핑 언래핑
        for key in ("conditions", "watches", "items", "results", "data", "drafts"):
            if isinstance(data.get(key), list):
                return data[key]
        for val in data.values():
            if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                return val
        return [data]
    raise ValueError("JSON 형식을 해석할 수 없습니다.")


def _roll_year_if_past(dep_str: str, ret_str: Optional[str], today: date) -> tuple[str, Optional[str]]:
    """출발일이 오늘 이전이면 내년으로 자동 보정 (왕복 기간 유지)."""
    dep = date.fromisoformat(dep_str)
    if dep >= today:
        return dep_str, ret_str

    duration = None
    if ret_str:
        try:
            r = date.fromisoformat(ret_str)
            if r > dep:
                duration = (r - dep).days
        except ValueError:
            pass

    target_year = today.year
    while True:
        last_day = calendar.monthrange(target_year, dep.month)[1]
        cand = date(target_year, dep.month, min(dep.day, last_day))
        if cand >= today:
            dep = cand
            break
        target_year += 1

    new_ret = (dep + timedelta(days=duration)).isoformat() if duration else None
    return dep.isoformat(), new_ret


def normalize_draft(
    item: Any,
    *,
    roll_past_dates: bool = False,
    today: Optional[date] = None,
) -> dict[str, Any]:
    """Gemini 응답 객체 1개를 검증·정규화하여 감시 조건 초안 dict로 만든다."""
    if not isinstance(item, dict):
        raise ValueError("조건 객체가 아닙니다")

    destination = _norm_iata(item.get("destination"))
    depart = _norm_date(item.get("depart_date"))
    origin_raw = item.get("origin")
    origin = _norm_iata(origin_raw) if origin_raw not in (None, "", "null") else None

    # 출발지가 비어 있더라도 도착지와 가는 날이 있으면 기본 출발지 ICN 사용
    if not origin and destination and depart:
        origin = "ICN"

    if not origin or not destination or not depart:
        missing = [n for n, v in
                   (("출발지", origin), ("도착지", destination), ("가는 날", depart)) if not v]
        raise ValueError(f"필수 정보 누락: {', '.join(missing)}")

    trip_raw = str(item.get("trip_type") or "").strip().lower().replace("_", "-")
    if trip_raw in ("round", "round-trip", "roundtrip", "왕복"):
        trip_type = "round"
    elif trip_raw in ("one-way", "oneway", "편도"):
        trip_type = "one-way"
    else:
        trip_type = "round" if item.get("return_date") else "one-way"

    ret = _norm_date(item.get("return_date"))

    if roll_past_dates:
        ref_today = today or date.today()
        depart, ret = _roll_year_if_past(depart, ret, ref_today)

    if trip_type == "round":
        dep_d = date.fromisoformat(depart)
        if not ret:
            if roll_past_dates:
                # 자연어에서 "왕복"이라 했는데 귀국일만 빠진 경우 기본 3박 4일 보정
                ret = (dep_d + timedelta(days=3)).isoformat()
            else:
                trip_type = "one-way"
        else:
            ret_d = date.fromisoformat(ret)
            if ret_d <= dep_d:
                ret = (dep_d + timedelta(days=3)).isoformat()
    else:
        ret = None

    try:
        adults = max(1, min(9, int(float(item.get("adults") or 1))))
    except (TypeError, ValueError):
        adults = 1

    target = _norm_price(item.get("target_price"))
    currency = str(item.get("currency") or config.DEFAULT_CURRENCY).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        currency = config.DEFAULT_CURRENCY or "KRW"

    dep_from, dep_to = _norm_hour_pair(
        _norm_hour(item.get("dep_hour_from")),
        _norm_hour(item.get("dep_hour_to")),
    )
    ret_from, ret_to = _norm_hour_pair(
        _norm_hour(item.get("ret_hour_from")),
        _norm_hour(item.get("ret_hour_to")),
    )
    if trip_type != "round":
        ret_from, ret_to = None, None

    label = str(item.get("label") or "").strip()
    if not label:
        city = (airport_info(destination).get("city") or destination).split("(")[0].strip()
        dep_short = f"{int(depart[5:7])}/{int(depart[8:10])}"
        if ret:
            ret_short = f"{int(ret[5:7])}/{int(ret[8:10])}"
            label = f"{city} {dep_short} ~ {ret_short}"
        else:
            label = f"{city} {dep_short}"

    return {
        "origin": origin,
        "destination": destination,
        "depart_date": depart,
        "return_date": ret,
        "trip_type": trip_type,
        "adults": adults,
        "target_price": target,
        "currency": currency,
        "dep_hour_from": dep_from,
        "dep_hour_to": dep_to,
        "ret_hour_from": ret_from,
        "ret_hour_to": ret_to,
        "max_stops": _norm_stops(item.get("max_stops")),
        "label": label,
    }


def parse_watch_query_fallback(text: str, today: Optional[date] = None) -> list[dict[str, Any]]:
    """Gemini 일시 오류 시 동작하는 한국어 규칙 기반 폴백 파서.

    도시명, 날짜(YYYY-MM-DD, M월 D일, M/D, 다음달), N박 M일, 왕복/편도, 직항,
    목표가(35만원, 400,000원), 출발 시간대(밤비행기/오전/오후/N시 이후)를 추출한다.
    """
    ref_today = today or date.today()
    s = (text or "").strip()
    if not s:
        raise ValueError("분석할 문장이 비어 있습니다.")

    # 1) 출발지 / 도착지 추출
    origin = "ICN"
    origin_patterns = [
        r"(인천|김포|부산|김해|대구|제주|청주|무안|서울)(?:공항)?\s*(?:출발|에서)",
        r"\b(ICN|GMP|PUS|CJU|TAE)\b\s*(?:출발|에서)",
    ]
    origin_matched_span: tuple[int, int] | None = None
    for pat in origin_patterns:
        m = re.search(pat, s, re.IGNORECASE)
        if m:
            try:
                origin = _norm_iata(m.group(1)) or "ICN"
                origin_matched_span = m.span()
                break
            except ValueError:
                pass

    # 텍스트에서 언급된 도시 / 공항 코드 찾기 (등장 순서 유지)
    found_codes: list[tuple[int, str]] = []
    search_s = s
    if origin_matched_span:
        a, b = origin_matched_span
        search_s = s[:a] + (" " * (b - a)) + s[b:]

    # IATA 3글자 명시
    for m in re.finditer(r"\b([A-Z]{3})\b", search_s):
        code = m.group(1)
        if code in _AIRPORTS and code != origin:
            found_codes.append((m.start(), code))

    # 한국어 도시명 매칭 (긴 이름 우선, 겹침 방지)
    used_spans: list[tuple[int, int]] = []
    for name, code in sorted(_CITY_LOOKUP.items(), key=lambda kv: -len(kv[0])):
        if code == origin:
            continue
        for m in re.finditer(re.escape(name), search_s):
            sp = m.span()
            if any(not (sp[1] <= u[0] or sp[0] >= u[1]) for u in used_spans):
                continue
            used_spans.append(sp)
            found_codes.append((sp[0], code))

    found_codes.sort(key=lambda x: x[0])
    destinations: list[str] = []
    for _, code in found_codes:
        if code not in destinations:
            destinations.append(code)

    if not destinations:
        raise ValueError("문장에서 도착 도시(예: 다낭, 도쿄, 방콕, 오사카 등)를 찾지 못했습니다.")

    # 2) 날짜 추출
    dates_found: list[date] = []
    # YYYY-MM-DD
    for m in re.finditer(r"(\d{4})[.-/](\d{1,2})[.-/](\d{1,2})", s):
        try:
            dates_found.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            pass
    # M월 D일 또는 M/D
    if not dates_found:
        for m in re.finditer(r"(?<!\d)(\d{1,2})\s*(?:월\s*|/)(\d{1,2})\s*일?", s):
            mo, dy = int(m.group(1)), int(m.group(2))
            if 1 <= mo <= 12 and 1 <= dy <= 31:
                yr = ref_today.year
                try:
                    cand = date(yr, mo, dy)
                except ValueError:
                    continue
                if cand < ref_today:
                    try:
                        cand = date(yr + 1, mo, dy)
                    except ValueError:
                        continue
                if cand not in dates_found:
                    dates_found.append(cand)
    # "M월 말" / "M월 초" / "M월 중순"
    if not dates_found:
        m = re.search(r"(\d{1,2})\s*월\s*(초|중순|말)?", s)
        if m:
            mo = int(m.group(1))
            part = m.group(2) or "중순"
            if 1 <= mo <= 12:
                yr = ref_today.year
                last_d = calendar.monthrange(yr, mo)[1]
                dy = 5 if part == "초" else (15 if part == "중순" else max(1, last_d - 5))
                cand = date(yr, mo, min(dy, last_d))
                if cand < ref_today:
                    yr += 1
                    last_d = calendar.monthrange(yr, mo)[1]
                    cand = date(yr, mo, min(dy, last_d))
                dates_found.append(cand)
    # "다음 달" / "이번 주말"
    if not dates_found:
        if "다음달" in s.replace(" ", ""):
            ny = ref_today.year + (1 if ref_today.month == 12 else 0)
            nm = 1 if ref_today.month == 12 else ref_today.month + 1
            dy = 25 if "말" in s else (5 if "초" in s else 15)
            dates_found.append(date(ny, nm, min(dy, calendar.monthrange(ny, nm)[1])))
        elif "주말" in s:
            days_until_sat = (5 - ref_today.weekday()) % 7 or 7
            dates_found.append(ref_today + timedelta(days=days_until_sat))
        else:
            dates_found.append(ref_today + timedelta(days=30))

    depart_d = dates_found[0]

    # 3) 편도 / 왕복 & 귀국일
    is_oneway = "편도" in s and "왕복" not in s and "귀국" not in s
    trip_type = "one-way" if is_oneway else "round"
    return_d: Optional[date] = None
    if trip_type == "round":
        if len(dates_found) >= 2 and dates_found[1] > depart_d:
            return_d = dates_found[1]
        else:
            m_nights = re.search(r"(\d+)\s*박", s)
            if m_nights:
                return_d = depart_d + timedelta(days=max(1, int(m_nights.group(1))))
            elif "일주일" in s or "1주일" in s:
                return_d = depart_d + timedelta(days=7)
            else:
                return_d = depart_d + timedelta(days=3)

    # 4) 목표가 & 통화
    target_price: Optional[float] = None
    currency = "KRW"
    m_man = re.search(r"(\d+(?:\.\d+)?)\s*만\s*원?", s)
    if m_man:
        target_price = float(m_man.group(1)) * 10_000
    else:
        m_won = re.search(r"(\d{2,3}(?:,\d{3})+|\d{5,7})\s*원", s)
        if m_won:
            target_price = float(m_won.group(1).replace(",", ""))
        else:
            m_usd = re.search(r"(?:\$|USD\s*)(\d+(?:,\d{3})*)|(\d+(?:,\d{3})*)\s*(?:달러|불)", s, re.I)
            if m_usd:
                num_s = (m_usd.group(1) or m_usd.group(2)).replace(",", "")
                target_price = float(num_s)
                currency = "USD"

    # 5) 경유
    max_stops: Optional[int] = None
    if "직항" in s:
        max_stops = 0
    elif re.search(r"1회\s*경유|경유\s*1회", s):
        max_stops = 1

    # 6) 출발 시간대
    dep_from: Optional[int] = None
    dep_to: Optional[int] = None
    m_after = re.search(r"(오전|오후|저녁|밤|새벽)?\s*(\d{1,2})\s*시\s*이후", s)
    m_before = re.search(r"(오전|오후|저녁|밤|새벽)?\s*(\d{1,2})\s*시\s*(?:이전|전|까지)", s)
    if m_after:
        h = int(m_after.group(2))
        if m_after.group(1) in ("오후", "저녁", "밤") and h < 12:
            h += 12
        dep_from, dep_to = min(23, h), 23
    elif m_before:
        h = int(m_before.group(2))
        if m_before.group(1) in ("오후", "저녁", "밤") and h < 12:
            h += 12
        dep_from, dep_to = 0, min(23, h)
    elif any(k in s for k in ("밤비행기", "밤 비행기", "야간", "퇴근", "저녁")):
        dep_from, dep_to = 19, 23
    elif "새벽" in s:
        dep_from, dep_to = 0, 6
    elif "오전" in s:
        dep_from, dep_to = 6, 12
    elif "오후" in s:
        dep_from, dep_to = 12, 18

    # 7) 성인 인원
    adults = 1
    m_adults = re.search(r"(?:성인\s*)?(\d)\s*명", s)
    if m_adults:
        adults = max(1, min(9, int(m_adults.group(1))))

    drafts: list[dict[str, Any]] = []
    for dest in destinations[:8]:
        drafts.append(
            normalize_draft(
                {
                    "origin": origin,
                    "destination": dest,
                    "depart_date": depart_d.isoformat(),
                    "return_date": return_d.isoformat() if return_d else None,
                    "trip_type": trip_type,
                    "adults": adults,
                    "target_price": target_price,
                    "currency": currency,
                    "dep_hour_from": dep_from,
                    "dep_hour_to": dep_to,
                    "ret_hour_from": None,
                    "ret_hour_to": None,
                    "max_stops": max_stops,
                    "label": "",
                },
                roll_past_dates=True,
                today=ref_today,
            )
        )
    return drafts


class GeminiService:
    """google-genai SDK 래퍼. 키가 없으면 기능이 비활성화된다."""

    def __init__(self) -> None:
        self._client = None
        self._client_key: str | None = None

    @property
    def available(self) -> bool:
        return config.gemini_ready()

    @property
    def client(self):
        key = config.GEMINI_API_KEY
        if not key:
            raise RuntimeError("GEMINI_API_KEY가 설정되지 않았습니다.")
        if self._client is None or self._client_key != key:
            from google import genai

            try:
                self._client = genai.Client(
                    api_key=key,
                    http_options={"timeout": REQUEST_TIMEOUT_MS},
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("http_options 미지원 SDK로 판단해 기본 설정으로 생성합니다: %s", exc)
                self._client = genai.Client(api_key=key)
            self._client_key = key
        return self._client

    def _candidate_models(self, prefer_fast: bool = False) -> list[str]:
        """설정 모델 + 폴백 모델을 실제 사용 가능 모델 목록과 교차해 최적 순서 반환."""
        configured = config.GEMINI_MODEL
        if prefer_fast and configured in _SLOW_DEFAULT_MODELS:
            # 대화형 문장 파싱에서는 504가 잦은 느린 기본 모델보다 빠른 Flash 모델을 우선 시도
            ordered = list(FALLBACK_MODELS)
            if configured not in ordered:
                ordered.append(configured)
        else:
            ordered = [configured] + [m for m in FALLBACK_MODELS if m != configured]
        key = config.GEMINI_API_KEY
        if not key:
            return ordered
        avail = _discover_available_models(key)
        if not avail:
            return ordered
        avail_set = set(avail)
        verified = [m for m in ordered if m in avail_set]
        for m in avail:
            if "flash" in m and "tts" not in m and "image" not in m and "audio" not in m and m not in verified:
                if re.fullmatch(r"gemini-\d+(?:\.\d+)?-flash(?:-lite|-preview)?", m):
                    verified.append(m)
        return verified or ordered

    @staticmethod
    def _build_gen_config(model: str, json_mode: bool, disable_thinking: bool = True) -> dict[str, Any]:
        cfg: dict[str, Any] = {"temperature": 0.1 if json_mode else 0.4}
        if json_mode:
            cfg["response_mime_type"] = "application/json"
        if disable_thinking:
            # 사고 모델(2.5 / 3.x)이 단순 JSON 파싱에서 30초 이상 생각하는 문제를 차단한다.
            if re.match(r"gemini-([3-9]|\d\d)", model):
                cfg["thinking_config"] = {"thinking_level": "minimal"}
            elif "2.5" in model:
                cfg["thinking_config"] = {"thinking_budget": 0}
        return cfg

    # ------------------------------------------------------------------
    def _generate(self, prompt: str, json_mode: bool = False, prefer_fast: bool = False) -> str:
        """재시도 + 대체 모델 폴백이 적용된 generate_content 래퍼."""
        models = self._candidate_models(prefer_fast=prefer_fast)
        last_exc: Exception | None = None
        started = time.monotonic()

        def _budget_left() -> float:
            return MAX_TOTAL_SECONDS - (time.monotonic() - started)

        for model in models:
            if _budget_left() <= 0:
                logger.warning("Gemini 재시도 예산(%.0f초) 소진 - 남은 모델 시도를 중단합니다",
                               MAX_TOTAL_SECONDS)
                break
            use_thinking_cfg = True
            for attempt in range(1, _MAX_ATTEMPTS_PER_MODEL + 1):
                try:
                    gen_cfg = self._build_gen_config(
                        model, json_mode=json_mode, disable_thinking=use_thinking_cfg
                    )
                    resp = self.client.models.generate_content(
                        model=model, contents=prompt, config=gen_cfg
                    )
                    text = (resp.text or "").strip()
                    if text:
                        if model != config.GEMINI_MODEL:
                            logger.info("대체 모델 %s 로 호출 성공", model)
                        return text
                    last_exc = ValueError("Gemini 응답이 비어 있습니다.")
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    if _is_auth_error(exc):
                        raise RuntimeError(f"Gemini API 키 오류: {exc}") from exc
                    err_s = str(exc).lower()
                    if use_thinking_cfg and ("thinking" in err_s or "unknown field" in err_s or "invalid argument" in err_s):
                        use_thinking_cfg = False
                        continue
                    if (_is_retryable(exc) and attempt < _MAX_ATTEMPTS_PER_MODEL
                            and _budget_left() > 4):
                        wait = 1.5
                        logger.warning("Gemini %s 일시 오류(시도 %d/%d, %.1fs 후 재시도): %s",
                                       model, attempt, _MAX_ATTEMPTS_PER_MODEL, wait, exc)
                        time.sleep(wait)
                        continue
                    logger.warning("Gemini %s 호출 실패, 다음 모델로 즉시 전환: %s", model, exc)
                    break

        raise last_exc or RuntimeError("Gemini 호출에 실패했습니다.")

    # ------------------------------------------------------------------
    def parse_watch_query(self, text: str) -> list[dict[str, Any]]:
        """자연어 → 감시 조건 초안 배열 (목적지/날짜/시간대 대안별 1개씩)."""
        today = date.today()
        prompt = _PARSE_PROMPT_TEMPLATE.format(
            today=today.isoformat(),
            weekday=_WEEKDAY_KO[today.weekday()],
            next_year=today.year + 1,
            default_depart=(today + timedelta(days=30)).isoformat(),
            text=text.strip(),
        )
        raw = self._generate(prompt, json_mode=True, prefer_fast=True)
        items = _extract_json_items(raw)

        drafts: list[dict[str, Any]] = []
        errors: list[str] = []
        for item in items:
            try:
                drafts.append(normalize_draft(item, roll_past_dates=True, today=today))
            except ValueError as exc:
                errors.append(str(exc))

        if not drafts:
            raise ValueError("; ".join(errors) or "감시 조건을 파싱하지 못했습니다.")
        return drafts[:8]

    # ------------------------------------------------------------------
    def analyze_deal(
        self, watch: WatchCondition, current_price: float, stats: dict[str, Any]
    ) -> str:
        """가격 이력 요약 기반 딜 품질 평가 문장. 실패 시 빈 문자열."""
        if not self.available or stats.get("count", 0) < 2:
            return ""
        try:
            fmt = lambda v: f"{v:,.0f}" if v is not None else "-"  # noqa: E731
            prompt = _ANALYZE_PROMPT_TEMPLATE.format(
                origin=watch.origin,
                destination=watch.destination,
                depart_date=watch.depart_date,
                return_part=f" ~ {watch.return_date}" if watch.return_date else "",
                current=current_price,
                currency=watch.currency,
                count=stats["count"],
                min_price=fmt(stats.get("min")),
                avg_price=fmt(stats.get("avg")),
                first_price=fmt(stats.get("first")),
            )
            return self._generate(prompt, json_mode=False)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gemini 딜 분석 실패: %s", exc)
            return ""
