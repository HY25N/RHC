# 서버를 지키는 것 두 가지 (api.py 가 씀)
# 1) HideQuery: 접속 기록에서 주소 뒤의 '?…'(검색어·집 주소)를 지움. 접속 기록에는 접속한 사람의 IP 도 같이 적히기 때문
# 2) kakao_limit: 한 사람이 하루에 카카오를 부르는 횟수 제한. 하루 무료 한도(경로는 1,000번)를 한 사람이 다 쓰지 못하게

import logging
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from kakao_route import KST

DAILY_LIMIT = 300                          # 한 사람이 주소(/route, /geocode, /address, /location)마다 하루에 부를 수 있는 횟수. 두 집을 한 번 비교하면 /route 를 많아야 6번쯤 씀
used = {"day": None, "count": {}}          # 오늘 날짜와 {(IP, 주소): 횟수}. 서버 메모리에만 두고, 날이 바뀌거나 서버가 다시 켜지면 지움


class HideQuery(logging.Filter):
    """'1.2.3.4:0 - "GET /address?q=화곡동… HTTP/1.1" 200' → '1.2.3.4:0 - "GET /address HTTP/1.1" 200'"""
    def filter(self, record):
        record.args = tuple(a.split("?")[0] if isinstance(a, str) else a for a in record.args or ())
        return True


def korean_date(now):
    """지금 시각 → 한국 날짜 (배포 서버 시계는 UTC, 카카오 한도는 한국 시간 하루 단위)"""
    return now.astimezone(KST).date()


async def kakao_limit(request: Request):
    """카카오를 부르는 주소에 붙임. 한 사람(IP 하나, 같은 와이파이면 같이 셈)이 오늘 DAILY_LIMIT 번을 넘게 부르면 카카오에 묻지 않고 429"""
    ip = request.headers.get("cf-connecting-ip")      # 배포 서버(Render) 앞의 Cloudflare 가 적어 주는 접속한 사람의 IP
    if not ip:                                        # PC 에서 켠 서버에는 없음 → 세지 않음
        return
    today = korean_date(datetime.now(timezone.utc))
    if used["day"] != today:
        used["day"], used["count"] = today, {}
    key = (ip, request.url.path)
    used["count"][key] = used["count"].get(key, 0) + 1
    if used["count"][key] > DAILY_LIMIT:
        raise HTTPException(status_code=429, detail="오늘 찾을 수 있는 횟수를 다 썼어요. 내일 다시 이용해 주세요.")
