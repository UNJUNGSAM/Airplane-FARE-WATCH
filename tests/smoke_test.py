"""오프라인 스모크 테스트 - DB / 규칙 엔진 / 가격 파서 / 알림 포맷 검증.

실행: python tests/smoke_test.py  (네트워크 호출 없음)
"""
from __future__ import annotations

import sys
import tempfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.database import Database, now_str, parse_dt  # noqa: E402
from app.models import DealDecision, FlightOffer, WatchCondition  # noqa: E402
from app.providers.google_flights import parse_price  # noqa: E402
from app.services import notifier  # noqa: E402
from app.services.gemini_service import GeminiService  # noqa: E402
from app.services.rule_engine import evaluate_deal  # noqa: E402


def main() -> int:
    failures: list[str] = []

    def check(name: str, cond: bool) -> None:
        print(f"{'PASS' if cond else 'FAIL'} - {name}")
        if not cond:
            failures.append(name)

    # ---------- 가격 파서 ----------
    check("parse_price 숫자", parse_price(123400) == 123400.0)
    check("parse_price 원화 문자열", parse_price("₩123,400") == 123400.0)
    check("parse_price 달러 문자열", parse_price("$1,234.56") == 1234.56)
    check("parse_price None", parse_price(None) is None)
    check("parse_price 빈 문자열", parse_price("") is None)

    # ---------- DB ----------
    tmp = Path(tempfile.mkdtemp()) / "test.db"
    db = Database(str(tmp))
    db.init_schema()

    w = WatchCondition(
        label="도쿄 테스트", origin="ICN", destination="NRT",
        trip_type="round", depart_date="2026-09-30", return_date="2026-10-03",
        adults=1, currency="KRW", target_price=450000,
        drop_percent=15, percentile=10, cooldown_hours=6,
    )
    wid = db.add_watch(w)
    got = db.get_watch(wid)
    check("감시 조건 저장/조회", got is not None and got.origin == "ICN" and got.active)

    # 이력 12건 기록 (첫 관측가 600000, 점점 하락)
    prices = [600000, 590000, 585000, 580000, 575000, 570000,
              565000, 560000, 555000, 550000, 545000, 480000]
    for p in prices:
        db.add_price_record(
            wid,
            FlightOffer(airline="Test Air", price=p, currency="KRW",
                        departure="08:00", arrival="17:00", stops=0),
            checked_at=now_str(),
        )
    db.update_watch_fields(wid, first_seen_price=prices[0])

    stats = db.price_stats(wid, days=30, percentile=10)
    check("통계 count=12", stats["count"] == 12)
    check("통계 min=480000", stats["min"] == 480000.0)
    check("통계 first=600000", stats["first"] == 600000.0)
    # 선형 보간 p10: 정렬 시 [480000, 545000, ...] → idx 1.1 지점 = 545500
    check("백분위 산출", stats["pct_value"] is not None and abs(stats["pct_value"] - 545500) < 1)

    hist = db.get_history(wid, days=30)
    check("이력 조회 12건", len(hist) == 12)

    # ---------- 출발/귀국 시간대·경유 필터 컬럼 ----------
    wid2 = db.add_watch(WatchCondition(
        origin="ICN", destination="DAD", depart_date="2026-09-23",
        return_date="2026-09-27", trip_type="round",
        dep_hour_from=0, dep_hour_to=12,
        ret_hour_from=0, ret_hour_to=2, max_stops=0))
    w2 = db.get_watch(wid2)
    check("시간대 저장/조회", w2.dep_hour_from == 0 and w2.dep_hour_to == 12)
    check("귀국 시간대 저장/조회", w2.ret_hour_from == 0 and w2.ret_hour_to == 2)
    check("경유 필터 저장/조회", w2.max_stops == 0)
    db.update_watch_fields(wid2, dep_hour_from=20, max_stops=1, ret_hour_from=12)
    w2b = db.get_watch(wid2)
    check("시간대 부분 업데이트", w2b.dep_hour_from == 20 and w2b.dep_hour_to == 12)
    check("귀국 시간대 업데이트", w2b.ret_hour_from == 12 and w2b.ret_hour_to == 2)
    check("경유 필터 업데이트", w2b.max_stops == 1)

    # ---------- Gemini 파싱 정규화 · JSON 언래핑 · 폴백 파서 ----------
    from datetime import date
    from app.services.gemini_service import (
        _extract_json_items,
        normalize_draft,
        parse_watch_query_fallback,
    )

    nd = normalize_draft({
        "origin": "icn", "destination": "DAD", "depart_date": "2026-09-23",
        "trip_type": "round", "return_date": "2026-09-27", "adults": "2",
        "target_price": "400000", "currency": "krw",
        "dep_hour_from": 20, "dep_hour_to": 23, "label": "테스트",
    })
    check("normalize 형변환",
          nd["origin"] == "ICN" and nd["adults"] == 2
          and nd["target_price"] == 400000.0 and nd["dep_hour_from"] == 20
          and nd["currency"] == "KRW")
    try:
        normalize_draft({"origin": "ICN"})
        norm_ok = False
    except ValueError:
        norm_ok = True
    check("normalize 필수 누락 예외", norm_ok)
    nd2 = normalize_draft({"origin": "ICN", "destination": "PQC",
                           "depart_date": "2026-09-24"})
    check("normalize 시간대 기본 None", nd2["dep_hour_from"] is None
          and nd2["dep_hour_to"] is None)
    nd3 = normalize_draft({"origin": "ICN", "destination": "PQC",
                           "depart_date": "2026-09-24", "max_stops": 0,
                           "label": "푸꾸옥 9/24"})
    check("normalize 경유 필터", nd3["max_stops"] == 0
          and "직항" not in nd3["label"])

    # 출발지 생략 시 ICN 기본값 + 한글 도시명 + 만원 가격 파싱 + 과거 날짜 내년 보정
    nd4 = normalize_draft(
        {"destination": "다낭", "depart_date": "2026-03-10", "trip_type": "round",
         "target_price": "35만원", "dep_hour_from": 20, "dep_hour_to": 2},
        roll_past_dates=True, today=date(2026, 12, 2),
    )
    check("출발지 생략 기본 ICN + 한글 도시 변환",
          nd4["origin"] == "ICN" and nd4["destination"] == "DAD")
    check("과거 날짜 자동 내년 보정 + 왕복 기본 3박4일",
          nd4["depart_date"] == "2027-03-10" and nd4["return_date"] == "2027-03-13")
    check("만원 단위 금액 + 야간 시간대 보정",
          nd4["target_price"] == 350000.0 and nd4["dep_hour_from"] == 20 and nd4["dep_hour_to"] == 23)

    # 래핑된 JSON 언래핑
    wrapped = '```json\n{"conditions": [{"destination": "NRT", "depart_date": "2027-05-01"}]}\n```'
    items = _extract_json_items(wrapped)
    check("래핑 JSON 언래핑", len(items) == 1 and items[0]["destination"] == "NRT")

    # 내장 한국어 폴백 파서
    fb = parse_watch_query_fallback(
        "1월 15일 출발 1월 19일 귀국 다낭, 나트랑 직항 밤비행기 35만원 이하 왕복",
        today=date(2026, 12, 2),
    )
    check("폴백 파서 다중 목적지", [x["destination"] for x in fb] == ["DAD", "CXR"])
    check("폴백 파서 날짜/목표가/직항/밤비행기",
          fb[0]["depart_date"] == "2027-01-15" and fb[0]["return_date"] == "2027-01-19"
          and fb[0]["target_price"] == 350000.0 and fb[0]["max_stops"] == 0
          and fb[0]["dep_hour_from"] == 19)

    fb2 = parse_watch_query_fallback("부산 출발 오사카 3박 4일 25만원", today=date(2026, 12, 2))
    check("폴백 파서 출발지/박수",
          fb2[0]["origin"] == "PUS" and fb2[0]["destination"] == "KIX"
          and fb2[0]["trip_type"] == "round" and fb2[0]["target_price"] == 250000.0)

    # 504 DEADLINE_EXCEEDED 즉시 모델 전환 + 빠른 모델 우선순위
    from app.services.gemini_service import _is_retryable, summarize_gemini_error
    check("504 DEADLINE_EXCEEDED는 같은 모델 재시도 안 함",
          _is_retryable(RuntimeError("504 DEADLINE_EXCEEDED")) is False)
    check("503 UNAVAILABLE은 재시도 대상",
          _is_retryable(RuntimeError("503 UNAVAILABLE")) is True)
    check("504 오류 간결 요약", "504" in summarize_gemini_error(RuntimeError("504 DEADLINE_EXCEEDED")))
    cands = GeminiService()._candidate_models(prefer_fast=True)
    check("대화형 파싱은 빠른 2.5-flash가 3.6-flash보다 우선",
          cands.index("gemini-2.5-flash") < cands.index("gemini-3.6-flash"))

    db.delete_watch(wid2)  # 뒤의 활성 조회 검증을 위해 정리

    # ---------- 공항 메타데이터 ----------
    from app.airports import airport_info, destination_label

    info = airport_info("DAD")
    check("공항 정보 다낭", info["city"] == "다낭" and info["country"] == "베트남"
          and info["flag"] == "🇻🇳")
    check("미등록 공항 폴백", airport_info("XXX")["country"] == "기타")
    check("목적지 라벨", destination_label("NRT") == "도쿄(나리타) (NRT)")

    # ---------- 딜 상태 판정 ----------
    from app.services.deal import deal_status

    st_best = {"count": 5, "min": 100.0, "max": 200.0, "avg": 150.0,
               "first": 200.0, "last": 100.0, "pct_value": 110.0}
    d_best = deal_status(st_best)
    check("딜 판정 역대 최저", d_best["level"] == "best"
          and d_best["discount_first"] == 50.0)
    st_good = {"count": 5, "min": 100.0, "max": 200.0, "avg": 150.0,
               "first": 200.0, "last": 140.0, "pct_value": 110.0}
    check("딜 판정 평균 이하", deal_status(st_good)["level"] == "good")
    st_high = {"count": 5, "min": 100.0, "max": 200.0, "avg": 150.0,
               "first": 200.0, "last": 190.0, "pct_value": 110.0}
    check("딜 판정 비쌈", deal_status(st_high)["level"] == "high")
    check("딜 판정 데이터 없음", deal_status({"count": 0})["level"] == "unknown")
    d_trend = deal_status(st_good, [{"price": 200.0}, {"price": 140.0}])
    check("딜 판정 추세", d_trend["trend_pct"] == -30.0)

    # ---------- 항공편 스냅샷 ----------
    wid3 = db.add_watch(WatchCondition(origin="ICN", destination="DAD",
                                       depart_date="2026-09-23"))
    from app.models import FlightOffer as FO

    db.add_offer_snapshot(wid3, [
        FO(airline="A", airline_codes=["TW"], price=100, departure="08:00"),
        FO(airline="B", airline_codes=["7C"], price=120, departure="09:00"),
        FO(airline="C", airline_codes=["LJ"], price=130, departure="10:00"),
    ], checked_at="2026-01-01T10:00:00", top_n=2)
    snaps = db.get_latest_offers(wid3)
    check("스냅샷 top_n 저장", len(snaps) == 2 and snaps[0]["price"] == 100.0)
    check("스냅샷 항공사 코드", snaps[0]["airline_codes"] == ["TW"])
    db.prune_snapshots(max_per_watch=1)
    check("스냅샷 프루닝", len(db.get_latest_offers(wid3)) == 1)  # 행 수 기준 1행만 유지
    db.delete_watch(wid3)

    # ---------- 규칙 엔진 ----------
    watch = db.get_watch(wid)

    d = evaluate_deal(watch, 480000, stats)
    check("목표가+하락률+백분위 동시 발동", d.should_notify and len(d.reasons) >= 2)

    d2 = evaluate_deal(watch, 599000, {"count": 12, "pct_value": 500000})
    check("고가에서는 미발동", not d2.should_notify and not d2.reasons)

    # 쿨다운: 방금 알렸다고 가정
    db.update_watch_fields(wid, last_notified_at=now_str())
    watch_cool = db.get_watch(wid)
    d3 = evaluate_deal(watch_cool, 400000, stats)
    check("쿨다운 중 억제", not d3.should_notify and "쿨다운" in d3.detail)

    # 쿨다운 경과 후 재발동
    old = (parse_dt(now_str()) - timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%S")
    db.update_watch_fields(wid, last_notified_at=old)
    watch_old = db.get_watch(wid)
    d4 = evaluate_deal(watch_old, 400000, stats)
    check("쿨다운 경과 후 재발동", d4.should_notify)

    # 재알림 억제: 직전 알림가보다 낮아졌을 때만 다시 알린다
    db.update_watch_fields(wid, last_notified_at=old, last_notified_price=400000.0)
    watch_re = db.get_watch(wid)
    d4a = evaluate_deal(watch_re, 400000, stats)
    check("같은 가격이면 재알림 억제", not d4a.should_notify and "직전 알림가" in d4a.detail)
    d4b = evaluate_deal(watch_re, 410000, stats)
    check("더 비싸져도 재알림 억제", not d4b.should_notify)
    d4c = evaluate_deal(watch_re, 399000, stats)
    check("직전 알림가보다 낮아지면 재알림", d4c.should_notify)
    db.update_watch_fields(wid, last_notified_price=None)  # 이후 테스트에 영향 없도록 원복

    # 백분위 규칙: 관측 부족 시 비활성
    d5 = evaluate_deal(watch_old, 480000, {"count": 3, "pct_value": 500000})
    check("관측 3회면 백분위 규칙 미적용", all("백분위" not in r for r in d5.reasons))

    # ---------- 알림 포맷 ----------
    offer = FlightOffer(airline="Korean Air <테스트>", price=480000, currency="KRW",
                        departure="08:25", arrival="10:45", stops=0, is_best=True)
    msg = notifier.format_hot_deal(
        watch_old, offer,
        DealDecision(should_notify=True, reasons=["목표가 도달"], detail=""),
        "평균보다 15% 낮습니다.",
    )
    check("알림 메시지에 가격 포함", "480,000 KRW" in msg)
    check("HTML 이스케이프 적용", "<" in msg and "<테스트>" not in msg)
    check("Gemini 분석 문구 포함", "Gemini 분석" in msg)

    # ---------- 편집/삭제/프루닝 ----------
    db.set_active(wid, False)
    check("비활성 전환", db.get_watch(wid).active is False)
    check("활성만 조회 0건", db.list_watches(active_only=True) == [])
    db.prune_history(keep_days=90, max_rows_per_watch=5)
    check("프루닝 후 최대 5행", len(db.get_history(wid, days=36500)) <= 5)
    db.delete_watch(wid)
    check("삭제", db.get_watch(wid) is None)

    # ---------- 전체 초기화 ----------
    db.add_watch(WatchCondition(origin="ICN", destination="CXR",
                                depart_date="2026-09-24"))
    db.add_watch(WatchCondition(origin="ICN", destination="PQC",
                                depart_date="2026-09-24"))
    n = db.delete_all_watches()
    check("전체 초기화", n >= 2 and db.list_watches() == [])

    # ---------- 출발일 경과 조건 자동 종료 ----------
    from app.services.checker import retire_expired_watches
    past_id = db.add_watch(WatchCondition(origin="ICN", destination="NRT",
                                          depart_date="2020-01-01"))
    future_id = db.add_watch(WatchCondition(origin="ICN", destination="NRT",
                                            depart_date="2099-01-01"))
    retired = retire_expired_watches(db)  # 텔레그램 미설정 환경이라 발송은 건너뜀
    check("과거 출발일만 종료", [w.id for w in retired] == [past_id])
    check("종료된 조건은 비활성", db.get_watch(past_id).active is False)
    check("미래 조건은 그대로 가동", db.get_watch(future_id).active is True)
    check("두 번째 호출은 종료 대상 없음", retire_expired_watches(db) == [])

    # ---------- 알림 로그 상한 ----------
    for i in range(30):
        db.log_notification(future_id, 1000.0 + i, "테스트", "m")
    db.prune_notifications(max_rows=10)
    kept = db.list_notifications(limit=100)
    check("알림 로그 10건만 유지", len(kept) == 10)
    check("최신 알림이 남는다", kept[0]["price"] == 1029.0)

    # ---------- Gemini 미설정 동작 ----------
    g = GeminiService()
    if not g.available:
        check("키 없으면 analyze_deal 빈 문자열", g.analyze_deal(watch_old, 1, {}) == "")

    # ---------- SerpApi Google Flights 제공자 파싱 ----------
    from app.providers.serpapi_flights import SerpApiFlightsProvider

    sp = SerpApiFlightsProvider("test-key")
    w_serp = WatchCondition(
        label="다낭 연말",
        origin="ICN",
        destination="DAD",
        trip_type="round",
        depart_date="2026-12-30",
        return_date="2027-01-03",
        adults=2,
        currency="KRW",
        dep_hour_from=20,
        dep_hour_to=23,
        ret_hour_from=12,
        ret_hour_to=23,
        max_stops=0,
    )
    sp_params = sp._build_params(w_serp)
    check("SerpApi engine=google_flights", sp_params["engine"] == "google_flights")
    check("SerpApi 왕복 type=1", sp_params["type"] == "1" and sp_params["return_date"] == "2027-01-03")
    check("SerpApi 직항 stops=1", sp_params["stops"] == "1")
    check("SerpApi 시간대 필터", sp_params["outbound_times"] == "20,23" and sp_params["return_times"] == "12,23")
    sample_payload = {
        "best_flights": [
            {
                "price": 542000,
                "flights": [
                    {
                        "airline": "티웨이항공",
                        "flight_number": "TW 125",
                        "departure_airport": {"id": "ICN", "time": "2026-12-30 21:10"},
                        "arrival_airport": {"id": "DAD", "time": "2026-12-31 00:05"},
                    }
                ],
            }
        ],
        "other_flights": [
            {
                "price": 498000,
                "flights": [
                    {
                        "airline": "비엣젯항공",
                        "flight_number": "VJ 879",
                        "departure_airport": {"id": "ICN", "time": "2026-12-30 22:30"},
                        "arrival_airport": {"id": "HAN", "time": "2026-12-31 01:15"},
                    },
                    {
                        "airline": "비엣젯항공",
                        "flight_number": "VJ 501",
                        "departure_airport": {"id": "HAN", "time": "2026-12-31 06:00"},
                        "arrival_airport": {"id": "DAD", "time": "2026-12-31 07:20"},
                    },
                ],
                "layovers": [{"id": "HAN", "name": "Hanoi"}],
            }
        ],
    }
    parsed_offers = sp._parse_payload(sample_payload, currency="KRW")
    parsed_offers.sort(key=lambda o: o.price)
    check("SerpApi 오퍼 2건 파싱", len(parsed_offers) == 2)
    check("SerpApi 최저가 경유 오퍼 파싱", parsed_offers[0].price == 498000.0 and parsed_offers[0].stops == 1 and parsed_offers[0].layovers == "HAN")
    check("SerpApi 직항 항공사 코드 추출", parsed_offers[1].airline == "티웨이항공" and parsed_offers[1].airline_codes == ["TW"] and parsed_offers[1].is_best is True)

    # ---------- 조건 수정 시 이전 가격 기록 정리 ----------
    tmp2 = Path(tempfile.mkdtemp()) / "edit.db"
    db2 = Database(str(tmp2))
    db2.init_schema()
    wid = db2.add_watch(WatchCondition(origin="ICN", destination="PVG", trip_type="one-way",
                                       depart_date="2026-12-31"))
    layover = FlightOffer(airline="경유항공", price=310000, currency="KRW", stops=1)
    direct = FlightOffer(airline="직항항공", price=650000, currency="KRW", stops=0)
    db2.add_price_record(wid, layover, checked_at="2026-12-07T10:00:00")
    db2.add_offer_snapshot(wid, [layover], checked_at="2026-12-07T10:00:00", top_n=5)
    db2.update_watch_fields(wid, first_seen_price=310000.0, last_checked_at="2026-12-07T10:00:00")

    check("라벨만 수정하면 기록 유지",
          db2.edit_watch(wid, label="상하이") is False
          and len(db2.get_history(wid, days=3650)) == 1)
    check("경유 조건 변경 시 이전 기록 삭제",
          db2.edit_watch(wid, max_stops=0) is True
          and db2.get_history(wid, days=3650) == []
          and db2.get_latest_offers(wid) == [])
    w2 = db2.get_watch(wid)
    check("경유 조건 변경 시 판정 기준 초기화",
          w2.first_seen_price is None and w2.last_checked_at is None and w2.max_stops == 0)

    # 예전 버전에서 조건만 바뀌고 남아 있던 경유 기록 → 시작 시 자동 정리
    db2.add_price_record(wid, layover, checked_at="2026-12-08T10:00:00")
    db2.add_price_record(wid, direct, checked_at="2026-12-09T10:00:00")
    db2.add_offer_snapshot(wid, [layover], checked_at="2026-12-08T10:00:00", top_n=5)
    db2.update_watch_fields(wid, first_seen_price=310000.0)
    db2.init_schema()
    hist2 = db2.get_history(wid, days=3650)
    check("시작 시 경유 조건에 안 맞는 옛 기록 정리",
          [h["price"] for h in hist2] == [650000.0] and db2.get_latest_offers(wid) == [])
    check("정리 후 첫 관측가를 남은 기록 기준으로 재설정",
          db2.get_watch(wid).first_seen_price == 650000.0)

    print()
    if failures:
        print(f"총 {len(failures)}개 실패: {failures}")
        return 1
    print("모든 스모크 테스트 통과!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
