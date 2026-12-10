"""국민연금 조회 모듈(services/nps.py) 점검 — 가짜 API 응답만 쓰고 네트워크·LLM은 쓰지 않는다.

실행: backend/에서 `python3 -m scripts.check_nps`
"""
from config import settings
from services import nps


def month_list(first_ym: int, count: int) -> list[str]:
    """first_ym부터 거꾸로 count개 달(YYYYMM)."""
    out, y, m = [], first_ym // 100, first_ym % 100
    for _ in range(count):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


class FakeApi:
    """사업장 행 목록을 주면 getBassInfoSearchV2/Detail/Period 응답을 흉내 낸다. 호출 수를 센다."""

    def __init__(self, rows: list[dict], members=None, fail_on=None, latin_blind=False):
        self.rows, self.calls, self.fail_on, self.latin_blind = rows, [], fail_on, latin_blind
        self.members = members or (lambda row: 100)
        self.terms = []

    def __call__(self, operation: str, **p):
        self.calls.append(operation)
        if self.fail_on == operation:
            raise nps.NpsError("가짜 실패")
        if operation == "getBassInfoSearchV2":
            want = p["wkplNm"]
            self.terms.append(want)
            if self.latin_blind and any("a" <= c.lower() <= "z" for c in want):  # 실제 API는 영문자가 든 검색어를 못 찾는다
                return {"totalCount": 0, "items": ""}
            hit = [r for r in self.rows if want in r["wkplNm"] and ("bzowrRgstNo" not in p or r["bzowrRgstNo"].startswith(p["bzowrRgstNo"]))]
            start = (p["pageNo"] - 1) * p["numOfRows"]
            return {"totalCount": len(hit), "items": {"item": hit[start:start + p["numOfRows"]]}}
        row = next(r for r in self.rows if r["seq"] == p["seq"])
        if operation == "getDetailInfoSearchV2":
            return {"items": {"item": {"jnngpCnt": self.members(row), "crrmmNtcAmt": "1000", "adptDt": "20200101"}}}
        return {"items": {"item": {"nwAcqzrCnt": 3, "lssJnngpCnt": 1}}}


def rows_for(name: str, prefix: str, first_ym=202610, months=14, seq0=1000) -> list[dict]:
    return [{"seq": seq0 + i, "dataCrtYm": ym, "wkplNm": name, "bzowrRgstNo": prefix + "****"}
            for i, ym in enumerate(month_list(first_ym, months))]


