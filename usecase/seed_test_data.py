#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 usecase/test-data.json 通过后台 HTTP API 创建演示数据（可重复执行）。

只使用 Python 标准库，不直接写数据库。脚本会：
  1. 用管理员账号登录，取得会话 Cookie 与 CSRF Token；
  2. 幂等创建分会、会员（按手机号匹配）、活动、报名、签到码、抽奖工具与奖项；
  3. 仅为尚无签到码的活动生成/轮换签到码，默认不轮换已有签到码；
  4. 不创建任何签到记录，也不执行抽奖，方便从 0 状态开始测试。

示例：
    python3 usecase/seed_test_data.py --base-url http://127.0.0.1:8080
    AEMS_ADMIN_PASSWORD=... python3 usecase/seed_test_data.py \
        --base-url https://192.168.1.10:8080 --insecure \
        --public-origin https://192.168.1.10:8080 --output usecase/test-data.local.json
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import ssl
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None  # type: ignore[assignment]

DEFAULT_FIXTURE = Path(__file__).with_name("test-data.json")
SESSION_COOKIE = "__Host-aems_session"
USER_AGENT = "huster-admin-usecase-seed/1"


class SeedError(RuntimeError):
    """可读的脚本错误，不包含口令、Cookie 等敏感信息。"""


