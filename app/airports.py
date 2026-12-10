"""공항 메타데이터 - IATA 코드별 도시/국가/국기 정보.

대시보드에서 감시 조건을 국가별·여행지별로 그룹핑할 때 사용한다.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

# code: (도시, 국가, 국기)
_AIRPORTS: dict[str, tuple[str, str, str]] = {
    # ── 대한민국 ──
    "ICN": ("인천", "대한민국", "🇰🇷"), "GMP": ("김포", "대한민국", "🇰🇷"),
    "PUS": ("부산", "대한민국", "🇰🇷"), "CJU": ("제주", "대한민국", "🇰🇷"),
    "TAE": ("대구", "대한민국", "🇰🇷"), "MWX": ("무안", "대한민국", "🇰🇷"),
    "RSU": ("여수", "대한민국", "🇰🇷"), "USN": ("울산", "대한민국", "🇰🇷"),
    # ── 일본 ──
    "NRT": ("도쿄(나리타)", "일본", "🇯🇵"), "HND": ("도쿄(하네다)", "일본", "🇯🇵"),
    "KIX": ("오사카(간사이)", "일본", "🇯🇵"), "ITM": ("오사카(이타미)", "일본", "🇯🇵"),
    "FUK": ("후쿠오카", "일본", "🇯🇵"), "CTS": ("삿포로(치토세)", "일본", "🇯🇵"),
    "OKA": ("오키나와", "일본", "🇯🇵"), "SDJ": ("센다이", "일본", "🇯🇵"),
    "HIJ": ("히로시마", "일본", "🇯🇵"), "KMJ": ("구마모토", "일본", "🇯🇵"),
    "NGO": ("나고야", "일본", "🇯🇵"),
    # ── 중국 ──
    "PEK": ("베이징", "중국", "🇨🇳"), "PKX": ("베이징(다싱)", "중국", "🇨🇳"),
    "PVG": ("상하이(푸동)", "중국", "🇨🇳"), "SHA": ("상하이(홍차오)", "중국", "🇨🇳"),
    "CAN": ("광저우", "중국", "🇨🇳"), "SZX": ("선전", "중국", "🇨🇳"),
    "TAO": ("칭다오", "중국", "🇨🇳"), "SHE": ("선양", "중국", "🇨🇳"),
    "DLC": ("다롄", "중국", "🇨🇳"), "YNT": ("옌타이", "중국", "🇨🇳"),
    "WEH": ("웨이하이", "중국", "🇨🇳"), "HGH": ("항저우", "중국", "🇨🇳"),
    "NKG": ("난징", "중국", "🇨🇳"), "XMN": ("샤먼", "중국", "🇨🇳"),
    "KWL": ("구이린", "중국", "🇨🇳"), "CTU": ("청두", "중국", "🇨🇳"),
    "XIY": ("시안", "중국", "🇨🇳"), "HAK": ("하이커우", "중국", "🇨🇳"),
    # ── 대만 · 홍콩 · 마카오 ──
    "TPE": ("타이베이", "대만", "🇹🇼"), "KHH": ("가오슝", "대만", "🇹🇼"),
    "RMQ": ("타이중", "대만", "🇹🇼"), "HKG": ("홍콩", "홍콩", "🇭🇰"),
    "MFM": ("마카오", "마카오", "🇲🇴"),
    # ── 베트남 ──
    "SGN": ("호치민", "베트남", "🇻🇳"), "HAN": ("하노이", "베트남", "🇻🇳"),
    "DAD": ("다낭", "베트남", "🇻🇳"), "CXR": ("나트랑", "베트남", "🇻🇳"),
    "PQC": ("푸꾸옥", "베트남", "🇻🇳"), "HPH": ("하이퐁", "베트남", "🇻🇳"),
    "UIH": ("퀴논", "베트남", "🇻🇳"), "VCA": ("껀터", "베트남", "🇻🇳"),
    "HUI": ("후에", "베트남", "🇻🇳"), "VII": ("빈", "베트남", "🇻🇳"),
    # ── 태국 ──
    "BKK": ("방콕(수완나품)", "태국", "🇹🇭"), "DMK": ("방콕(돈므앙)", "태국", "🇹🇭"),
    "HKT": ("푸켓", "태국", "🇹🇭"), "CNX": ("치앙마이", "태국", "🇹🇭"),
    "USM": ("코사무이", "태국", "🇹🇭"), "KBV": ("크라비", "태국", "🇹🇭"),
    # ── 필리핀 ──
    "MNL": ("마닐라", "필리핀", "🇵🇭"), "CEB": ("세부", "필리핀", "🇵🇭"),
    "CRK": ("클라크", "필리핀", "🇵🇭"), "KLO": ("칼리보(보라카이)", "필리핀", "🇵🇭"),
    "PPS": ("푸에르토프린세사", "필리핀", "🇵🇭"), "DVO": ("다바오", "필리핀", "🇵🇭"),
    # ── 동남아 기타 ──
    "SIN": ("싱가포르", "싱가포르", "🇸🇬"), "KUL": ("쿠알라룸푸르", "말레이시아", "🇲🇾"),
    "BKI": ("코타키나발루", "말레이시아", "🇲🇾"), "PEN": ("페낭", "말레이시아", "🇲🇾"),
    "DPS": ("발리(덴파사르)", "인도네시아", "🇮🇩"), "CGK": ("자카르타", "인도네시아", "🇮🇩"),
    "SUB": ("수라바야", "인도네시아", "🇮🇩"), "PNH": ("프놈펜", "캄보디아", "🇰🇭"),
    "REP": ("시엠립", "캄보디아", "🇰🇭"), "VTE": ("비엔티안", "라오스", "🇱🇦"),
    "RGN": ("양곤", "미얀마", "🇲🇲"), "BWN": ("반다르스리브가완", "브루나이", "🇧🇳"),
    # ── 괌 · 사이판 ──
    "GUM": ("괌", "괌", "🇬🇺"), "SPN": ("사이판", "북마리아나", "🇲🇵"),
    # ── 남아시아 · 중앙아시아 ──
    "DEL": ("델리", "인도", "🇮🇳"), "BOM": ("뭄바이", "인도", "🇮🇳"),
    "MAA": ("첸나이", "인도", "🇮🇳"), "KTM": ("카트만두", "네팔", "🇳🇵"),
    "CMB": ("콜롬보", "스리랑카", "🇱🇰"), "DAC": ("다카", "방글라데시", "🇧🇩"),
    "TAS": ("타슈켄트", "우즈베키스탄", "🇺🇿"), "ALA": ("알마티", "카자흐스탄", "🇰🇿"),
    "FRU": ("비슈케크", "키르기스스탄", "🇰🇬"),
    # ── 중동 ──
    "DXB": ("두바이", "UAE", "🇦🇪"), "AUH": ("아부다비", "UAE", "🇦🇪"),
    "DOH": ("도하", "카타르", "🇶🇦"), "IST": ("이스탄불", "튀르키예", "🇹🇷"),
    "SAW": ("이스탄불(사비하)", "튀르키예", "🇹🇷"), "TLV": ("텔아비브", "이스라엘", "🇮🇱"),
    # ── 유럽 ──
    "CDG": ("파리", "프랑스", "🇫🇷"), "ORY": ("파리(오를리)", "프랑스", "🇫🇷"),
    "LHR": ("런던(히스로)", "영국", "🇬🇧"), "LGW": ("런던(개트윅)", "영국", "🇬🇧"),
    "FCO": ("로마", "이탈리아", "🇮🇹"), "MXP": ("밀라노", "이탈리아", "🇮🇹"),
    "VCE": ("베네치아", "이탈리아", "🇮🇹"), "FRA": ("프랑크푸르트", "독일", "🇩🇪"),
    "MUC": ("뮌헨", "독일", "🇩🇪"), "BER": ("베를린", "독일", "🇩🇪"),
    "AMS": ("암스테르담", "네덜란드", "🇳🇱"), "BRU": ("브뤼셀", "벨기에", "🇧🇪"), "MAD": ("마드리드", "스페인", "🇪🇸"),
    "BCN": ("바르셀로나", "스페인", "🇪🇸"), "LIS": ("리스본", "포르투갈", "🇵🇹"),
    "PRG": ("프라하", "체코", "🇨🇿"), "VIE": ("빈", "오스트리아", "🇦🇹"),
    "ZRH": ("취리히", "스위스", "🇨🇭"), "ATH": ("아테네", "그리스", "🇬🇷"),
    "CPH": ("코펜하겐", "덴마크", "🇩🇰"), "OSL": ("오슬로", "노르웨이", "🇳🇴"),
    "ARN": ("스톡홀름", "스웨덴", "🇸🇪"), "HEL": ("헬싱키", "핀란드", "🇫🇮"),
    "KEF": ("레이캬비크", "아이슬란드", "🇮🇸"), "DUB": ("더블린", "아일랜드", "🇮🇪"),
    "WAW": ("바르샤바", "폴란드", "🇵🇱"), "BUD": ("부다페스트", "헝가리", "🇭🇺"),
    "SPU": ("스플리트", "크로아티아", "🇭🇷"), "DBV": ("두브로브니크", "크로아티아", "🇭🇷"),
    # ── 러시아 ──
    "SVO": ("모스크바", "러시아", "🇷🇺"), "VVO": ("블라디보스토크", "러시아", "🇷🇺"),
    "KJA": ("크라스노야르스크", "러시아", "🇷🇺"),
    # ── 아메리카 ──
    "JFK": ("뉴욕", "미국", "🇺🇸"), "EWR": ("뉴어크", "미국", "🇺🇸"),
    "LAX": ("로스앤젤레스", "미국", "🇺🇸"), "SFO": ("샌프란시스코", "미국", "🇺🇸"),
    "SEA": ("시애틀", "미국", "🇺🇸"), "ORD": ("시카고", "미국", "🇺🇸"),
    "IAD": ("워싱턴", "미국", "🇺🇸"), "BOS": ("보스턴", "미국", "🇺🇸"),
    "MIA": ("마이애미", "미국", "🇺🇸"), "ATL": ("애틀랜타", "미국", "🇺🇸"),
    "DFW": ("댈러스", "미국", "🇺🇸"), "HNL": ("호놀룰루", "미국", "🇺🇸"),
    "YVR": ("밴쿠버", "캐나다", "🇨🇦"), "YYZ": ("토론토", "캐나다", "🇨🇦"),
    "MEX": ("멕시코시티", "멕시코", "🇲🇽"), "GRU": ("상파울루", "브라질", "🇧🇷"),
    "EZE": ("부에노스아이레스", "아르헨티나", "🇦🇷"), "LIM": ("리마", "페루", "🇵🇪"),
    # ── 오세아니아 ──
    "SYD": ("시드니", "호주", "🇦🇺"), "MEL": ("멜버른", "호주", "🇦🇺"),
    "BNE": ("브리즈번", "호주", "🇦🇺"), "CNS": ("케언스", "호주", "🇦🇺"),
    "PER": ("퍼스", "호주", "🇦🇺"), "AKL": ("오클랜드", "뉴질랜드", "🇳🇿"),
    "NAN": ("나디(피지)", "피지", "🇫🇯"),
    # ── 아프리카 ──
    "JNB": ("요하네스버그", "남아공", "🇿🇦"), "CAI": ("카이로", "이집트", "🇪🇬"),
    "CMN": ("카사블랑카", "모로코", "🇲🇦"), "NBO": ("나이로비", "케냐", "🇰🇪"),
}

_DEFAULT = {"city": None, "country": "기타", "flag": "🌍"}


def airport_info(code: str) -> dict[str, Any]:
    """IATA 코드의 도시/국가/국기 정보. 미등록 코드는 코드명 그대로 반환."""
    info = _AIRPORTS.get((code or "").upper())
    if info is None:
        return {"city": (code or "?").upper(), "country": "기타", "flag": "🌍"}
    return {"city": info[0], "country": info[1], "flag": info[2]}


def destination_label(code: str) -> str:
    """표시용 라벨: '다낭(DAD)' 형태."""
    info = airport_info(code)
    city = info["city"] or code.upper()
    return f"{city} ({code.upper()})"


# 공항이 여러 개인 도시 → '모든 공항'을 고르면 공항별로 조건을 나눠 등록한다.
# 도시명: 공항 코드 (앞쪽이 대표 공항)
CITY_GROUPS: dict[str, tuple[str, ...]] = {
    "서울": ("ICN", "GMP"),
    "도쿄": ("NRT", "HND"),
    "오사카": ("KIX", "ITM"),
    "베이징": ("PEK", "PKX"),
    "상하이": ("PVG", "SHA"),
    "방콕": ("BKK", "DMK"),
    "이스탄불": ("IST", "SAW"),
    "파리": ("CDG", "ORY"),
    "런던": ("LHR", "LGW"),
}
_GROUP_MARK = " · 모든 공항 ("


def group_choice(city: str) -> str:
    """'모든 공항' 선택 항목 표시 문자열. 예) 상하이 · 모든 공항 (PVG·SHA) 🇨🇳"""
    codes = CITY_GROUPS[city]
    flag = _AIRPORTS[codes[0]][2]
    return f"{city}{_GROUP_MARK}{'·'.join(codes)}) {flag}"


def is_group_choice(choice: str | None) -> bool:
    return bool(choice) and _GROUP_MARK in str(choice)


def codes_from_choice(choice: str) -> list[str]:
    """선택 항목 → 공항 코드 목록. '모든 공항' 항목이면 소속 공항 전부."""
    if is_group_choice(choice):
        city = choice.split(_GROUP_MARK, 1)[0].strip()
        return list(CITY_GROUPS.get(city, ()))
    code = code_from_choice(choice)
    return [code] if code else []


@lru_cache(maxsize=2)
def get_airport_choices(with_groups: bool = False) -> list[str]:
    """검색 및 선택용 공항 목록 (한국 공항 상단, 그 외 국가/도시 순).

    with_groups=True면 '○○ · 모든 공항' 항목을 그 도시 첫 공항 바로 앞에 넣는다.
    (조건 1건만 다루는 수정·AI 초안 화면은 기본값 False를 그대로 쓴다)
    """
    korea = []
    others = []
    for code, (city, country, flag) in _AIRPORTS.items():
        entry = f"{code} · {city} ({country}) {flag}"
        if country == "대한민국":
            korea.append((code, entry))
        else:
            others.append((country, city, entry))

    # 대한민국 공항 정렬 (인천, 김포 우선)
    priority = {"ICN": 0, "GMP": 1, "PUS": 2, "CJU": 3}
    korea.sort(key=lambda x: priority.get(x[0], 99))
    others.sort(key=lambda x: (x[0], x[1]))

    out = [x[1] for x in korea] + [x[2] for x in others]
    if with_groups:
        insert_at: dict[int, str] = {}
        for city, codes in CITY_GROUPS.items():
            idx = [i for i, e in enumerate(out) if e.split(" · ", 1)[0] in codes]
            if len(idx) == len(codes):  # 소속 공항이 모두 목록에 있을 때만
                insert_at[min(idx)] = group_choice(city)
        grouped: list[str] = []
        for i, e in enumerate(out):
            if i in insert_at:
                grouped.append(insert_at[i])
            grouped.append(e)
        out = grouped
    return out + ["DIRECT · 직접 입력"]


def choice_from_code(code: str | None) -> str:
    """IATA 코드 → selectbox 표시 문자열 매핑."""
    if not code:
        return "ICN · 인천 (대한민국) 🇰🇷"
    code = code.upper().strip()
    if code in _AIRPORTS:
        city, country, flag = _AIRPORTS[code]
        return f"{code} · {city} ({country}) {flag}"
    return "DIRECT · 직접 입력"


def code_from_choice(choice: str) -> str:
    """selectbox 선택 항목 → IATA 코드 추출."""
    if not choice or choice.startswith("DIRECT"):
        return ""
    return choice.split(" · ", 1)[0].strip().upper()


@lru_cache(maxsize=1)
def get_country_list(exclude_korea: bool = True) -> list[str]:
    """공항이 등록된 국가 목록 (대한민국 제외 가능). 인기 여행 국가 우선 정렬."""
    all_countries = list(dict.fromkeys(country for _, country, _ in _AIRPORTS.values()))
    if exclude_korea and "대한민국" in all_countries:
        all_countries.remove("대한민국")

    priority = {
        "일본": 1, "베트남": 2, "태국": 3, "대만": 4, "필리핀": 5,
        "괌": 6, "북마리아나": 7, "홍콩": 8, "싱가포르": 9, "말레이시아": 10,
        "인도네시아": 11, "미국": 12, "프랑스": 13, "이탈리아": 14, "영국": 15,
    }
    all_countries.sort(key=lambda c: (priority.get(c, 99), c))
    return all_countries


@lru_cache(maxsize=1)
def get_airports_by_country() -> dict[str, list[dict[str, str]]]:
    """국가별 공항 정보 목록 매핑."""
    grouped: dict[str, list[dict[str, str]]] = {}
    for code, (city, country, flag) in _AIRPORTS.items():
        if country not in grouped:
            grouped[country] = []
        grouped[country].append({
            "code": code,
            "city": city,
            "country": country,
            "flag": flag,
            "choice": f"{code} · {city} ({country}) {flag}",
        })
    return grouped


def get_popular_region_presets() -> dict[str, list[str]]:
    """자주 찾는 대표 여행 권역별 추천 공항 IATA 코드 목록."""
    return {
        "동남아 인기 휴양지": ["CXR", "PQC", "CEB", "KLO", "DPS", "BKI", "HKT"],
        "베트남 주요 (다낭/나트랑/푸꾸옥/하노이)": ["DAD", "CXR", "PQC", "HAN"],
        "일본 인기 (도쿄/오사카/후쿠오카/삿포로/오키나와)": ["NRT", "KIX", "FUK", "CTS", "OKA"],
        "태국 주요 (방콕/치앙마이/푸켓)": ["BKK", "CNX", "HKT"],
        "대만·홍콩 (타이베이/가오슝/홍콩)": ["TPE", "KHH", "HKG"],
        "필리핀 휴양지 (세부/보라카이/클라크)": ["CEB", "KLO", "CRK"],
        "괌·사이판": ["GUM", "SPN"],
    }


def suggest_cloned_label(original_label: str, origin_code: str, old_dest: str, new_dest: str) -> str:
    """기존 조건 라벨과 기존 도착지를 참고하여 새 도착지에 어울리는 라벨 자동 생성."""
    old_info = airport_info(old_dest)
    new_info = airport_info(new_dest)
    old_city_raw = old_info.get("city") or old_dest
    new_city_raw = new_info.get("city") or new_dest

    old_city = old_city_raw.split("(")[0].strip()
    new_city = new_city_raw.split("(")[0].strip()

    label = (original_label or "").strip()
    if not label:
        return f"{new_city} 감시"

    # 원본 라벨에 옛 도시명이 들어있으면 새 도시명으로 교체
    if old_city and old_city in label:
        return label.replace(old_city, new_city)
    if old_city_raw and old_city_raw in label:
        return label.replace(old_city_raw, new_city)
    if old_dest.upper() in label.upper():
        idx = label.upper().find(old_dest.upper())
        return label[:idx] + new_dest.upper() + label[idx + len(old_dest):]

    return f"{label} · {new_city}"