def main():
    # 1. 이름 정리: 법인 표기·영문 병기 제거, 영문 약자는 한글로(단 TVING의 TV는 그대로)
    assert nps.strip_name("(주)토스") == "토스" and nps.strip_name("노타(Nota)") == "노타"
    assert nps.strip_name("SK온") == "에스케이온" and nps.strip_name("TVING") == "TVING"
    assert nps.normalize_name("주식회사 지신") == nps.normalize_name("(주)지신") == "지신"
    print("1. 이름 정리: 법인 표기·영문 병기 제거, SK→에스케이는 바꾸되 TVING은 그대로")

    # 2. 번호+이름으로 한 곳 확정: 14개월 행 중 최근 12개월만 받고, 호출은 검색 1 + 12×2
    api = FakeApi(rows_for("주식회사마키나락스", "441860"), members=lambda r: 186 if r["dataCrtYm"] == "202610" else 150)
    got = nps.lookup("(주)마키나락스", "441-86-01234", call=api)
    assert got["status"] == "matched" and len(api.calls) == 1 + 24, (got["status"], len(api.calls))
    data = got["nps_data"]
    assert sorted(data["detail"]) == sorted(month_list(202610, 12)) and data["query"]["business_no6"] == "441860"
    months = nps.monthly(data)
    assert months[0] == {"ym": "202610", "members": 186, "acquired": 3, "lost": 1} and len(months) == 12
    assert nps.employee_count_text(data) == "186명 (국민연금 기준 2026-10)"
    print("2. 번호+이름으로 확정: 최근 12개월만 받고 인원 문구는 최신월 기준(호출 25회)")

    # 3. 표기가 월마다 다른 같은 사업장(지신)은 하나로 이어 붙인다
    rows = rows_for("주식회사 지신", "319880", first_ym=202610, months=8) + rows_for("지신", "319880", first_ym=202602, months=4, seq0=2000)
    got = nps.lookup("(주)지신", "3198803248", call=FakeApi(rows))
    assert got["status"] == "matched" and len(got["nps_data"]["detail"]) == 12, got["status"]
    print("3. 월마다 표기가 다른 같은 사업장은 하나로 이어 붙어 12개월이 된다")

    # 4. 본사와 현장은 함께 확정, 본사 이름이 없어도 회사명으로 시작하면 확정, 회사명과 무관한 이름뿐이면 여럿
    rows = rows_for("코오롱글로벌", "120815", months=3) + rows_for("코오롱글로벌 광주현장", "120815", months=3, seq0=2000)
    assert len(nps.lookup("코오롱글로벌(주)", "1208150012", call=FakeApi(rows))["nps_data"]["workplaces"]) == 2
    rows = rows_for("코오롱글로벌 광주현장", "120815", months=3) + rows_for("코오롱글로벌 부산현장", "120815", months=3, seq0=2000)
    assert len(nps.lookup("코오롱글로벌(주)", "1208150012", call=FakeApi(rows))["nps_data"]["workplaces"]) == 2
    rows = rows_for("무관한회사 코오롱", "120815", months=3) + rows_for("다른회사 코오롱", "120815", months=3, seq0=2000)
    assert nps.lookup("코오롱", "1208150012", call=FakeApi(rows))["status"] == "ambiguous"
    print("4. 본사·현장을 함께 확정, 회사명과 무관한 이름뿐이면 여럿")

    # 구분자로 끊기거나 사업장 말로 끝나면 같은 회사, 다른 단어가 바로 붙으면 별도 회사
    for workplace in ("한화에어로스페이스보은사업장", "한화에어로스페이스(주)-장교동", "한화에어로스페이스 (주)-임원", "한화에어로스페이스(주)원주공장", "（주）한화에어로스페이스"):
        assert nps.is_workplace_of(workplace, "한화에어로스페이스(주)"), workplace
    assert nps.is_workplace_of("SK온(주) 엔무브", "에스케이온주식회사") and nps.is_workplace_of("씨제이올리브영주식회사-비정규", "CJ올리브영")
    assert not nps.is_workplace_of("주식회사 그렙게임즈", "(주)그렙") and not nps.is_workplace_of("노타리", "노타")

    # 5. 번호 없이 이름만: 이름이 정확히 같은 사업장이 한 곳이면 확정, 번호가 다른 둘이면 여럿, 부분 일치뿐이면 없음
    one = rows_for("노타", "694880", months=3) + rows_for("노타리", "111111", months=3, seq0=2000)
    assert nps.lookup("노타", None, call=FakeApi(one))["status"] == "matched"
    two = rows_for("정식품", "315811", months=3) + rows_for("정식품", "999999", months=3, seq0=2000)
    assert nps.lookup("정식품", None, call=FakeApi(two))["status"] == "ambiguous"
    assert nps.lookup("토스", None, call=FakeApi(rows_for("토스뱅크", "111111", months=3)))["status"] == "none"
    print("5. 번호 없이 이름만: 이름이 정확히 같고 번호가 하나면 확정, 번호가 둘이면 여럿, 부분 일치뿐이면 없음")

    # 6. 검색 결과가 없으면 none이고 상세 호출을 하지 않는다
    api = FakeApi([])
    assert nps.lookup("없는회사", "1234560000", call=api) == {"status": "none", "nps_data": None} and api.calls == ["getBassInfoSearchV2"]
    print("6. 검색 결과 없음: none, 검색 1회만 호출")

    # 7. 마스킹된 번호도 앞 6자리로 쓴다, 한 달이 빠진 사업장도 오류 없이 처리
    rows = [r for r in rows_for("마키나락스", "441860", months=5) if r["dataCrtYm"] != "202609"]
    got = nps.lookup("마키나락스", "441860****", call=FakeApi(rows))
    assert got["status"] == "matched" and "202609" not in got["nps_data"]["detail"] and len(got["nps_data"]["detail"]) == 4
    print("7. 마스킹 번호는 앞 6자리로 검색하고, 빠진 달이 있어도 있는 달만 처리")

    # 8. 검색 결과가 100행을 넘으면 여러 쪽을 이어 받는다
    rows = rows_for("가나다", "111111", months=3) + [
        {"seq": 5000 + i, "dataCrtYm": "202610", "wkplNm": f"가나다 {i}호", "bzowrRgstNo": "222222****"} for i in range(230)]
    api = FakeApi(rows)
    assert len(nps.search_workplaces("가나다", call=api)) == 233 and api.calls.count("getBassInfoSearchV2") == 3
    print("8. 검색 결과가 100행을 넘으면 쪽을 이어 받는다(233행, 3쪽)")

    # 9. 호출 실패는 "없음"이 아니라 NpsError로 올라온다(인증키가 없을 때도 네트워크 없이 같은 오류)
    try:
        nps.lookup("마키나락스", "441860", call=FakeApi(rows_for("마키나락스", "441860"), fail_on="getDetailInfoSearchV2"))
        raise AssertionError("실패가 삼켜짐")
    except nps.NpsError:
        pass
    settings.data_go_kr_api_key = ""
    try:
        nps.lookup("마키나락스", "441860")
        raise AssertionError("키 없이 조회됨")
    except nps.NpsError as e:
        assert "DATA_GO_KR_API_KEY" in str(e)
    print("9. 호출 실패·인증키 없음은 NpsError로 올라오고 \"없음\"으로 처리되지 않는다")

    # 10. 실제 호출 URL에 인증키와 파라미터가 모두 들어간다(httpx의 params 인자가 URL의 키를 지우던 문제)
    import httpx
    seen = []

    class Resp:
        def raise_for_status(self): pass
        def json(self): return {"response": {"header": {"resultCode": "00"}, "body": {"items": ""}}}

    orig, settings.data_go_kr_api_key = httpx.get, "abc/def+ghi=="
    httpx.get = lambda url, **kw: seen.append(url) or Resp()
    try:
        nps._call("getBassInfoSearchV2", wkplNm="마키나락스", numOfRows=100, pageNo=1)
    finally:
        httpx.get = orig
    assert "serviceKey=abc%2Fdef%2Bghi%3D%3D&" in seen[0] and "wkplNm=" in seen[0] and "dataType=json" in seen[0], seen[0]
    print("10. 호출 URL에 인증키(URL 인코딩)와 검색 파라미터가 함께 들어간다")

    # 11. 번호 검색이 0건이면 이름의 한글 덩어리 + 번호로 다시 찾는다(비큐AI → (주)비큐에이아이)
    api = FakeApi(rows_for("(주)비큐에이아이", "221811", months=14), latin_blind=True)
    got = nps.lookup("비큐AI", "2218110000", call=api)
    assert got["status"] == "matched" and api.terms == ["비큐AI", "비큐"], (got["status"], api.terms)
    assert nps.employee_count_text(got["nps_data"]) == "100명 (국민연금 기준 2026-10)" and nps.workplace_names(got["nps_data"]) == ["(주)비큐에이아이"]
    assert nps.hangul_part("SK이노베이션(주)") == "이노베이션" and nps.hangul_part("(주)AB") is None
    print("11. 번호 검색 0건이면 한글 덩어리+번호로 재검색해 확정, 한글이 없으면 재검색 안 함")

    # 12. 재검색은 0건일 때만: 첫 검색에 결과가 있거나, 이름 전체가 한글이라 같은 검색어면 다시 부르지 않는다
    api = FakeApi(rows_for("주식회사마키나락스", "441860", months=2))
    nps.lookup("(주)마키나락스", "4418600000", call=api)
    assert api.terms == ["마키나락스"]
    api = FakeApi([])
    assert nps.lookup("스펙트라브레인", "6468700000", call=api)["status"] == "none" and api.terms == ["스펙트라브레인"]
    api = FakeApi([], latin_blind=True)
    assert nps.lookup("SK이노베이션", None, call=api)["status"] == "none" and api.terms == ["에스케이이노베이션"]
    print("12. 재검색은 번호가 있고 첫 검색이 0건이며 검색어가 달라질 때만(그 외 검색 1회)")

    # 13. 번호가 있으면 이름이 회사명으로 시작하는 사업장을 모두 더한다(같은 번호의 무관한 회사·탈퇴 사업장은 제외)
    sk = rows_for("SK이노베이션", "101863", months=14) + rows_for("SK이노베이션(주) E&S", "101863", months=14, seq0=2000) \
        + rows_for("무관한회사", "101863", months=14, seq0=3000) \
        + [{**r, "wkplJnngStcd": "2"} for r in rows_for("SK이노베이션 탈퇴지점", "101863", months=14, seq0=4000)]
    api = FakeApi(sk, members=lambda r: 547 if "E&S" in r["wkplNm"] else 1504, latin_blind=True)
    got = nps.lookup("SK이노베이션(주)", "1018630000", call=api)
    data = got["nps_data"]
    assert got["status"] == "matched" and api.terms == ["에스케이이노베이션", "이노베이션"] and len(data["workplaces"]) == 2, (got["status"], api.terms)
    assert nps.employee_count_text(data) == "2051명 (국민연금 기준 2026-10)" and nps.monthly(data)[0] == {"ym": "202610", "members": 2051, "acquired": 6, "lost": 2}
    assert nps.workplace_names(data) == ["SK이노베이션", "SK이노베이션(주) E&S"] and api.calls.count("getDetailInfoSearchV2") == 24
    # 없어진 사업장은 있던 달에만 더하고, 회사 최근 12개월보다 옛 달은 받지 않는다
    closed = rows_for("마키나", "441860", months=14) + rows_for("마키나 옛현장", "441860", first_ym=202601, months=14, seq0=2000)
    got = nps.lookup("마키나", "4418600000", call=FakeApi(closed))
    months = {m["ym"]: m["members"] for m in nps.monthly(got["nps_data"])}
    assert len(months) == 12 and min(months) == "202511" and months["202610"] == 100 and months["202601"] == 200, months
    # 번호가 없으면 이름이 정확히 같은 곳만 본다
    got = nps.lookup("SK이노베이션", None, call=FakeApi(rows_for("에스케이이노베이션", "101863", months=2) + rows_for("에스케이이노베이션지점", "101863", months=2, seq0=2000)))
    assert got["status"] == "matched" and "workplaces" not in got["nps_data"]
    print("13. 번호가 있으면 회사명으로 시작하는 사업장을 합산(탈퇴·무관 회사 제외), 없어진 곳은 있던 달만, 번호 없으면 정확히 같은 곳만")

    print("nps self-check 통과")


if __name__ == "__main__":
    main()