class _NoRedirect(HTTPRedirectHandler):
    """不自动跟随重定向：http→https 的 301 会把 POST 变成 GET，应提示用户改 base-url。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise SeedError(
            f"请求被重定向（HTTP {code}）到 {newurl}；请把 --base-url 改成该地址"
            "（若目标是 https 且使用自签证书，请同时加 --insecure 或 --ca-file）"
        )


def _tz(name: str):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    if name in {"Asia/Shanghai", "Asia/Chongqing", "PRC"}:
        return timezone(timedelta(hours=8), name)
    raise SeedError(f"找不到时区 {name}；Windows 下请先安装 tzdata 或使用 Linux/macOS 运行")


def _origin(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise SeedError(f"base-url 必须是 http(s) 地址，例如 https://127.0.0.1:8080，当前：{url!r}")
    return f"{parts.scheme}://{parts.netloc}"


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _data_path(path: str, params: dict[str, Any] | None = None) -> str:
    if not params:
        return path
    clean = {k: v for k, v in params.items() if v is not None}
    return f"{path}?{urlencode(clean)}"


class ApiClient:
    def __init__(self, base_url: str, *, insecure: bool = False, ca_file: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.origin = _origin(self.base_url)
        self.api_root = self.base_url + "/api/v1"
        self.cookie = ""
        self.csrf = ""

        context = None
        if self.base_url.startswith("https://"):
            if insecure:
                context = ssl.create_default_context()
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            elif ca_file:
                context = ssl.create_default_context(cafile=ca_file)
            else:
                context = ssl.create_default_context()
        # 本地/局域网访问不经过系统代理，避免 127.0.0.1 或内网地址被代理拦截。
        handlers: list[Any] = [ProxyHandler({}), _NoRedirect()]
        if context is not None:
            handlers.append(HTTPSHandler(context=context))
        self._opener = build_opener(*handlers)

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        auth: bool = True,
        expect: tuple[int, ...] = (200, 201),
    ) -> tuple[Any, Any]:
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "Origin": self.origin,
            "Referer": self.origin + "/admin",
        }
        if auth:
            if self.cookie:
                headers["Cookie"] = self.cookie
            if self.csrf:
                headers["X-CSRF-Token"] = self.csrf
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")

        request = Request(self.api_root + path, data=data, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=30) as response:
                status = response.status
                raw = response.read()
                response_headers = response.headers
        except HTTPError as exc:
            raw = exc.read()
            text = raw.decode("utf-8", "replace")[:600]
            raise SeedError(f"{method} {path} -> HTTP {exc.code}：{text}") from None
        except URLError as exc:
            reason = getattr(exc, "reason", exc)
            hint = ""
            if "CERTIFICATE_VERIFY_FAILED" in str(reason):
                hint = "（自签证书可加 --insecure，或通过 --ca-file 指定 CA 证书）"
            raise SeedError(f"无法访问 {self.base_url}：{reason}{hint}") from None

        if status not in expect:
            text = raw.decode("utf-8", "replace")[:600]
            raise SeedError(f"{method} {path} -> HTTP {status}（预期 {expect}）：{text}")
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            raise SeedError(f"{method} {path} 返回的不是 JSON：{raw[:200]!r}") from None
        if payload.get("error") is not None:
            raise SeedError(f"{method} {path} -> 业务错误：{payload['error']}")
        return payload.get("data"), response_headers

    def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        expect: tuple[int, ...] = (200, 201),
    ) -> Any:
        data, _ = self._request(method, path, body, expect=expect)
        return data

    def login(self, username: str, password: str) -> dict[str, Any]:
        data, headers = self._request(
            "POST",
            "/auth/login",
            {"username": username, "password": password},
            auth=False,
            expect=(200,),
        )
        cookies = headers.get_all("Set-Cookie") or []
        pair = ""
        for header in cookies:
            for part in header.split(","):
                item = part.strip().split(";", 1)[0]
                if item.startswith(SESSION_COOKIE + "="):
                    pair = item
                    break
            if pair:
                break
        if not pair:
            raise SeedError("登录响应中没有找到会话 Cookie，请确认账号、密码和站点地址")
        if data.get("user", {}).get("must_change_password"):
            raise SeedError("该管理员仍处于首次登录强制改密状态，请先在后台修改密码后再运行本脚本")
        self.cookie = pair
        self.csrf = data["csrf_token"]
        return data["user"]


def list_all(client: ApiClient, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    page = 1
    collected: list[dict[str, Any]] = []
    while True:
        query = dict(params or {})
        query.update({"page": page, "size": 100})
        data = client.call("GET", _data_path(path, query))
        items = data.get("items") or []
        collected.extend(items)
        total = data.get("total", len(collected))
        if not items or len(collected) >= total:
            return collected
        page += 1


def find_by(items: list[dict[str, Any]], field: str, value: Any) -> dict[str, Any] | None:
    for item in items:
        if item.get(field) == value:
            return item
    return None


def ensure_branch(client: ApiClient, branch: dict[str, Any]) -> tuple[int, bool]:
    existing = find_by(list_all(client, "/branches"), "name", branch["name"])
    if existing:
        return int(existing["id"]), False
    created = client.call(
        "POST",
        "/branches",
        {
            "name": branch["name"],
            "contact": branch.get("contact"),
            "remark": branch.get("remark"),
            "enabled": branch.get("enabled", True),
        },
        expect=(201,),
    )
    return int(created["id"]), True


def ensure_member(
    client: ApiClient,
    member: dict[str, Any],
    type_ids: dict[str, int],
    branch_ids: dict[str, int],
) -> tuple[int, bool, list[str]]:
    warnings: list[str] = []
    phone_norm = "+86" + member["phone"]
    existing = find_by(list_all(client, "/members", {"status": "all", "name": member["name"]}), "phone_norm", phone_norm)
    if existing:
        return int(existing["id"]), False, warnings

    type_label = member.get("type_label")
    type_id = type_ids.get(type_label) if type_label else None
    if type_label and type_id is None:
        warnings.append(f"会员类型「{type_label}」不存在，{member['name']} 将不设置类型")
    branch_ids_for_member = [branch_ids[key] for key in member.get("branch_keys", []) if key in branch_ids]
    payload = {
        "name": member["name"],
        "phone": member["phone"],
        "gender": member["gender"],
        "employer": member.get("employer"),
        "major": member.get("major"),
        "graduation_year": member.get("graduation_year"),
        "type_id": type_id,
        "branch_ids": branch_ids_for_member,
        "enabled": member.get("enabled", True),
    }
    created = client.call("POST", "/members", payload, expect=(201,))
    return int(created["id"]), True, warnings


def build_event_payload(event: dict[str, Any]) -> dict[str, Any]:
    tz = _tz(event.get("timezone", "Asia/Shanghai"))
    now = datetime.now(tz).replace(microsecond=0)
    schedule = event.get("schedule", {})
    start = now + timedelta(minutes=int(schedule.get("start_offset_minutes", -30)))
    end = now + timedelta(days=int(schedule.get("end_offset_days", 7)))
    return {
        "name": event["name"],
        "venue": event["venue"],
        "description": event.get("description"),
        "timezone": event.get("timezone", "Asia/Shanghai"),
        "start_at": _iso(start),
        "end_at": _iso(end),
        "checkin_start": _iso(start),
        "checkin_end": _iso(end),
        "allow_walk_in": bool(event.get("allow_walk_in", False)),
    }


def ensure_event(client: ApiClient, event: dict[str, Any], warnings: list[str]) -> tuple[int, bool]:
    existing = find_by(list_all(client, "/events", {"status": "all"}), "name", event["name"])
    if existing is None:
        created = client.call("POST", "/events", build_event_payload(event), expect=(201,))
        event_id = int(created["id"])
        client.call("POST", f"/events/{event_id}/publish", {"reason": "用例演示数据发布"}, expect=(200,))
        return event_id, True

    event_id = int(existing["id"])
    if existing.get("status") == "DRAFT":
        client.call("POST", f"/events/{event_id}/publish", {"reason": "用例演示数据发布"}, expect=(200,))
        warnings.append(f"活动「{event['name']}」原为草稿，已发布")
    detail = client.call("GET", f"/events/{event_id}")
    if detail.get("effective_status") in {"ENDED", "CANCELLED"} or not detail.get("is_checkin_open"):
        warnings.append(
            f"活动「{event['name']}」(id={event_id}) 当前不可签到（effective_status={detail.get('effective_status')}，"
            "is_checkin_open=false）；如需重新体验，请在后台新建/调整活动或重置数据卷后再运行"
        )
    return event_id, False


def ensure_registration(
    client: ApiClient,
    event_id: int,
    member: dict[str, Any],
    warnings: list[str],
) -> tuple[int, bool]:
    phone_norm = "+86" + member["phone"]
    registrations = list_all(client, f"/events/{event_id}/registrations", {"status": "all"})
    existing = find_by(registrations, "phone_norm", phone_norm)
    if existing:
        if existing.get("deleted_at"):
            warnings.append(f"活动 {event_id} 中 {member['name']} 的报名已删除，请先在后台处理后再重跑脚本")
        return int(existing["id"]), False
    # 若同一手机号存在已删除记录，后端唯一约束可能拒绝新建；明确提示而不是静默失败。
    payload = {
        "name": member["name"],
        "phone": member["phone"],
        "major": member.get("major"),
        "graduation_year": member.get("graduation_year"),
        "entry_method": "SELECT",
    }
    try:
        created = client.call("POST", f"/events/{event_id}/registrations", payload, expect=(200, 201))
    except SeedError as exc:
        if "HTTP 409" in str(exc):
            raise SeedError(
                f"活动 {event_id} 添加 {member['name']} 报名冲突（可能该手机号有已删除报名），请先在后台恢复/清理"
            ) from None
        raise
    return int(created["id"]), True


def ensure_checkin_link(client: ApiClient, event_id: int, *, rotate: bool, warnings: list[str]) -> dict[str, Any]:
    tool = client.call("GET", f"/events/{event_id}/checkin-tool")
    if not tool.get("has_token") or not tool.get("public_path"):
        tool = client.call("POST", f"/events/{event_id}/checkin-tool/rotate", expect=(200,))
    elif rotate:
        tool = client.call("POST", f"/events/{event_id}/checkin-tool/rotate", expect=(200,))
        warnings.append(f"活动 {event_id} 的签到码已按要求轮换，旧链接/二维码立即失效")
    return tool


def ensure_lottery_tool(client: ApiClient, event_id: int, tool_fixture: dict[str, Any]) -> tuple[int, bool]:
    existing = find_by(client.call("GET", f"/events/{event_id}/lottery-tools"), "name", tool_fixture["name"])
    if existing:
        return int(existing["id"]), False
    created = client.call(
        "POST",
        f"/events/{event_id}/lottery-tools",
        {"name": tool_fixture["name"], "enabled": tool_fixture.get("enabled", True)},
        expect=(201,),
    )
    return int(created["id"]), True


def ensure_prize(client: ApiClient, tool_id: int, prize: dict[str, Any]) -> tuple[int, bool]:
    existing = find_by(client.call("GET", f"/tools/{tool_id}/prizes"), "name", prize["name"])
    if existing:
        return int(existing["id"]), False
    created = client.call(
        "POST",
        f"/tools/{tool_id}/prizes",
        {
            "name": prize["name"],
            "description": prize.get("description"),
            "quota": int(prize["quota"]),
            "sort_no": int(prize["sort_no"]),
        },
        expect=(201,),
    )
    return int(created["id"]), True


def seed(args: argparse.Namespace) -> dict[str, Any]:
    fixture_path = Path(args.fixture).resolve()
    with fixture_path.open("r", encoding="utf-8") as handle:
        fixture = json.load(handle)

    client = ApiClient(args.base_url, insecure=args.insecure, ca_file=args.ca_file)
    user = client.login(args.admin_username, args.admin_password)
    public_origin = _origin(args.public_origin or client.origin)
    warnings: list[str] = []
    actions: list[str] = []

    # 1) 分会
    branch_ids: dict[str, int] = {}
    for branch in fixture.get("branches", []):
        branch_id, created = ensure_branch(client, branch)
        branch_ids[branch["key"]] = branch_id
        if created:
            actions.append(f"创建分会：{branch['name']} (id={branch_id})")

    # 2) 会员类型与会员
    type_ids: dict[str, int] = {}
    for item in list_all(client, "/member-types"):
        label = item.get("label")
        if label and item.get("enabled", True):
            type_ids.setdefault(label, int(item["id"]))
    member_ids: dict[str, int] = {}
    for member in fixture.get("members", []):
        member_id, created, member_warnings = ensure_member(client, member, type_ids, branch_ids)
        member_ids[member["key"]] = member_id
        warnings.extend(member_warnings)
        if created:
            actions.append(f"创建会员：{member['name']} / {member['phone']} (id={member_id})")

    # 3) 活动、报名、签到码、抽奖工具与奖项
    events_summary: list[dict[str, Any]] = []
    for event in fixture.get("events", []):
        event_id, created = ensure_event(client, event, warnings)
        if created:
            actions.append(f"创建并发布活动：{event['name']} (id={event_id})")

        registration_rows = []
        for member_key in event.get("registration_member_keys", []):
            member = next((m for m in fixture["members"] if m["key"] == member_key), None)
            if member is None:
                raise SeedError(f"活动 {event['name']} 引用了不存在的会员 key：{member_key}")
            reg_id, reg_created = ensure_registration(client, event_id, member, warnings)
            if reg_created:
                actions.append(f"添加报名：{event['name']} ← {member['name']} (registration_id={reg_id})")
            registration_rows.append(
                {
                    "id": reg_id,
                    "name": member["name"],
                    "phone": member["phone"],
                    "major": member.get("major"),
                    "graduation_year": member.get("graduation_year"),
                    "entry_method": "SELECT",
                }
            )

        checkin_tool = ensure_checkin_link(
            client,
            event_id,
            rotate=args.rotate_checkin_token,
            warnings=warnings,
        )
        public_path = checkin_tool.get("public_path") or ""
        checkin_url = public_origin + public_path if public_path else ""

        tools_summary = []
        for tool_fixture in event.get("lottery_tools", []):
            tool_id, tool_created = ensure_lottery_tool(client, event_id, tool_fixture)
            if tool_created:
                actions.append(f"创建抽奖工具：{event['name']} / {tool_fixture['name']} (id={tool_id})")
            prize_rows = []
            for prize in tool_fixture.get("prizes", []):
                prize_id, prize_created = ensure_prize(client, tool_id, prize)
                if prize_created:
                    actions.append(f"创建奖项：{tool_fixture['name']} / {prize['name']} (quota={prize['quota']}, id={prize_id})")
                prize_rows.append(
                    {
                        "id": prize_id,
                        "name": prize["name"],
                        "quota": int(prize["quota"]),
                        "sort_no": int(prize["sort_no"]),
                    }
                )
            tools_summary.append(
                {
                    "id": tool_id,
                    "name": tool_fixture["name"],
                    "enabled": bool(tool_fixture.get("enabled", True)),
                    "screen_url": f"{public_origin}/screen/{tool_id}",
                    "prizes": prize_rows,
                }
            )

        detail = client.call("GET", f"/events/{event_id}")
        events_summary.append(
            {
                "id": event_id,
                "key": event.get("key"),
                "name": event["name"],
                "venue": event["venue"],
                "allow_walk_in": bool(event.get("allow_walk_in", False)),
                "status": detail.get("status"),
                "effective_status": detail.get("effective_status"),
                "checkin_start": detail.get("checkin_start"),
                "checkin_end": detail.get("checkin_end"),
                "is_checkin_open": bool(detail.get("is_checkin_open")),
                "checkin_url": checkin_url,
                "checkin_has_token": bool(checkin_tool.get("has_token")),
                "checkin_token_version": checkin_tool.get("token_version"),
                "registration_total": detail.get("registration_total"),
                "walk_in_total": detail.get("walk_in_total"),
                "valid_checkins": detail.get("valid_checkins"),
                "registrations": registration_rows,
                "lottery_tools": tools_summary,
            }
        )

    summary = {
        "generated_at": _iso(datetime.now(timezone.utc)),
        "base_url": client.base_url,
        "public_origin": public_origin,
        "admin": {"id": user.get("id"), "username": user.get("username"), "role": user.get("role")},
        "fixture": fixture.get("title"),
        "actions": actions,
        "warnings": warnings,
        "members": [
            {
                "id": member_ids.get(m["key"]),
                "name": m["name"],
                "phone": m["phone"],
                "major": m.get("major"),
                "graduation_year": m.get("graduation_year"),
                "type_label": m.get("type_label"),
                "branch_keys": m.get("branch_keys", []),
            }
            for m in fixture.get("members", [])
        ],
        "events": events_summary,
    }
    return summary


def print_human(summary: dict[str, Any]) -> None:
    print(f"数据初始化完成：{summary['public_origin']}")
    print(f"本次新建 {len(summary['actions'])} 项；已是可用状态的项目会自动跳过（幂等）。")
    for event in summary["events"]:
        print("")
        print(f"活动 {event['id']}：{event['name']}")
        print(f"  状态：{event['status']} / {event['effective_status']}；允许现场补录：{'是' if event['allow_walk_in'] else '否'}")
        print(f"  签到窗口：{event['checkin_start']} ~ {event['checkin_end']}；当前可签到：{'是' if event['is_checkin_open'] else '否'}")
        print(f"  当前报名 {event['registration_total']} 条，有效签到 {event['valid_checkins']} 条")
        print(f"  签到链接：{event['checkin_url'] or '（未生成）'}")
        for reg in event["registrations"]:
            print(f"    - {reg['name']} / {reg['phone']} / {reg['major'] or '-'} / {reg['graduation_year'] or '-'}")
        for tool in event["lottery_tools"]:
            prizes = "、".join(f"{p['name']}（名额 {p['quota']}）" for p in tool["prizes"])
            print(f"  抽奖工具 {tool['id']}：{tool['name']}（{'启用' if tool['enabled'] else '停用'}）→ {prizes}")
            print(f"    大屏：{tool['screen_url']}")
    if summary["warnings"]:
        print("")
        print("注意：")
        for warning in summary["warnings"]:
            print(f"  - {warning}")
    if summary["actions"]:
        print("")
        print("本次新建：")
        for action in summary["actions"]:
            print(f"  - {action}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="通过 HTTP API 初始化 huster-admin 签到/抽奖演示数据（幂等）")
    parser.add_argument("--fixture", default=str(DEFAULT_FIXTURE), help="演示数据 JSON 路径（默认 usecase/test-data.json）")
    parser.add_argument("--base-url", default=os.getenv("AEMS_BASE_URL", "http://127.0.0.1:8080"), help="后台/API 所在站点地址")
    parser.add_argument("--public-origin", default=os.getenv("AEMS_PUBLIC_ORIGIN", ""), help="签到链接与大屏链接对外的地址（默认同 base-url）")
    parser.add_argument("--admin-username", default=os.getenv("AEMS_ADMIN_USERNAME", "admin"), help="管理员账号")
    parser.add_argument("--admin-password", default=os.getenv("AEMS_ADMIN_PASSWORD", ""), help="管理员密码（默认读取 AEMS_ADMIN_PASSWORD；未设置时交互输入）")
    parser.add_argument("--ca-file", default=os.getenv("AEMS_CA_FILE", ""), help="HTTPS 自建 CA 证书路径（可选）")
    parser.add_argument("--insecure", action="store_true", help="跳过 HTTPS 证书校验（仅用于本地自签证书测试）")
    parser.add_argument("--rotate-checkin-token", action="store_true", help="强制轮换每个活动的签到码（会让旧二维码/链接立即失效）")
    parser.add_argument("--output", default="", help="把汇总 JSON 写入此路径（建议使用被 .gitignore 忽略的 *.local.json）")
    args = parser.parse_args(argv)
    if not args.admin_password:
        if not sys.stdin.isatty():
            raise SeedError("未提供管理员密码：请设置 AEMS_ADMIN_PASSWORD 或传入 --admin-password")
        args.admin_password = getpass.getpass("管理员密码: ")
    if not args.admin_password:
        raise SeedError("管理员密码不能为空")
    if args.ca_file and not Path(args.ca_file).is_file():
        raise SeedError(f"--ca-file 不存在：{args.ca_file}")
    return args


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        summary = seed(args)
        print_human(summary)
        if args.output:
            output_path = Path(args.output).resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("")
            print(f"汇总 JSON 已写入：{output_path}")
        return 0
    except SeedError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
