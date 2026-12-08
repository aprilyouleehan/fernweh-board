#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Fernweh 예약보드 - 인스타그램 인사이트 자동 업데이트 스크립트

GitHub Actions에서 하루 몇 번 실행되어, 인스타그램 Graph API(계정 단위 Insights)로
최근 30일 조회수/프로필 방문/링크 클릭 수치를 가져와 index.html의
id="ig-period" / id="ig-views" / id="ig-profile-visits" / id="ig-link-clicks" 값을 갱신합니다.

메타의 API가 자주 바뀌기 때문에, 각 지표는 "시도해보고 안 되면 건너뛰기" 방식으로
동작합니다. 실패한 지표는 기존 숫자를 그대로 두고(0으로 덮어쓰지 않음),
GitHub Actions 로그에 어떤 지표가 성공/실패했는지 출력합니다.

필요한 환경 변수(GitHub Secrets):
  IG_ACCESS_TOKEN  - Meta for Developers에서 발급한 인스타그램 액세스 토큰
  IG_USER_ID       - 인스타그램 비즈니스 계정 ID (예: 17841476711055687)
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API_VERSION = "v23.0"
BASE_URL = f"https://graph.instagram.com/{API_VERSION}"
INDEX_HTML_PATH = "index.html"

KST = timezone(timedelta(hours=9))


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "fernweh-board-bot"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def try_metric(ig_user_id, token, metric, metric_type, since, until):
    """하나의 지표를 가져와서 total 값을 반환. 실패하면 (None, 에러메시지)."""
    url = (
        f"{BASE_URL}/{ig_user_id}/insights"
        f"?metric={metric}&metric_type={metric_type}&period=day"
        f"&since={since}&until={until}&access_token={token}"
    )
    try:
        data = fetch(url)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
            msg = body.get("error", {}).get("message", str(e))
        except Exception:
            msg = str(e)
        return None, msg
    except Exception as e:
        return None, str(e)

    try:
        entries = data["data"][0]
        if metric_type == "total_value":
            total = entries["total_value"]["value"]
        else:
            total = sum(point["value"] for point in entries["values"])
        return int(total), None
    except Exception as e:
        return None, f"응답 파싱 실패: {e} / raw={data}"


def format_count(n):
    """3.9만 / 2,113 같은 대시보드 표기 형식으로 변환."""
    if n >= 10000:
        formatted = n / 10000
        s = f"{formatted:.1f}".rstrip("0").rstrip(".")
        return f"{s}만"
    return f"{n:,}"


def replace_by_id(html, element_id, new_text):
    """id="..." 를 가진 태그의 텍스트 내용을 교체. 못 찾으면 html 그대로 반환하고 False."""
    pattern = re.compile(
        r'(id="' + re.escape(element_id) + r'"[^>]*>)([^<]*)(</)'
    )
    if not pattern.search(html):
        return html, False
    new_html = pattern.sub(lambda m: m.group(1) + new_text + m.group(3), html, count=1)
    return new_html, True


def main():
    token = os.environ.get("IG_ACCESS_TOKEN")
    ig_user_id = os.environ.get("IG_USER_ID")
    if not token or not ig_user_id:
        print("IG_ACCESS_TOKEN 또는 IG_USER_ID 환경변수가 없습니다.", file=sys.stderr)
        sys.exit(1)

    today = datetime.now(KST).date()
    since_date = today - timedelta(days=29)
    since = int(datetime(since_date.year, since_date.month, since_date.day, tzinfo=KST).timestamp())
    until = int(datetime(today.year, today.month, today.day, 23, 59, 59, tzinfo=KST).timestamp())

    # (대시보드 id, 표시이름, 시도할 API metric 이름들, metric_type)
    targets = [
        ("ig-views", "컨텐츠 조회수", ["views"], "total_value"),
        ("ig-profile-visits", "프로필 방문", ["profile_views"], "total_value"),
        ("ig-link-clicks", "예약 페이지 이동(링크 클릭)", ["website_clicks"], "total_value"),
    ]

    with open(INDEX_HTML_PATH, "r", encoding="utf-8") as f:
        html = f.read()

    any_change = False
    summary = []

    for element_id, label, metric_candidates, metric_type in targets:
        value = None
        last_err = None
        for metric in metric_candidates:
            value, err = try_metric(ig_user_id, token, metric, metric_type, since, until)
            if value is not None:
                break
            last_err = err

        if value is None:
            summary.append(f"[건너뜀] {label} ({element_id}): 가져오기 실패 - {last_err}")
            continue

        text = format_count(value)
        html, changed = replace_by_id(html, element_id, text)
        if changed:
            any_change = True
            summary.append(f"[성공] {label} ({element_id}): {text}")
        else:
            summary.append(f"[경고] {label} ({element_id}): 값은 가져왔지만 index.html에서 id를 못 찾음")

    # 기간 라벨 갱신: "11월 4일~12월 3일 · @fernweh_official_"
    period_text = f"{since_date.month}월 {since_date.day}일~{today.month}월 {today.day}일 · @fernweh_official_"
    html, period_changed = replace_by_id(html, "ig-period", period_text)
    if period_changed:
        any_change = True
        summary.append(f"[성공] 기간 라벨: {period_text}")

    print("=== 인스타그램 인사이트 업데이트 결과 ===")
    for line in summary:
        print(line)

    if any_change:
        with open(INDEX_HTML_PATH, "w", encoding="utf-8") as f:
            f.write(html)
        print("index.html 갱신됨.")
    else:
        print("변경 사항 없음 (모든 지표 실패 또는 값 동일).")


if __name__ == "__main__":
    main()
