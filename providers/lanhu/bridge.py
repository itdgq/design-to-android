#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lanhu design bridge: shared data core for Codex MCP and WebCodex Native Plugin.

Python standard library only. Tested with the macOS system Python 3.9 runtime.
The Lanhu endpoints are unofficial/reverse-engineered and may change.
"""

from __future__ import annotations

import argparse
import base64
import contextvars
import hashlib
import itertools
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
import warnings
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from uuid import uuid4

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
import design_config

_ACTIVE_LANHU_ACCOUNT = contextvars.ContextVar("active_lanhu_account", default=None)
_MCP_CLIENT_CAPABILITIES = contextvars.ContextVar("mcp_client_capabilities", default={})
_MCP_PROTOCOL_VERSION = contextvars.ContextVar("mcp_protocol_version", default=None)
_MCP_TRANSPORT = contextvars.ContextVar("mcp_transport", default=None)
_MCP_ELICITATION_SEQUENCE = itertools.count(1)
VERSION = "1.5.1"
_NORMAL_WORKFLOW = 'The normal $design workflow opens the tool-owned macOS window with python3 -B scripts/design_form.py --session-id <current-session-id> and waits for its structured result. Do not collect inputs in chat or request a second confirmation message. Before accepted and inputs_confirmed=true, do not access Lanhu or Android source, create output directories or export assets. Cancel, close, timeout or unavailable stops the task. Do not change global permissions. A blank page name means the verified group, never the whole project. Every remote call requires the current task_session_id and matching account_id; both transports enforce confirmed-session and account/design/project checks. design_collect_task_inputs is compatibility-only and must not be called by the normal workflow. Use lanhu_get_screens to verify group membership and the optional page before implementation. Require an existing readable local requirements_path (PDF, Word, Markdown or TXT), not a URL. Read the complete local document after confirmation. Nonempty board_name implements only that board plus minimal cross-page navigation; blank board_name develops the verified group incrementally, auditing actual source and skipping completed work. Preserve scope snapshots and page progress. All projects use Android 375x812 dp, PNG, xxhdpi (3x), no PNG compression or quantization, then optional WebP at the confirmed quality. Preserve source units and use explicit android_dp values once. Never invent replacement images.'
BASE_URL = "https://lanhuapp.com"
LANHU_URL_HOSTS = ("lanhuapp.com", "lanhu.com")
API_HOSTS = ("lanhuapp.com",)
PUBLIC_HOSTS = ("lanhuapp.com", "lanhu.com", "aliyuncs.com", "alicdn.com")
MAX_FRAME_BYTES = 1024 * 1024
MAX_PLUGIN_OUTPUT_BYTES = 128 * 1024
MAX_MCP_OUTPUT_BYTES = 512 * 1024
MAX_PAGE_SIZE = 50
MAX_EXPORT_COUNT = 30
MAX_ASSET_BYTES = 25 * 1024 * 1024
MAX_EXPORT_BYTES = 150 * 1024 * 1024
ANDROID_EXPORT_PROFILE = {
    "platform": "Android", "reference_viewport_dp": {"width": 375, "height": 812},
    "format": "png", "density": "xxhdpi", "density_scale": 3,
    "png_compression": "none", "palette_quantization": False,
}



class BridgeError(Exception):
    def __init__(self, message, code="lanhu_error"):
        super().__init__(message)
        self.code = code


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_suffixes):
        self.allowed_suffixes = allowed_suffixes

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _assert_allowed_url(newurl, self.allowed_suffixes)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _assert_allowed_url(url, suffixes):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise BridgeError("蓝湖返回了不安全的资源地址，已阻止请求。", "unsafe_url")
    host = parsed.hostname.lower().rstrip(".")
    if not any(host == suffix or host.endswith("." + suffix) for suffix in suffixes):
        raise BridgeError("蓝湖资源地址的域名不在允许列表中，已阻止请求。", "unsafe_url")
    if parsed.port not in (None, 443):
        raise BridgeError("蓝湖资源地址使用了非标准 HTTPS 端口，已阻止请求。", "unsafe_url")
    return parsed


def _read_cookie():
    account_id = _ACTIVE_LANHU_ACCOUNT.get()
    try:
        path = design_config.lanhu_cookie_path(account_id)
    except ValueError as exc:
        raise BridgeError(str(exc), "auth_required")
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise BridgeError(
            "尚未配置所选蓝湖账号的登录凭据。请在本机运行 providers/lanhu/import_cookie.py 导入账号 Cookie；不要把 Cookie 发到聊天中。",
            "auth_required",
        )
    except OSError:
        raise BridgeError("无法读取本机蓝湖凭据文件，请检查文件权限。", "auth_file_error")
    cookies = {}
    for part in raw.split(";"):
        part = part.strip()
        if "=" in part:
            key, _, value = part.partition("=")
            cookies[key.strip()] = value.strip()
    if not cookies.get("session") or not cookies.get("user_token"):
        raise BridgeError(
            "所选蓝湖账号的凭据文件缺少 session 或 user_token。请重新登录该账号并重新导入 Cookie。",
            "auth_required",
        )
    return cookies

def _open_request(request, timeout, allowed_suffixes):
    opener = urllib.request.build_opener(_SafeRedirectHandler(allowed_suffixes))
    try:
        return opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise BridgeError(
                "蓝湖拒绝了请求。请确认登录状态，以及当前账号是否有权查看该设计稿或导出切图。",
                "permission_denied",
            )
        if exc.code == 404:
            raise BridgeError("蓝湖未找到指定设计稿或资源，可能链接或版本已失效。", "not_found")
        raise BridgeError("蓝湖请求失败（HTTP %s）。" % exc.code, "network_error")
    except urllib.error.URLError:
        raise BridgeError("无法连接蓝湖，请检查本机网络或代理/VPN 状态。", "network_error")
    except TimeoutError:
        raise BridgeError("蓝湖请求超时，请检查网络后重试。", "network_timeout")


def _api_request(method, path, params=None, body=None):
    cookies = _read_cookie()
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/155.0 Safari/537.36",
        "Referer": BASE_URL + "/web/",
        "Origin": BASE_URL,
        "Accept": "application/json, text/plain, */*",
        "Cookie": "; ".join("%s=%s" % item for item in cookies.items()),
    }
    token = cookies.get("user_token")
    if token:
        basic = base64.b64encode((token + ":").encode("utf-8")).decode("ascii")
        headers["Authorization"] = "Basic " + basic
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    response = _open_request(request, 30, API_HOSTS)
    with response:
        raw = response.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise BridgeError("蓝湖 API 返回的数据过大，已停止处理。", "response_too_large")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        text_head = raw[:256].lstrip().lower()
        if text_head.startswith(b"<!doctype html") or text_head.startswith(b"<html"):
            raise BridgeError("蓝湖返回了登录页面，当前 Cookie 已失效，请重新登录。", "auth_required")
        raise BridgeError("蓝湖 API 返回了无法识别的数据格式。", "invalid_response")
    if isinstance(result, dict) and "code" in result:
        code = result.get("code")
        if code in (0, "0", "00000"):
            if "result" in result:
                return result.get("result")
            return result.get("data")
        if code in (5, "5", 30001, "30001"):
            raise BridgeError("蓝湖登录状态已失效，请重新登录并导入 Cookie。", "auth_required")
        if code in (403, "403", 401, "401"):
            raise BridgeError("当前蓝湖账号无权访问该数据，请联系项目管理员确认权限。", "permission_denied")
        raise BridgeError("蓝湖 API 返回业务错误（code=%s）。" % str(code)[:32], "api_error")
    return result


def _public_json(url):
    _assert_allowed_url(url, PUBLIC_HOSTS)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 LanhuDesignBridge/1.0",
            "Accept": "application/json, */*",
        },
    )
    response = _open_request(request, 30, PUBLIC_HOSTS)
    with response:
        raw = response.read(32 * 1024 * 1024 + 1)
    if len(raw) > 32 * 1024 * 1024:
        raise BridgeError("蓝湖图层数据超过 32 MiB 安全上限。", "response_too_large")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise BridgeError("蓝湖图层 JSON 无法解析。", "invalid_design_data")
    if not isinstance(data, dict):
        raise BridgeError("蓝湖图层数据结构不是 JSON 对象。", "invalid_design_data")
    return data


def parse_lanhu_url(raw_url):
    raw_url = (raw_url or "").strip().replace("&amp;", "&")
    if not raw_url:
        raise BridgeError("蓝湖链接不能为空。", "invalid_url")
    if "://" not in raw_url and "=" in raw_url and "?" not in raw_url:
        raw_url = "?" + raw_url
    parsed = urllib.parse.urlsplit(raw_url if "://" in raw_url else BASE_URL + "/" + raw_url.lstrip("/"))
    if parsed.scheme or parsed.netloc:
        try:
            port = parsed.port
        except ValueError:
            raise BridgeError("蓝湖链接格式无效。", "invalid_url")
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or port not in (None, 443):
            raise BridgeError("蓝湖链接必须使用安全的 HTTPS 地址。", "invalid_url")
        host = parsed.hostname.lower().rstrip(".")
        if not any(host == suffix or host.endswith("." + suffix) for suffix in LANHU_URL_HOSTS):
            raise BridgeError("当前仅支持蓝湖设计稿链接。", "unsupported_provider")
    query_parts = [parsed.query]
    fragment = parsed.fragment or ""
    if "?" in fragment:
        _, fragment_query = fragment.split("?", 1)
        query_parts.append(fragment_query)
    query = "&".join(part for part in query_parts if part)
    params = urllib.parse.parse_qs(query, keep_blank_values=True)

    def first(*names):
        for name in names:
            values = params.get(name)
            if values:
                return values[-1]
        return None

    team_id = first("tid", "team_id", "teamId")
    project_id = first("pid", "project_id")
    image_id = first("image_id")
    doc_id = first("docId", "doc_id")
    route = (parsed.path + "/" + fragment.split("?", 1)[0]).lower()
    if doc_id or "product" in route:
        url_type = "product_doc"
    elif image_id or "detaildetach" in route:
        url_type = "screen_detail"
    elif project_id or "stage" in route:
        url_type = "stage_project"
    else:
        url_type = "unknown"
    if not project_id:
        raise BridgeError("链接中没有识别到蓝湖项目 ID（pid）。请提供项目 stage 或画板详情链接。", "invalid_url")
    return {
        "url_type": url_type,
        "project_id": str(project_id),
        "team_id": str(team_id) if team_id else None,
        "image_id": str(image_id) if image_id else None,
        "doc_id": str(doc_id) if doc_id else None,
    }


def _team_list():
    result = _api_request("GET", "/api/account/user_teams")
    if not result:
        return []
    teams = result if isinstance(result, list) else result.get("teams", []) if isinstance(result, dict) else []
    output = []
    for team in teams:
        if not isinstance(team, dict):
            continue
        role = team.get("role")
        if isinstance(role, dict):
            role = role.get("display")
        output.append({
            "id": str(team.get("team_id") or team.get("id") or ""),
            "name": team.get("team_name") or team.get("name") or "",
            "role": str(role) if role else None,
        })
    return output


def _get_screens(parsed):
    params = {"project_id": parsed["project_id"]}
    if parsed.get("team_id"):
        params["team_id"] = parsed["team_id"]
    result = _api_request("GET", "/api/project/images", params=params)
    if not isinstance(result, dict) or not isinstance(result.get("images"), list) or result.get("has_next"):
        raise BridgeError("画板列表不完整或格式变化，无法确定开发范围。", "incomplete_scope")
    output = []
    for image in result["images"]:
        if not isinstance(image, dict) or not image.get("id"):
            raise BridgeError("画板缺少来源标识，无法确定开发范围。", "invalid_response")
        output.append({
            "id": str(image["id"]),
            "name": image.get("name") or "",
            "width_px": _number(image.get("width")),
            "height_px": _number(image.get("height")),
            "thumbnail_available": bool(image.get("url")),
            "update_time": image.get("update_time"),
            "last_version_num": image.get("last_version_num"),
        })
    return output


def _get_screen_catalog(parsed):
    screens = _get_screens(parsed)
    # 蓝湖网页 designCheckPageImageGroup 使用的真实只读接口。
    result = _api_request("GET", "/api/project/project_sectors", params={"project_id": parsed["project_id"]})
    if not isinstance(result, dict) or not isinstance(result.get("sectors"), list) or result.get("has_next"):
        raise BridgeError("无法取得完整蓝湖分组结构。", "group_membership_unverified")
    groups = []
    for sector in result["sectors"]:
        if not isinstance(sector, dict) or not sector.get("id") or not isinstance(sector.get("images"), list):
            raise BridgeError("蓝湖分组结构发生变化，无法验证页面归属。", "group_membership_unverified")
        if any(not isinstance(value, str) or not value for value in sector["images"]):
            raise BridgeError("蓝湖分组画板标识无效。", "group_membership_unverified")
        groups.append({"id": str(sector["id"]), "name": sector.get("name") or "",
                       "parent_id": str(sector.get("parent_id") or ""),
                       "order": sector.get("order"), "image_ids": sector["images"]})
    by_group = {item["id"]: item for item in groups}
    by_screen = {item["id"]: item for item in screens}
    if len(by_group) != len(groups) or len(by_screen) != len(screens):
        raise BridgeError("蓝湖返回重复标识，无法确定页面范围。", "invalid_response")
    for group in groups:
        chain, current = [], group
        while current:
            if current["id"] in chain:
                raise BridgeError("蓝湖分组父子关系存在循环。", "invalid_response")
            chain.insert(0, current["id"])
            parent = current["parent_id"]
            if parent and parent not in by_group:
                raise BridgeError("蓝湖分组缺少父级数据。", "incomplete_scope")
            current = by_group.get(parent)
        group["path_ids"] = chain
        group["path"] = [by_group[value]["name"] for value in chain]
        if any(value not in by_screen for value in group["image_ids"]):
            raise BridgeError("分组中有画板未返回，停止不完整范围开发。", "incomplete_scope")
    for screen in screens:
        memberships = [group for group in groups if screen["id"] in group["image_ids"]]
        screen["group_ids"] = [group["id"] for group in memberships]
        screen["group_paths"] = [group["path"] for group in memberships]
    return screens, groups


def _select_task_scope(parsed, session):
    screens, groups = _get_screen_catalog(parsed)
    matches = [group for group in groups if group["name"] == session.get("group_name")]
    if len(matches) != 1:
        raise BridgeError("分组名称不存在或重名，请核对并选择唯一分组。", "ambiguous_group")
    group = matches[0]
    member_ids = set(value for item in groups if group["id"] in item["path_ids"] for value in item["image_ids"])
    members = [screen for screen in screens if screen["id"] in member_ids]
    selected = members
    if session.get("board_name"):
        selected = [screen for screen in members if screen["name"] == session["board_name"]]
        if len(selected) != 1:
            raise BridgeError("指定分组内页面名称不存在或重名，请核对准确画板。", "ambiguous_board")
    return {"project_id": parsed["project_id"], "group_id": group["id"], "group_name": group["name"],
            "group_path": group["path"], "scope": "board" if session.get("board_name") else "group",
            "groups": [item for item in groups if group["id"] in item["path_ids"]],
            "screens": selected, "group_screens": members}


def _require_image_in_scope(arguments, session):
    snapshot = session.get("scope_snapshot")
    if not isinstance(snapshot, dict):
        raise BridgeError("请先读取并核实当前分组页面清单。", "scope_required")
    image_id = arguments.get("image_id") or parse_lanhu_url(arguments.get("url")).get("image_id")
    if image_id not in {item["id"] for item in snapshot["screens"]}:
        raise BridgeError("该画板不在已确认开发范围内；其他页面只允许必要的导航衔接。", "image_outside_scope")
    current = _select_task_scope(parse_lanhu_url(arguments.get("url")), session)
    if current != snapshot:
        raise BridgeError("分组或画板版本已变化，请重新读取页面清单核对变化后再继续。", "scope_changed")
    # 完成记录仅提供保护提示；是否完成仍须按需求检查实际源码与交互。
    return image_id


def _fetch_design(url, image_id):
    parsed = parse_lanhu_url(url)
    image_id = str(image_id or parsed.get("image_id") or "")
    if not image_id:
        raise BridgeError(
            "当前链接是项目画板列表页。请先调用 lanhu_get_screens，选择目标画板的 image_id 后再读取标注或切图。",
            "image_id_required",
        )
    params = {
        "image_id": image_id,
        "project_id": parsed["project_id"],
        "dds_status": 1,
    }
    if parsed.get("team_id"):
        params["team_id"] = parsed["team_id"]
    info = _api_request("GET", "/api/project/image", params=params)
    if not isinstance(info, dict):
        raise BridgeError("蓝湖没有返回目标画板信息。", "not_found")
    versions = info.get("versions") or []
    latest_id = info.get("latest_version")
    version = next((item for item in versions if item.get("id") == latest_id), None)
    if version is None and versions:
        version = versions[0]
    json_url = (version or {}).get("json_url")
    if not json_url:
        raise BridgeError("目标画板没有可读取的图层 JSON，可能是纯图片或当前账号无标注读取权限。", "annotations_unavailable")
    return parsed, image_id, info, version or {}, urllib.parse.urljoin(BASE_URL, json_url)


def _number(value):
    try:
        if value is None or value == "":
            return None
        result = float(value)
        if not math.isfinite(result):
            return None
        return int(result) if result.is_integer() else result
    except (TypeError, ValueError, OverflowError):
        return None


def _opacity(value, default=1.0):
    number = _number(value)
    if number is None:
        return default
    if number > 1:
        number = number / 100.0
    return max(0.0, min(1.0, number))


def _color_string(value):
    value = str(value or "").strip()
    if not value:
        return None
    if value.lower() == "transparent":
        return {"hex": "#00000000", "rgba": "rgba(0,0,0,0)", "alpha": 0.0}
    match = re.match(
        r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*[,/]\s*([\d.]+))?\s*\)",
        value,
        re.IGNORECASE,
    )
    if match:
        r, g, b = [int(round(float(match.group(i)))) for i in (1, 2, 3)]
        alpha = float(match.group(4)) if match.group(4) else 1.0
        if alpha > 1 and alpha <= 100:
            alpha /= 100.0
        return _color_result(r, g, b, alpha)
    raw = value.lstrip("#")
    try:
        if len(raw) == 3:
            r, g, b = [int(ch * 2, 16) for ch in raw]
            alpha = 1.0
        elif len(raw) == 4:
            r, g, b, a = [int(ch * 2, 16) for ch in raw]
            alpha = a / 255.0
        elif len(raw) == 6:
            r, g, b = [int(raw[i:i + 2], 16) for i in (0, 2, 4)]
            alpha = 1.0
        elif len(raw) == 8:
            r, g, b = [int(raw[i:i + 2], 16) for i in (0, 2, 4)]
            alpha = int(raw[6:8], 16) / 255.0
        else:
            return None
        return _color_result(r, g, b, alpha)
    except ValueError:
        return None


def _color_result(r, g, b, alpha=1.0, name=None):
    r = max(0, min(255, int(r)))
    g = max(0, min(255, int(g)))
    b = max(0, min(255, int(b)))
    alpha = max(0.0, min(1.0, float(alpha)))
    a = int(round(alpha * 255))
    hex_value = "#%02X%02X%02X" % (r, g, b)
    if alpha < 1.0:
        hex_value += "%02X" % a
    result = {
        "hex": hex_value,
        "rgba": "rgba(%d,%d,%d,%s)" % (r, g, b, ("%.3f" % alpha).rstrip("0").rstrip(".")),
        "alpha": round(alpha, 4),
    }
    if name:
        result["name"] = str(name)
    return result


def _parse_color(raw):
    if not raw:
        return None
    if isinstance(raw, str):
        return _color_string(raw)
    if not isinstance(raw, dict):
        return None
    name = raw.get("swatchName") or raw.get("name")
    nested = raw.get("color")
    if isinstance(nested, (dict, str)):
        parsed = _parse_color(nested)
        if parsed:
            if name and not parsed.get("name"):
                parsed["name"] = str(name)
            return parsed
    for key in ("value", "hex"):
        if isinstance(raw.get(key), str):
            parsed = _color_string(raw.get(key))
            if parsed:
                if name:
                    parsed["name"] = str(name)
                return parsed
    if all(key in raw for key in ("r", "g", "b")):
        r, g, b = [_number(raw.get(key)) for key in ("r", "g", "b")]
        if None in (r, g, b):
            return None
        alpha = _number(raw.get("a", raw.get("alpha", raw.get("opacity", 1.0))))
        if alpha is None:
            alpha = 1.0
        is_unit_float = (
            r <= 1 and g <= 1 and b <= 1
            and (
                any(0 < v < 1 for v in (r, g, b))
                or (r == 1 and g == 1 and b == 1 and raw.get("type") != "rgb")
            )
        )
        if raw.get("type") == "percentage" or is_unit_float:
            r, g, b = [int(round(v * 255)) for v in (r, g, b)]
        if alpha > 1 and alpha <= 100:
            alpha /= 100.0
        return _color_result(r, g, b, alpha, name)
    return None


def _font_weight(value, family=""):
    raw = str(value or "").strip().lower()
    known = {
        "thin": "100", "light": "300", "regular": "400", "normal": "400",
        "medium": "500", "semibold": "600", "semi-bold": "600",
        "demibold": "600", "bold": "700", "extrabold": "800",
        "ultrabold": "800", "black": "900", "heavy": "900",
    }
    if raw in known:
        return known[raw]
    if raw.isdigit() and int(raw) > 0:
        return raw
    family = str(family or "").lower()
    for key, result in (
        ("heavy", "900"), ("black", "900"), ("extrabold", "800"),
        ("ultrabold", "800"), ("bold", "700"), ("粗体", "700"),
        ("semibold", "600"), ("demibold", "600"), ("medium", "500"),
        ("regular", "400"), ("normal", "400"), ("light", "300"), ("thin", "100"),
    ):
        if key in family:
            return result
    return "400"


def _utf16_slice(text, start, length):
    try:
        raw = text.encode("utf-16-le")
        return raw[int(start) * 2:(int(start) + int(length)) * 2].decode("utf-16-le", "ignore")
    except (ValueError, TypeError, UnicodeError):
        return ""


def _text_align(value):
    mapping = {
        0: "left", 1: "right", 2: "center", 3: "justify",
        "LEFT": "left", "CENTER": "center", "RIGHT": "right", "JUSTIFIED": "justify",
        "left": "left", "center": "center", "right": "right", "justify": "justify",
    }
    if value is None:
        return None
    return mapping.get(value, mapping.get(str(value).upper(), str(value)))


def _parse_text(raw, artboard_format, fills_raw):
    if artboard_format:
        text_raw = raw.get("text")
        if isinstance(text_raw, dict):
            styles = text_raw.get("styles") or []
            base_style = styles[0] if styles else text_raw.get("style") or raw.get("style") or {}
            characters = raw.get("characters") or text_raw.get("value") or ""
        else:
            styles = []
            base_style = raw.get("style") or {}
            characters = raw.get("characters") or (text_raw if isinstance(text_raw, str) else "")
        font_info = base_style.get("font") if isinstance(base_style.get("font"), dict) else base_style
        family = (
            font_info.get("name") or font_info.get("family") or font_info.get("fontFamily")
            or font_info.get("postScriptName") or (raw.get("style") or {}).get("fontFamily")
        )
        size = _number(font_info.get("size") or font_info.get("fontSize") or (raw.get("style") or {}).get("fontSize"))
        weight = _font_weight(
            font_info.get("fontWeight") or font_info.get("weight") or font_info.get("type"),
            family,
        )
        line = font_info.get("lineHeight") or font_info.get("lineHeightPx") or (raw.get("style") or {}).get("lineHeight")
        if isinstance(line, dict):
            line = line.get("value")
        letter = font_info.get("letterSpacing") or (raw.get("style") or {}).get("letterSpacing")
        if isinstance(letter, dict):
            letter = letter.get("value")
        align = next((value for value in (
            font_info.get("align"), font_info.get("textAlignHorizontal"),
            font_info.get("textAlign"), (raw.get("style") or {}).get("textAlignHorizontal"),
        ) if value is not None), None)
        color = _parse_color(
            base_style.get("color")
            or (text_raw.get("style", {}).get("color") if isinstance(text_raw, dict) else None)
            or (raw.get("style") or {}).get("color")
        )
    else:
        font_raw = raw.get("font")
        if not isinstance(font_raw, dict):
            return None
        styles = font_raw.get("styles") or []
        base_style = styles[0] if styles else {}
        characters = (
            "".join(str(item.get("content") or "") for item in styles if isinstance(item, dict))
            or font_raw.get("content") or raw.get("text") or raw.get("name") or ""
        )
        family = (
            base_style.get("font") or base_style.get("displayName")
            or font_raw.get("font") or font_raw.get("displayName")
        )
        size = _number(base_style.get("size") or font_raw.get("size"))
        weight = _font_weight(base_style.get("fontWeight") or font_raw.get("fontWeight"), family)
        line = _number(
            base_style.get("minimumLineHeight") or base_style.get("line")
            or font_raw.get("line") or font_raw.get("lineHeight")
        )
        letter = _number(base_style.get("kern") or font_raw.get("kerning") or raw.get("characterSpacing"))
        align = next((value for value in (
            font_raw.get("align"), base_style.get("alignment"), font_raw.get("textAlignment"),
        ) if value is not None), None)
        color = _parse_color(base_style.get("color")) or _parse_color(font_raw.get("color"))

    if not color and fills_raw:
        first_fill = fills_raw[0]
        if isinstance(first_fill, dict):
            color = _parse_color(first_fill.get("color") or first_fill)
    spans = []
    for item in styles:
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or item.get("value") or "")
        if not content and characters:
            start = item.get("location", item.get("start"))
            length = item.get("length", item.get("len"))
            if start is not None and length is not None:
                content = _utf16_slice(characters, start, length)
        span_font = item.get("font") if isinstance(item.get("font"), dict) else item
        span_family = span_font.get("name") or span_font.get("family") or span_font.get("font") or family
        span_color = _parse_color(item.get("color")) or color
        spans.append({
            "text": content,
            "font_family": span_family,
            "font_weight": _font_weight(span_font.get("fontWeight") or span_font.get("weight"), span_family),
            "font_size_px": _number(span_font.get("size") or span_font.get("fontSize")) or size,
            "color": span_color,
        })
    return {
        "content": str(characters or ""),
        "font_family": family,
        "font_weight": weight,
        "font_size_px": size,
        "line_height_px": _number(line),
        "letter_spacing_px": _number(letter),
        "text_align": _text_align(align),
        "color": color,
        "spans": spans,
    }


def _parse_fills(fills_raw):
    fills = []
    for item in fills_raw or []:
        if not isinstance(item, dict) or item.get("visible") is False or item.get("isEnabled") is False:
            continue
        fill_type = str(item.get("type") or "color").lower()
        opacity = _opacity(item.get("opacity"), 1.0)
        if "gradient" in fill_type or "gradient" in item or "gradientStops" in item:
            gradient = item.get("gradient") or item
            stops = []
            for stop in gradient.get("colorStops") or gradient.get("gradientStops") or []:
                if isinstance(stop, dict):
                    stops.append({
                        "position": _number(stop.get("position")),
                        "color": _parse_color(stop.get("color")),
                    })
            fills.append({
                "type": "gradient",
                "gradient_type": str(gradient.get("type") or "linear"),
                "angle": None,
                "stops": stops,
                "opacity": opacity,
            })
        else:
            fills.append({
                "type": "solid",
                "color": _parse_color(item.get("color") or item),
                "opacity": opacity,
            })
    return fills


def _parse_borders(raw, style):
    values = style.get("borders") or raw.get("borders") or style.get("strokes") or raw.get("strokes") or []
    result = []
    for item in values:
        if not isinstance(item, dict) or item.get("visible") is False or item.get("isEnabled") is False:
            continue
        result.append({
            "width_px": _number(item.get("width") or item.get("thickness") or item.get("strokeWeight")) or 0,
            "color": _parse_color(item.get("color") or item),
            "style": item.get("style") or "solid",
            "position": item.get("lineAlignment") or item.get("position") or item.get("strokeAlign") or "inside",
        })
    return result


def _parse_shadows(raw, style):
    values = style.get("shadows") or raw.get("shadows") or style.get("effects") or raw.get("effects") or []
    result = []
    for item in values:
        if not isinstance(item, dict) or item.get("visible") is False or item.get("isEnabled") is False:
            continue
        offset = item.get("offset") or {}
        kind = str(item.get("type") or "").upper()
        result.append({
            "offset_x_px": _number(item.get("offsetX") or item.get("x") or offset.get("x")) or 0,
            "offset_y_px": _number(item.get("offsetY") or item.get("y") or offset.get("y")) or 0,
            "blur_px": _number(item.get("blurRadius") or item.get("blur") or item.get("radius")) or 0,
            "spread_px": _number(item.get("spread") or item.get("spreadRadius")) or 0,
            "color": _parse_color(item.get("color")),
            "inner": bool(item.get("inner", False) or "INNER" in kind),
        })
    return result


def _parse_radius(raw, style, artboard_format):
    radius = raw.get("radius") or raw.get("radiuses") or raw.get("borderRadius") or raw.get("cornerRadius")
    if artboard_format:
        radius = radius or style.get("cornerRadius")
        radii = raw.get("rectangleCornerRadii") or style.get("rectangleCornerRadii")
        if isinstance(radius, dict):
            radii = [
                _number(radius.get("topLeft")) or 0,
                _number(radius.get("topRight")) or 0,
                _number(radius.get("bottomRight")) or 0,
                _number(radius.get("bottomLeft")) or 0,
            ]
        elif isinstance(radius, list):
            radii = [_number(v) or 0 for v in radius]
    else:
        radii = radius if isinstance(radius, list) else None
    if radii and len(radii) == 4:
        radii = [_number(v) or 0 for v in radii]
        if len(set(radii)) > 1:
            return max(radii), radii
        return radii[0], None
    if isinstance(radius, (int, float, str)):
        value = _number(radius)
        if value is not None:
            return value, None
    if not artboard_format:
        points = [p.get("cornerRadius") for p in (raw.get("points") or []) if isinstance(p, dict) and p.get("cornerRadius")]
        if len(points) == 4:
            values = [_number(v) or 0 for v in points]
            if len(set(values)) > 1:
                return max(values), values
            return values[0], None
        if points:
            return max(_number(v) or 0 for v in points), None
    return None, None


def _parse_layer(raw, artboard_format=False):
    style = raw.get("style") or {} if artboard_format else {}
    frame = (raw.get("frame") or raw.get("realFrame") or {}) if artboard_format else {}
    bounds = {
        "x": _number(frame.get("left") if artboard_format else raw.get("left")) or 0,
        "y": _number(frame.get("top") if artboard_format else raw.get("top")) or 0,
        "width": _number(frame.get("width") if artboard_format else raw.get("width")) or 0,
        "height": _number(frame.get("height") if artboard_format else raw.get("height")) or 0,
    }
    opacity_raw = style.get("opacity", raw.get("opacity", 1.0 if artboard_format else 100))
    if artboard_format:
        opacity = _opacity(opacity_raw, 1.0)
    else:
        sketch_opacity = _number(opacity_raw)
        opacity = max(0.0, min(1.0, (sketch_opacity if sketch_opacity is not None else 100.0) / 100.0))
    visible = raw.get("visible", raw.get("isVisible", True))
    fills_raw = style.get("fills") or raw.get("fills") or []
    fills = _parse_fills(fills_raw)
    radius, radii = _parse_radius(raw, style, artboard_format)
    layer = {
        "id": str(raw.get("id") or ""),
        "name": str(raw.get("name") or ""),
        "type": str(raw.get("type") or "unknown"),
        "visible": bool(visible),
        "opacity": opacity,
        "bounds_px": bounds,
        "border_radius_px": radius,
        "border_radii_px": radii,
        "fills": fills,
        "borders": _parse_borders(raw, style),
        "shadows": _parse_shadows(raw, style),
        "rotation_deg": _number(raw.get("rotation") or style.get("rotation")),
        "exportable": bool(raw.get("exportable")),
    }
    if artboard_format:
        text_raw = raw.get("text")
        has_text = bool(raw.get("characters") or isinstance(text_raw, (dict, str)))
    else:
        has_text = isinstance(raw.get("font"), dict)
    if has_text:
        text = _parse_text(raw, artboard_format, fills_raw)
        if text:
            layer["text"] = text
    return layer


def _flatten_sketch(nodes):
    by_id = {}
    raw_by_id = {}
    order = {}
    for index, raw in enumerate(nodes or []):
        if not isinstance(raw, dict):
            continue
        layer_id = str(raw.get("id") or ("layer_%d" % index))
        layer = _parse_layer(raw, False)
        layer["id"] = layer_id
        by_id[layer_id] = layer
        raw_by_id[layer_id] = raw
        order[layer_id] = _number(raw.get("index")) if _number(raw.get("index")) is not None else index
    children = {}
    roots = []
    for layer_id, raw in raw_by_id.items():
        parent_id = str(raw.get("parentID") or "")
        if parent_id and parent_id in by_id:
            children.setdefault(parent_id, []).append(layer_id)
        else:
            roots.append(layer_id)
    for parent_id in children:
        children[parent_id].sort(key=lambda item: order.get(item, 0))
    roots.sort(key=lambda item: order.get(item, 0))
    output = []

    def walk(layer_id, parent_id, parent_path):
        layer = by_id[layer_id]
        path = parent_path + "/" + (layer["name"] or layer_id) if parent_path else (layer["name"] or layer_id)
        layer["parent_id"] = parent_id
        layer["layer_path"] = path
        layer["index"] = order.get(layer_id, 0)
        output.append(layer)
        for child_id in children.get(layer_id, []):
            walk(child_id, layer_id, path)

    for root_id in roots:
        walk(root_id, None, "")
    return output


# Lanhu's design JSON can return an artboard tree as an alternate response shape.
def _flatten_artboard(root):
    output = []

    def walk(raw, parent_id, parent_path, index):
        if not isinstance(raw, dict):
            return
        layer = _parse_layer(raw, True)
        layer_id = str(layer.get("id") or ("artboard_%d" % index))
        layer["id"] = layer_id
        path = parent_path + "/" + (layer["name"] or layer_id) if parent_path else (layer["name"] or layer_id)
        layer["parent_id"] = parent_id
        layer["layer_path"] = path
        layer["index"] = index
        output.append(layer)
        children = raw.get("layers") or raw.get("children") or []
        for child_index, child in enumerate(children):
            walk(child, layer_id, path, child_index)

    walk(root or {}, None, "", 0)
    return output


def _android_canvas_profile(width, height):
    width, height = _number(width), _number(height)
    if not width or width <= 0 or not height or height <= 0:
        raise BridgeError("缺少有效源画板尺寸，无法换算 Android 标注。", "android_canvas_unavailable")
    factor = 375.0 / width
    return {**ANDROID_EXPORT_PROFILE, "source_canvas_px": {"width": width, "height": height},
            "dp_per_source_px": factor, "logical_canvas_dp": {"width": 375, "height": height * factor},
            "conversion_basis": "用户统一指定 Android 375×812 dp；按源画板宽度等比换算，保留长页面高度。"}


def _android_layer_values(value, factor):
    """保留源标注；在独立字段中将带 px 单位的尺寸统一换算一次。"""
    def scale(item):
        if isinstance(item, bool) or item is None:
            return item
        if isinstance(item, (int, float)):
            return item * factor
        if isinstance(item, list):
            return [scale(v) for v in item]
        if isinstance(item, dict):
            return {key: scale(v) for key, v in item.items()}
        return item
    if isinstance(value, list):
        return [_android_layer_values(item, factor) for item in value]
    if isinstance(value, dict):
        return {(key[:-3] + "_dp" if key.endswith("_px") else key):
                scale(item) if key.endswith("_px") else _android_layer_values(item, factor)
                for key, item in value.items()}
    return value


def _asset_records(dds, layers):
    paths = {layer.get("id"): layer.get("layer_path") for layer in layers}
    artboard = dds.get("artboard")
    if isinstance(artboard, dict):
        frame = artboard.get("frame") or {}
        canvas_width = _number(frame.get("width"))
        nodes = []
        def walk(node):
            if not isinstance(node, dict):
                return
            nodes.append(node)
            for child in node.get("layers") or node.get("children") or []:
                walk(child)
        walk(artboard)
    else:
        nodes = dds.get("info") or []
        canvas_width = _number(nodes[0].get("width")) if nodes and isinstance(nodes[0], dict) else None
    records = []
    for node in nodes:
        if not isinstance(node, dict) or (not isinstance(artboard, dict) and not node.get("exportable")):
            continue
        image = node.get("image") or node.get("images") or {}
        if not isinstance(image, dict):
            continue
        node_id = str(node.get("id") or "")
        name = str(node.get("name") or node_id or "asset")
        frame = node.get("frame") or {} if isinstance(artboard, dict) else node
        size = image.get("size") or {}
        record = {"id": node_id + ":png", "layer_id": node_id, "name": name, "format": "png",
                  "width_px": _number(frame.get("width")), "height_px": _number(frame.get("height")),
                  "layer_path": paths.get(node_id, name), "export_profile": dict(ANDROID_EXPORT_PROFILE)}
        # 对照网页 getPngInfo：插件原始 PNG bitmap 优先，其次四倍栅格源。
        bitmap = image.get("bitmap")
        image_url = image.get("url")
        if isinstance(bitmap, str) and bitmap:
            record.update({"bitmap_base64": bitmap, "source_kind": "plugin_png_bitmap_4x"})
        elif isinstance(image_url, str) and image_url and not image_url.startswith(("https://", "http://", "/")):
            record.update({"bitmap_base64": image_url, "source_kind": "plugin_png_bitmap_4x"})
        else:
            source = image.get("png_xxxhd") or image.get("imageUrl") or image_url or image.get("orgUrl")
            if source:
                record.update({"download_url": urllib.parse.urljoin(BASE_URL, str(source)), "source_kind": "lanhu_raster_4x"})
            elif image.get("svgUrl"):
                record.update({"download_url": urllib.parse.urljoin(BASE_URL, str(image["svgUrl"])), "source_kind": "svg"})
                if canvas_width and canvas_width > 0 and record["width_px"] and record["height_px"]:
                    record["target_size_px"] = {
                        key: max(1, int(math.floor(record[key + "_px"] * 375 / canvas_width * 3 + 0.5)))
                        for key in ("width", "height")}
            else:
                continue
        record["declared_raster_size_px"] = {"width": _number(size.get("width")), "height": _number(size.get("height"))}
        records.append(record)
    return records


def _load_board(json_url, metadata_width, metadata_height):
    dds = _public_json(json_url)
    if isinstance(dds.get("artboard"), dict):
        layers = _flatten_artboard(dds.get("artboard"))
        artboard_frame = (dds.get("artboard") or {}).get("frame") or {}
    else:
        nodes = dds.get("info") or []
        layers = _flatten_sketch(nodes)
        first = nodes[0] if nodes and isinstance(nodes[0], dict) else {}
        artboard_frame = first
    width = _number(artboard_frame.get("width")) or metadata_width
    height = _number(artboard_frame.get("height")) or metadata_height
    if (not width or not height) and layers and layers[0].get("bounds_px"):
        root_bounds = layers[0]["bounds_px"]
        if not width or root_bounds.get("width", 0) > width:
            width = root_bounds.get("width")
        if not height or root_bounds.get("height", 0) > height:
            height = root_bounds.get("height")
    assets = _asset_records(dds, layers)
    asset_map = {}
    for asset in assets:
        asset_map.setdefault(asset["layer_id"], []).append(asset["id"])
    for layer in layers:
        if layer.get("id") in asset_map:
            layer["asset_ids"] = asset_map[layer["id"]]
    return width, height, layers, assets


_last_board = None


def _design_data(url, image_id, *, session=None):
    global _last_board
    parsed, image_id, info, version, json_url = _fetch_design(url, image_id)
    metadata_width, metadata_height = _number(info.get("width")), _number(info.get("height"))
    # 分页仍读取最新画板元数据。签名下载地址刷新不改变同一版本的图层。
    key = None
    if session and version.get("id"):
        _assert_allowed_url(json_url, PUBLIC_HOSTS)
        frozen = next(item for item in session["scope_snapshot"]["screens"] if item["id"] == image_id)
        key = (session["session_id"], session["account_id"], parsed["project_id"], image_id, version["id"],
               frozen.get("last_version_num"), frozen.get("update_time"), metadata_width, metadata_height)
    cached = _last_board
    if key is not None and cached is not None and cached[0] == key:
        board = cached[1]
    else:
        board = _load_board(json_url, metadata_width, metadata_height)
        if key is not None:
            _last_board = (key, board)
    width, height, layers, assets = board
    screen = {
        "id": image_id,
        "name": info.get("name") or "",
        "metadata_width_px": metadata_width,
        "metadata_height_px": metadata_height,
        "width_px": width,
        "height_px": height,
    }
    return parsed, screen, version, layers, assets


def _scale_hint(width):
    if not width:
        return None
    if width <= 480:
        factor, basis = 1.0, "可能为 1x 逻辑尺寸"
    elif width <= 840:
        factor, basis = 0.5, "可能为 2x 设计稿"
    else:
        factor, basis = 1.0 / 3.0, "可能为 3x 设计稿"
    return {
        "factor": round(factor, 4),
        "basis": basis,
        "authoritative": False,
        "warning": "仅供参考；必须结合目标 Android 项目的设计宽度和现有尺寸规范确认，不能直接当作精确 dp。",
    }


def _paginated(items, offset, limit):
    offset = max(0, int(offset or 0))
    limit = max(1, min(MAX_PAGE_SIZE, int(limit or MAX_PAGE_SIZE)))
    page = items[offset:offset + limit]
    return {
        "offset": offset,
        "limit": limit,
        "total": len(items),
        "has_more": offset + len(page) < len(items),
        "items": page,
    }


def _public_asset_metadata(asset):
    return {
        "id": asset["id"],
        "layer_id": asset["layer_id"],
        "name": asset["name"],
        "format": asset["format"],
        "width_px": asset.get("width_px"),
        "height_px": asset.get("height_px"),
        "layer_path": asset.get("layer_path"),
        "export_profile": asset.get("export_profile"),
        "source_kind": asset.get("source_kind"),
        "dimensions_verified": False,
    }


def _allowed_project_root(project_root):
    if not project_root:
        raise BridgeError("必须明确指定当前 Android 项目的绝对路径。", "project_root_required")
    requested = os.path.realpath(os.path.abspath(os.path.expanduser(project_root)))
    # MCP 启动时的环境变量可能是旧值。仅当磁盘配置仍指向本工具时采用最新的授权。
    configured = os.environ.get("LANHU_ALLOWED_PROJECT_ROOTS", "")
    try:
        configured = design_config.installed_lanhu_mcp_allowlist()
    except (OSError, ValueError):
        pass
    allowed = [os.path.realpath(os.path.abspath(os.path.expanduser(item))) for item in configured.split(os.pathsep) if item]
    if not allowed or requested not in allowed:
        raise BridgeError("目标项目路径不在 Lanhu MCP 的本机允许列表中，未写入任何文件。", "project_root_not_allowed")
    if not os.path.isdir(requested):
        raise BridgeError("目标项目目录不存在。", "project_root_missing")
    return requested

def _output_directory(project_root, save_dir):
    if not save_dir or os.path.isabs(save_dir):
        raise BridgeError("save_dir 必须是项目根目录内的相对路径。", "invalid_output_path")
    normalized = os.path.normpath(save_dir)
    if normalized in ("", ".") or normalized == ".." or normalized.startswith(".." + os.sep):
        raise BridgeError("save_dir 必须指向项目根目录下的子目录。", "invalid_output_path")
    candidate = os.path.join(project_root, normalized)
    parent_real = os.path.realpath(os.path.dirname(candidate))
    if os.path.commonpath([project_root, parent_real]) != project_root:
        raise BridgeError("切图输出目录的父路径通过符号链接越出了项目根目录，已阻止写入。", "invalid_output_path")
    try:
        os.makedirs(candidate, exist_ok=True)
    except OSError:
        raise BridgeError("无法创建切图输出目录，请检查项目目录权限。", "output_directory_error")
    real = os.path.realpath(candidate)
    if os.path.commonpath([project_root, real]) != project_root:
        raise BridgeError("切图输出目录通过符号链接越出了项目根目录，已阻止写入。", "invalid_output_path")
    return real


def _transliterate_asset_name(value):
    """利用 macOS CoreFoundation 将中文图层名转换为可读拼音，不增加第三方依赖。"""
    if sys.platform != "darwin" or value.isascii():
        return value
    try:
        import ctypes
        core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        core.CFStringCreateMutable.argtypes = [ctypes.c_void_p, ctypes.c_long]
        core.CFStringCreateMutable.restype = ctypes.c_void_p
        core.CFStringAppendCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        core.CFStringTransform.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool]
        core.CFStringTransform.restype = ctypes.c_bool
        core.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long, ctypes.c_uint32]
        core.CFStringGetCString.restype = ctypes.c_bool
        core.CFRelease.argtypes = [ctypes.c_void_p]
        latin = ctypes.c_void_p.in_dll(core, "kCFStringTransformToLatin")
        strip = ctypes.c_void_p.in_dll(core, "kCFStringTransformStripCombiningMarks")
        mutable = core.CFStringCreateMutable(None, 0)
        if not mutable:
            return value
        try:
            core.CFStringAppendCString(mutable, value[:256].encode("utf-8"), 0x08000100)
            if not core.CFStringTransform(mutable, None, latin, False):
                return value
            core.CFStringTransform(mutable, None, strip, False)
            buffer = ctypes.create_string_buffer(8192)
            if core.CFStringGetCString(mutable, buffer, len(buffer), 0x08000100):
                return buffer.value.decode("utf-8")
        finally:
            core.CFRelease(mutable)
    except (AttributeError, OSError, UnicodeError, ValueError):
        pass
    return value


def _safe_asset_name(name, asset_id, extension):
    source = _transliterate_asset_name(str(name or ""))
    clean = unicodedata.normalize("NFKD", source)
    clean = clean.encode("ascii", "ignore").decode("ascii").lower()
    clean = re.sub(r"[^a-z0-9]+", "_", clean).strip("_")
    if not clean:
        clean = "lanhu_" + re.sub(r"[^a-zA-Z0-9]", "", str(asset_id))[:12].lower()
    clean = clean[:64].strip("_") or "lanhu_asset"
    return clean + "." + extension


def _detect_extension(prefix, declared):
    head = prefix[:4096].lstrip()
    if prefix.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if prefix.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if prefix.startswith(b"GIF87a") or prefix.startswith(b"GIF89a"):
        return "gif"
    if prefix.startswith(b"RIFF") and prefix[8:12] == b"WEBP":
        return "webp"
    if prefix.startswith(b"BM"):
        return "bmp"
    if b"<svg" in head.lower() or (head.startswith(b"<?xml") and b"<svg" in head.lower()):
        return "svg"
    declared = str(declared or "").lower().lstrip(".")
    if declared in ("png", "jpg", "jpeg", "webp", "svg", "gif", "bmp"):
        return "jpg" if declared == "jpeg" else declared
    raise BridgeError("蓝湖返回的切图格式无法识别，已保留失败状态且不会转换图片。", "unknown_asset_format")


def _download_original(asset, output_dir, used_names, total_written):
    bitmap = asset.get("bitmap_base64")
    if bitmap:
        if not isinstance(bitmap, str) or len(bitmap) > MAX_ASSET_BYTES * 4 // 3 + 100:
            raise BridgeError("原始 PNG 数据超过大小限制。", "asset_too_large")
        if bitmap.startswith("data:image/png;base64,"):
            bitmap = bitmap.split(",", 1)[1]
        try:
            content = base64.b64decode(bitmap, validate=True)
        except (ValueError, TypeError):
            raise BridgeError("蓝湖原始 PNG 数据无效。", "invalid_asset_bitmap")
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise BridgeError("蓝湖原始位图不是有效 PNG。", "invalid_asset_bitmap")
        response = io.BytesIO(content)
        response.headers = {"Content-Type": "image/png", "Content-Length": str(len(content))}
    else:
        url = asset.get("download_url")
        if not isinstance(url, str) or not url:
            raise BridgeError("切图没有可用的蓝湖下载地址。", "asset_url_missing")
        _assert_allowed_url(url, PUBLIC_HOSTS)
        request = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 LanhuDesignBridge/1.0", "Accept": "image/*,image/svg+xml,*/*",
        })
        response = _open_request(request, 30, PUBLIC_HOSTS)
    temp_path = None
    try:
        with response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            content_length = _number(response.headers.get("Content-Length"))
            if content_length and content_length > MAX_ASSET_BYTES:
                raise BridgeError("切图超过单文件 25 MiB 安全上限。", "asset_too_large")
            handle = tempfile.NamedTemporaryFile(prefix=".lanhu-", suffix=".tmp", dir=output_dir, delete=False)
            temp_path = handle.name
            first = response.read(4096)
            if content_type.startswith("text/html") or first.lstrip().lower().startswith((b"<!doctype html", b"<html")):
                raise BridgeError("蓝湖没有提供可下载的切图，可能是当前账号缺少导出权限或登录已失效。", "asset_permission_denied")
            extension = _detect_extension(first, asset.get("format"))
            size = len(first)
            if size > MAX_ASSET_BYTES or total_written + size > MAX_EXPORT_BYTES:
                raise BridgeError("切图导出超过安全大小限制。", "export_too_large")
            handle.write(first)
            while True:
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ASSET_BYTES or total_written + size > MAX_EXPORT_BYTES:
                    raise BridgeError("切图导出超过安全大小限制。", "export_too_large")
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
        filename = _safe_asset_name(asset.get("name"), asset.get("id"), extension)
        base, ext = os.path.splitext(filename)
        candidate = filename
        suffix = 2
        while candidate.lower() in used_names or os.path.exists(os.path.join(output_dir, candidate)):
            candidate = "%s_%d%s" % (base, suffix, ext)
            suffix += 1
        used_names.add(candidate.lower())
        final_path = os.path.join(output_dir, candidate)
        os.replace(temp_path, final_path)
        temp_path = None
        return {
            "id": asset["id"],
            "name": asset["name"],
            "format": extension,
            "width_px": asset.get("width_px"),
            "height_px": asset.get("height_px"),
            "layer_path": asset.get("layer_path"),
            "file_name": candidate,
            "relative_path": os.path.relpath(final_path, output_dir),
            "size_bytes": size,
            "status": "success",
        }
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def _rasterize_svg_for_webp(source_path, output_dir, width_px, height_px):
    sips_path = "/usr/bin/sips"
    if not os.path.isfile(sips_path):
        raise BridgeError("当前 macOS 环境没有 sips，无法将 SVG 栅格化后转换为 WebP。", "webp_svg_rasterizer_unavailable")
    handle = tempfile.NamedTemporaryFile(prefix=".lanhu-raster-", suffix=".png", dir=output_dir, delete=False)
    raster_path = handle.name
    handle.close()
    os.unlink(raster_path)
    command = [sips_path, "-s", "format", "png"]
    if width_px and height_px:
        command.extend(["-z", str(max(1, int(round(float(height_px))))), str(max(1, int(round(float(width_px)))))])
    command.extend([source_path, "--out", raster_path])
    try:
        completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        if os.path.exists(raster_path):
            os.unlink(raster_path)
        raise BridgeError("SVG 栅格化失败，原始切图已保留。", "webp_svg_rasterize_failed")
    if completed.returncode != 0 or not os.path.isfile(raster_path) or os.path.getsize(raster_path) == 0:
        if os.path.exists(raster_path):
            os.unlink(raster_path)
        raise BridgeError("SVG 栅格化失败，原始切图已保留。", "webp_svg_rasterize_failed")
    return raster_path


def _encode_webp(source_path, source_format, output_path, output_dir, width_px, height_px, quality):
    try:
        from PIL import Image, features
    except ImportError:
        install_command = "%s -m pip install --user \"Pillow==11.2.1\"" % sys.executable
        raise BridgeError("WebP 转换需要 Pillow。请在运行蓝湖 Bridge 的同一 Python 环境执行：%s" % install_command, "webp_encoder_unavailable")
    if not features.check("webp"):
        raise BridgeError("当前 Pillow 未包含 WebP 编码支持，请安装带 WebP 编码支持的 Pillow。", "webp_encoder_unavailable")
    raster_path = None
    input_path = source_path
    try:
        if source_format == "svg":
            raster_path = _rasterize_svg_for_webp(source_path, output_dir, width_px, height_px)
            input_path = raster_path
        elif source_format not in ("png", "jpg", "webp", "gif", "bmp"):
            raise BridgeError("当前切图格式不支持转换为 WebP，已保留原始文件。", "webp_unsupported_format")
        with warnings.catch_warnings():
            warning_type = getattr(Image, "DecompressionBombWarning", Warning)
            warnings.simplefilter("error", warning_type)
            with Image.open(input_path) as image:
                if getattr(image, "is_animated", False) and getattr(image, "n_frames", 1) > 1:
                    raise BridgeError("动态图片转成单张 WebP 会丢失动画，已保留原始文件。", "animated_asset_not_supported")
                image.seek(0)
                image_info = dict(image.info)
                has_alpha = "A" in image.getbands() or "transparency" in image_info
                converted = image.convert("RGBA" if has_alpha else "RGB")
                try:
                    options = {"format": "WEBP", "quality": quality, "method": 6}
                    if image_info.get("icc_profile"):
                        options["icc_profile"] = image_info["icc_profile"]
                    if image_info.get("exif"):
                        options["exif"] = image_info["exif"]
                    converted.save(output_path, **options)
                finally:
                    converted.close()
    except BridgeError:
        raise
    except Exception:
        raise BridgeError("图片无法转换为 WebP，请检查源切图和 Pillow 编码能力；原始文件已保留。", "webp_conversion_failed")
    finally:
        if raster_path and os.path.exists(raster_path):
            try:
                os.unlink(raster_path)
            except OSError:
                pass


def _conversion_failure(result, quality, error):
    failed = dict(result)
    failed["status"] = "failed"
    failed["error_code"] = error.code
    failed["error"] = str(error)
    failed["original_retained"] = True
    failed["conversion"] = {
        "requested": True,
        "status": "failed",
        "quality": quality,
        "error_code": error.code,
        "error": str(error),
        "original_retained": True,
    }
    return failed


def _convert_exported_asset_to_webp(result, output_dir, used_names, total_written, quality):
    source_name = result["file_name"]
    source_path = os.path.join(output_dir, source_name)
    source_format = result["format"]
    temp_webp = None
    try:
        handle = tempfile.NamedTemporaryFile(prefix=".lanhu-webp-", suffix=".webp", dir=output_dir, delete=False)
        temp_webp = handle.name
        handle.close()
        _encode_webp(
            source_path,
            source_format,
            temp_webp,
            output_dir,
            result.get("width_px"),
            result.get("height_px"),
            quality,
        )
        if not os.path.isfile(temp_webp) or os.path.getsize(temp_webp) < 12:
            raise BridgeError("WebP 编码器没有生成有效图片，原始切图已保留。", "webp_conversion_failed")
        with open(temp_webp, "rb") as handle:
            if _detect_extension(handle.read(12), "webp") != "webp":
                raise BridgeError("WebP 编码器输出格式校验失败，原始切图已保留。", "webp_conversion_failed")
        if result.get("dimensions_verified"):
            from PIL import Image
            with Image.open(temp_webp) as verified:
                if verified.format != "WEBP" or verified.size != (result["width_px"], result["height_px"]):
                    raise BridgeError("WebP 像素尺寸校验失败，标准 PNG 已保留。", "webp_conversion_failed")
                verified.verify()
        output_size = os.path.getsize(temp_webp)
        if output_size > MAX_ASSET_BYTES or total_written + output_size > MAX_EXPORT_BYTES:
            raise BridgeError("WebP 转换结果超过切图导出安全大小限制，原始切图已保留。", "export_too_large")
        base = os.path.splitext(source_name)[0]
        candidate = base + ".webp"
        final_path = os.path.join(output_dir, candidate)
        if candidate.lower() != source_name.lower():
            try:
                os.link(temp_webp, final_path)
            except FileExistsError:
                raise BridgeError("WebP 业务资源名已存在，标准 PNG 已保留。", "asset_name_conflict")
            os.unlink(temp_webp)
        else:
            os.replace(temp_webp, final_path)
        temp_webp = None
        original_retained = False
        if os.path.abspath(final_path) != os.path.abspath(source_path):
            try:
                os.unlink(source_path)
                used_names.discard(source_name.lower())
            except OSError:
                original_retained = True
        used_names.add(candidate.lower())
        converted = dict(result)
        converted.update({
            "source_format": source_format,
            "format": "webp",
            "file_name": candidate,
            "relative_path": os.path.relpath(final_path, output_dir),
            "size_bytes": output_size,
            "original_retained": original_retained,
            "conversion": {
                "requested": True,
                "status": "success",
                "quality": quality,
                "original_retained": original_retained,
            },
        })
        return converted
    except BridgeError as exc:
        return _conversion_failure(result, quality, exc)
    except Exception:
        return _conversion_failure(
            result,
            quality,
            BridgeError("WebP 转换过程失败，原始切图已保留。", "webp_conversion_failed"),
        )
    finally:
        if temp_webp and os.path.exists(temp_webp):
            try:
                os.unlink(temp_webp)
            except OSError:
                pass


def _render_android_png(original, source_dir, output_dir, used_names, total_written, asset, resource_name):
    """按蓝湖 Android xxhdpi 下载规则生成无减色 PNG，校验通过才发布文件。"""
    try:
        from PIL import Image
    except ImportError:
        raise BridgeError("统一 PNG 导出需要当前工具环境的 Pillow。", "png_encoder_unavailable")
    source_path = os.path.join(source_dir, original["file_name"])
    raster_path = None
    temporary = None
    source_size = None
    source_format = original["format"]
    try:
        if source_format == "svg":
            target = asset.get("target_size_px")
            if asset.get("source_kind") != "svg" or not target:
                raise BridgeError("缺少 SVG 的源画板或图层尺寸，无法确定 xxhdpi 像素。", "asset_scale_unverified")
            target_size = (target["width"], target["height"])
            if target_size[0] * target_size[1] > 25000000:
                raise BridgeError("切图目标像素超过处理上限。", "asset_too_large")
            raster_path = _rasterize_svg_for_webp(source_path, source_dir, *target_size)
            source_path = raster_path
        elif asset.get("source_kind") not in ("plugin_png_bitmap_4x", "lanhu_raster_4x"):
            raise BridgeError("无法证明切图源密度，停止输出未经核实的 xxhdpi 图片。", "asset_scale_unverified")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source_path) as image:
                if getattr(image, "is_animated", False) and getattr(image, "n_frames", 1) > 1:
                    raise BridgeError("动态切图无法按静态 PNG 标准导出，未生成丢失动画的替代图。", "animated_asset_not_supported")
                if image.width * image.height > 25000000:
                    raise BridgeError("切图源像素超过处理上限。", "asset_too_large")
                if source_format != "svg":
                    source_size = {"width": image.width, "height": image.height}
                    # 网页 getImageScale(android)=1/4，xxhdpi=3，画布尺寸用 Math.round。
                    target_size = tuple(int(math.floor(value * 3 / 4 + 0.5)) for value in image.size)
                    if min(target_size) < 1:
                        raise BridgeError("切图过小，无法形成有效 xxhdpi 像素。", "invalid_asset_size")
                alpha = "A" in image.getbands() or "transparency" in image.info
                converted = image.convert("RGBA" if alpha else "RGB")
                try:
                    if converted.size != target_size:
                        resized = converted.resize(target_size, Image.Resampling.LANCZOS)
                        converted.close()
                        converted = resized
                    handle = tempfile.NamedTemporaryFile(prefix=".lanhu-png-", suffix=".png", dir=output_dir, delete=False)
                    temporary = handle.name
                    handle.close()
                    options = {"format": "PNG", "compress_level": 0, "optimize": False}
                    if image.info.get("icc_profile"):
                        options["icc_profile"] = image.info["icc_profile"]
                    converted.save(temporary, **options)
                finally:
                    converted.close()
        size = os.path.getsize(temporary)
        if size > MAX_ASSET_BYTES or total_written + size > MAX_EXPORT_BYTES:
            raise BridgeError("生成的 PNG 超过导出大小上限。", "export_too_large")
        with Image.open(temporary) as check:
            if check.format != "PNG" or check.size != target_size or check.mode not in ("RGB", "RGBA"):
                raise BridgeError("PNG 格式、像素尺寸或颜色模式校验失败。", "png_validation_failed")
            check.verify()
        name = resource_name + ".png"
        final_path = os.path.join(output_dir, name)
        try:
            # 原子创建；业务命名冲突时拒绝，不擅自改名或覆盖。
            os.link(temporary, final_path)
        except FileExistsError:
            raise BridgeError("业务资源名已存在，请复用或重新命名。", "asset_name_conflict")
        os.unlink(temporary)
        temporary = None
        used_names.add(name.lower())
        return {"id": asset["id"], "name": asset["name"], "layer_path": asset.get("layer_path"),
                "format": "png", "input_format": source_format, "source_size_px": source_size,
                "source_kind": asset.get("source_kind"), "scale_from_raster_source": 0.75 if source_size else None,
                "width_px": target_size[0], "height_px": target_size[1],
                "logical_size_dp": {"width": target_size[0] / 3, "height": target_size[1] / 3},
                "export_profile": dict(ANDROID_EXPORT_PROFILE), "dimensions_verified": True,
                "file_name": name, "relative_path": name, "size_bytes": size, "status": "success"}
    except BridgeError:
        raise
    except Exception:
        raise BridgeError("PNG 生成或校验失败，未发布不符合标准的切图。", "png_export_failed")
    finally:
        for path in (temporary, raster_path):
            if path and os.path.isfile(path):
                os.unlink(path)


def _validate_webp_options(arguments):
    convert_to_webp = arguments.get("convert_to_webp")
    if type(convert_to_webp) is not bool:
        raise BridgeError("请明确选择是否将切图转换为 WebP。", "webp_option_required")
    quality = arguments.get("webp_quality", 100)
    if type(quality) is not int or not 0 <= quality <= 100:
        raise BridgeError("WebP 质量必须是 0 到 100 的整数。", "invalid_webp_quality")
    return convert_to_webp, quality


def _validate_asset_names(assets, asset_names):
    if not isinstance(asset_names, dict) or set(asset_names) != {asset["id"] for asset in assets}:
        raise BridgeError("请为本批每张切图提供准确 asset_id 和业务资源名映射 asset_names。", "asset_names_required")
    names = list(asset_names.values())
    if any(not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name)
           or name == "lanhu" or name.startswith("lanhu_") for name in names):
        raise BridgeError("业务资源名须以小写字母开头，仅含小写字母、数字和下划线，不含扩展名或 lanhu_ 占位名。", "invalid_asset_name")
    if len(set(names)) != len(names):
        raise BridgeError("同批业务资源名不得重复，请复用或重新命名。", "asset_name_conflict")
    return asset_names


def _export_manifest_path(task_session_id, image_id, project_root):
    if not isinstance(task_session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", task_session_id):
        raise BridgeError("导出清单需要已确认的任务。", "task_confirmation_required")
    home = design_config.design_home().absolute()
    project = Path(project_root).resolve()
    board = hashlib.sha256(image_id.encode("utf-8")).hexdigest()
    directory = home / "exports" / task_session_id / board
    resolved = directory.resolve()
    if project == resolved or project in resolved.parents:
        raise BridgeError("本机导出清单目录必须位于 Android 工程外。", "invalid_manifest_directory")
    for path in (home, home / "exports", directory.parent, directory):
        if path.is_symlink():
            raise BridgeError("本机导出清单目录是符号链接。", "invalid_manifest_directory")
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory / (uuid4().hex + ".json")


def _export_assets(url, image_id, save_dir, project_root, asset_ids=None, convert_to_webp=False, webp_quality=100, asset_names=None, *, task_session_id):
    parsed, screen, version, layers, assets = _design_data(url, image_id)
    if not assets:
        raise BridgeError("该画板没有可导出的切图图层；请确认蓝湖是否为目标元素配置了导出切图。", "no_exportable_assets")
    if asset_ids:
        wanted = set(str(item) for item in asset_ids)
        assets = [item for item in assets if item["id"] in wanted]
        missing = sorted(wanted - set(item["id"] for item in assets))
        if missing:
            raise BridgeError("部分 asset_id 不属于当前画板，请重新读取切图清单。", "asset_id_not_found")
    if len(assets) > MAX_EXPORT_COUNT:
        raise BridgeError(
            "本次最多导出 30 张切图。请先调用 lanhu_get_assets，再通过 asset_ids 分批导出。",
            "too_many_assets",
        )
    parts = Path(save_dir).parts if isinstance(save_dir, str) else ()
    if len(parts) >= 2 and parts[-2] == "res" and parts[-1].split("-")[0] in ("drawable", "mipmap"):
        densities = set(parts[-1].split("-")) & {"ldpi", "mdpi", "tvdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi", "nodpi", "anydpi"}
        if densities != {"xxhdpi"}:
            raise BridgeError("统一切图是 xxhdpi，请在配置窗口选择 drawable-xxhdpi 或 mipmap-xxhdpi 目录。", "android_density_mismatch")
    asset_names = _validate_asset_names(assets, asset_names)
    manifest_path = _export_manifest_path(task_session_id, screen["id"], project_root)
    output_dir = _output_directory(project_root, save_dir)
    existing_names = {name.split(".", 1)[0].lower() for name in os.listdir(output_dir)}
    if existing_names.intersection(asset_names.values()):
        raise BridgeError("业务资源名已存在，请复用或重新命名。", "asset_name_conflict")
    results = []
    total_written = 0
    used_names = set()
    for asset in assets:
        try:
            with tempfile.TemporaryDirectory(prefix=".lanhu-stage-", dir=output_dir) as staging:
                original = _download_original(asset, staging, set(), total_written)
                result = _render_android_png(original, staging, output_dir, used_names, total_written, asset, asset_names[asset["id"]])
            if convert_to_webp:
                result = _convert_exported_asset_to_webp(result, output_dir, used_names, total_written, webp_quality)
            total_written += result["size_bytes"]
            results.append(result)
        except (BridgeError, OSError) as exc:
            code = exc.code if isinstance(exc, BridgeError) else "asset_write_error"
            results.append({
                "id": asset["id"],
                "name": asset["name"],
                "layer_path": asset.get("layer_path"),
                "status": "failed",
                "error_code": code,
                "error": str(exc) if isinstance(exc, BridgeError) else "本机文件写入失败，请检查目录权限。",
            })
    manifest = {
        "exporter": "lanhu-android-design-bridge",
        "version": VERSION,
        "design_id": screen["id"],
        "design_name": screen["name"],
        "output_dir": os.path.relpath(output_dir, project_root),
        "android_profile": _android_canvas_profile(screen.get("width_px"), screen.get("height_px")),
        "canvas_size_px": {"width": screen.get("width_px"), "height": screen.get("height_px")},
        "conversion": {
            "requested": convert_to_webp,
            "format": "webp" if convert_to_webp else None,
            "quality": webp_quality if convert_to_webp else None,
        },
        "exported_count": sum(1 for item in results if item["status"] == "success"),
        "failed_count": sum(1 for item in results if item["status"] == "failed"),
        "assets": results,
        "note": (
            "Requested WebP conversion; successful conversions replace the original asset with WebP and delete the original file, while failed conversions retain the original."
            if convert_to_webp
            else "Files are validated Android xxhdpi PNGs without palette quantization or PNG compression; optional WebP conversion was not requested."
        ),
    }
    try:
        design_config._write_json(manifest_path, manifest)
    except OSError:
        manifest_path = None
    result = {
        "status": "success" if manifest["failed_count"] == 0 and manifest_path else "partial",
        "android_profile": manifest["android_profile"],
        "design_id": screen["id"],
        "design_name": screen["name"],
        "output_dir": os.path.relpath(output_dir, project_root),
        "total_assets": len(results),
        "success_count": manifest["exported_count"],
        "failed_count": manifest["failed_count"],
        "convert_to_webp": convert_to_webp,
        "webp_quality": webp_quality if convert_to_webp else None,
        "manifest": str(manifest_path) if manifest_path else None,
        "assets": results,
    }
    if manifest_path is None:
        result["warning"] = "本机清单写入失败，请按本次返回的逐张结果核对已导出的图片。"
    return result


_TASK_GATED_TOOL_NAMES = frozenset((
    "lanhu_auth_status",
    "lanhu_inspect_url",
    "lanhu_get_screens",
    "lanhu_get_annotations",
    "lanhu_get_assets",
    "lanhu_export_assets",
))
_CONFIRMED_TASK_STAGES = frozenset((
    "inputs_confirmed",
    "design_inspected",
    "assets_exported",
    "implementation_in_progress",
    "validated",
))


def _require_confirmed_task_session(name, arguments, mode):
    session_id = arguments.get("task_session_id")
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id):
        raise BridgeError("必须提供当前任务的有效 session_id；请先完成输入校验并取得用户明确确认。", "task_confirmation_required")
    command = [
        sys.executable,
        "-B",
        str(_REPO_ROOT / "scripts" / "design_session.py"),
        "show",
        "--metadata-only",
        "--session-id",
        session_id,
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        raise BridgeError("无法验证当前任务的确认状态；为安全起见，已阻止蓝湖访问。", "task_confirmation_required")
    if result.returncode != 0:
        raise BridgeError("任务会话不存在或无法读取；为安全起见，已阻止蓝湖访问。", "task_confirmation_required")
    try:
        session = json.loads(result.stdout)
    except (TypeError, ValueError):
        raise BridgeError("任务会话数据无效；为安全起见，已阻止蓝湖访问。", "task_confirmation_required")
    if (
        not isinstance(session, dict)
        or session.get("platform") != "lanhu"
        or session.get("status") != "active"
        or session.get("stage") not in _CONFIRMED_TASK_STAGES
    ):
        if isinstance(session, dict) and session.get("stage_before_project_review"):
            raise BridgeError("请在配置窗口重新确认目标工程的根目录。", "task_session_mismatch")
        raise BridgeError("当前任务尚未进入已确认阶段；请先向用户展示完整摘要并取得明确的‘确认开始’。", "task_confirmation_required")
    if not arguments.get("account_id") or arguments.get("account_id") != session.get("account_id"):
        raise BridgeError("蓝湖账号与已确认任务不一致；请重新校验并确认任务摘要。", "task_session_mismatch")
    if name != "lanhu_auth_status" and arguments.get("url") != session.get("design_url"):
        raise BridgeError("设计稿链接与已确认任务不一致；请重新校验并确认任务摘要。", "task_session_mismatch")
    if session.get("project_root_status") != "current" or not session.get("confirmed_project_root"):
        raise BridgeError("项目根目录已变化、不可用或旧任务缺少目录记录，请在配置窗口重新确认目标工程。", "task_session_mismatch")
    if name == "lanhu_export_assets":
        if mode == "webcodex":
            if os.path.realpath(os.getcwd()) != session["confirmed_project_root"]:
                raise BridgeError("当前 WebCodex 项目根目录与已确认任务不一致；请切换到已确认的 Android 项目后重试。", "task_session_mismatch")
        elif arguments.get("project_id") != session.get("project_id"):
            raise BridgeError("Android 项目与已确认任务不一致；请重新校验并确认任务摘要。", "task_session_mismatch")
    from scripts.design_session import require_current_requirements
    try:
        require_current_requirements(session)
    except ValueError as exc:
        raise BridgeError(str(exc), "requirements_required")
    return session

def _dispatch(name, arguments, mode):
    arguments = arguments or {}
    session = None
    if name in _TASK_GATED_TOOL_NAMES:
        session = _require_confirmed_task_session(name, arguments, mode)
    if name == "lanhu_list_accounts":
        accounts = design_config.load_lanhu_accounts()
        return {
            "default_account": design_config.default_lanhu_account(),
            "accounts": accounts,
            "cookie_values_exposed": False,
        }
    if name == "design_list_android_projects":
        return {
            "default_project": design_config.default_android_project(),
            "projects": design_config.load_android_projects(),
        }
    token = _ACTIVE_LANHU_ACCOUNT.set(arguments.get("account_id"))
    try:
        return _dispatch_for_account(name, arguments, mode, session)
    finally:
        _ACTIVE_LANHU_ACCOUNT.reset(token)


def _dispatch_for_account(name, arguments, mode, session=None):
    if name == "lanhu_auth_status":
        teams = _team_list()
        return {
            "authenticated": True,
            "account_id": _ACTIVE_LANHU_ACCOUNT.get() or design_config.default_lanhu_account(),
            "team_count": len(teams),
            "teams": teams,
            "cookie_value_exposed": False,
        }
    if name in ("lanhu_inspect_url", "lanhu_get_screens"):
        parsed = parse_lanhu_url(arguments.get("url"))
        from scripts import design_session
        scope = _select_task_scope(parsed, session)
        try:
            frozen = design_session.pin_scope(session["session_id"], scope, session,
                                              accept_changes=arguments.get("accept_scope_changes") is True)
        except ValueError as exc:
            raise BridgeError(str(exc), "scope_confirmation_required")
        except OSError:
            raise BridgeError("无法保存本机页面范围，未启动实现或导出。", "scope_storage_error")
        previous = frozen.get("scope_snapshot")
        return {**scope, "url_type": parsed["url_type"], "selected_image_id": parsed.get("image_id"),
                "team_id": parsed.get("team_id"), "screen_count": len(scope["screens"]),
                "group_screen_count": len(scope["group_screens"]), "membership_verified": True,
                "scope_changed": previous != scope, "pinned_scope": previous,
                "page_progress": frozen.get("page_progress", {}),
                "next_step": "读取需求文档并核对实际源码；已实现页面跳过，未完成部分补齐；单页仅补必要导航。"}
    if name == "lanhu_get_annotations":
        arguments = {**arguments, "image_id": _require_image_in_scope(arguments, session)}
        parsed, screen, version, layers, assets = _design_data(
            arguments.get("url"), arguments.get("image_id"), session=session
        )
        profile = _android_canvas_profile(screen.get("width_px"), screen.get("height_px"))
        page = _paginated(layers, arguments.get("offset", 0), arguments.get("limit", 50))
        return {
            "design_id": screen["id"],
            "design_name": screen["name"],
            "version": version.get("version_info") or version.get("id"),
            "canvas_size_px": {"width": screen.get("width_px"), "height": screen.get("height_px")},
            "metadata_size_px": {"width": screen.get("metadata_width_px"), "height": screen.get("metadata_height_px")},
            "android_profile": profile,
            "coordinate_unit": "design_px",
            "coordinate_origin": "top_left",
            "scale_hint": _scale_hint(screen.get("width_px")),
            "total_layers": page["total"],
            "offset": page["offset"],
            "limit": page["limit"],
            "has_more": page["has_more"],
            "layers": [{**layer, "android_dp": _android_layer_values(layer, profile["dp_per_source_px"])}
                       for layer in page["items"]],
            "asset_count": len(assets),
            "note": "源 px 标注保留；android_dp 按明确的 375 dp 画板宽度换算一次，不能再次乘换算系数；812 dp 是参考视口，长页面不拉伸。",
        }
    if name == "lanhu_get_assets":
        arguments = {**arguments, "image_id": _require_image_in_scope(arguments, session)}
        parsed, screen, version, layers, assets = _design_data(
            arguments.get("url"), arguments.get("image_id"), session=session
        )
        page = _paginated(assets, arguments.get("offset", 0), arguments.get("limit", 50))
        return {
            "design_id": screen["id"],
            "design_name": screen["name"],
            "canvas_size_px": {"width": screen.get("width_px"), "height": screen.get("height_px")},
            "android_profile": _android_canvas_profile(screen.get("width_px"), screen.get("height_px")),
            "total_assets": page["total"],
            "offset": page["offset"],
            "limit": page["limit"],
            "has_more": page["has_more"],
            "assets": [_public_asset_metadata(item) for item in page["items"]],
            "note": "统一输出 Android xxhdpi PNG，无额外减色压缩；width_px/height_px 是源图层尺寸，导出后返回已校验的实际像素尺寸；下载地址与内嵌位图不返回。",
        }
    if name == "lanhu_export_assets":
        options = {"webp_quality": session.get("webp_quality", 100), **arguments}
        requested_webp, requested_quality = _validate_webp_options(options)
        save_dir = design_config.session_save_dir(session)
        convert_to_webp, webp_quality = session["convert_to_webp"], session["webp_quality"]
        requested_dir = arguments.get("save_dir")
        if (not isinstance(requested_dir, str) or Path(requested_dir).as_posix() != save_dir
                or requested_webp != convert_to_webp or requested_quality != webp_quality):
            raise BridgeError("切图目录、WebP 开关或质量与当前任务已确认的配置不一致。",
                              "task_session_mismatch")
        arguments = {**arguments, "image_id": _require_image_in_scope(arguments, session)}
        if session.get("page_progress", {}).get(arguments["image_id"], {}).get("status") in ("existing", "implemented", "validated"):
            raise BridgeError("页面已有完成记录，先核对源码；默认跳过，不重复导出或覆盖。", "page_already_implemented")
        from scripts.design_session import require_current_project_root
        try:
            project_root = str(require_current_project_root(session))
        except ValueError as exc:
            raise BridgeError(str(exc), "task_session_mismatch") from exc
        if mode != "webcodex":
            project_root = _allowed_project_root(project_root)
        return _export_assets(
            arguments.get("url"),
            arguments.get("image_id"),
            save_dir,
            project_root,
            arguments.get("asset_ids"),
            convert_to_webp,
            webp_quality,
            arguments.get("asset_names"),
            task_session_id=arguments["task_session_id"],
        )
    raise BridgeError("未知的蓝湖工具名称。", "unknown_tool")


def _schema(properties, required):
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


URL_PROP = {"type": "string", "title": "设计稿链接", "description": "蓝湖项目 stage 或画板详情链接。", "minLength": 8, "maxLength": 4096}
ACCOUNT_ID_PROP = {"type": "string", "title": "蓝湖账号 ID", "description": "来自 lanhu_list_accounts 的账号 ID；同一任务的所有蓝湖工具调用必须使用同一个账号 ID。", "minLength": 1, "maxLength": 48}
PROJECT_ID_PROP = {"type": "string", "title": "Android 项目别名", "description": "来自 design_list_android_projects 的已登记项目 ID；仅导出工具使用。", "minLength": 1, "maxLength": 48}
IMAGE_PROP = {"type": "string", "title": "Image ID", "description": "从 lanhu_get_screens 返回的目标画板 image_id。", "minLength": 1, "maxLength": 256}
OFFSET_PROP = {"type": "integer", "title": "Offset", "description": "分页起始位置，默认 0。"}
LIMIT_PROP = {"type": "integer", "title": "Limit", "description": "每页数量，默认 50，最大 50。"}
SAVE_PROP = {"type": "string", "title": "图片输出相对目录", "description": "使用任务确认的图片输出相对目录。旧任务未保存子目录时使用 app/src/main/res/drawable-xxhdpi。", "minLength": 1, "maxLength": 512}
ASSET_IDS_PROP = {"type": "array", "title": "Asset IDs", "description": "可选；只导出指定 asset_id。", "items": {"type": "string", "minLength": 1, "maxLength": 256}}
CONFIRM_EXPORT_PROP = {"type": "boolean", "title": "兼容字段", "description": "可选旧客户端兼容字段；默认有导出权限，无需询问。实际权限由蓝湖服务校验。", "default": True}


def _tool(name, title, description, properties=None, required=None, read_only=True):
    annotations = {
        "readOnlyHint": bool(read_only),
        "destructiveHint": False,
        "idempotentHint": bool(read_only),
        "openWorldHint": not bool(read_only),
    }
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": _schema(properties or {}, required or []),
        "annotations": annotations,
    }


_COMMON_TOOLS = [
    _tool("lanhu_list_accounts", "List Lanhu accounts", "列出本机已登记的蓝湖账号 ID、显示名称和默认账号；不会读取或返回 Cookie 内容。"),
    _tool("design_list_android_projects", "List Android projects", "列出本机已登记的 Android 项目别名、绝对路径和默认项目。"),
    _tool("lanhu_auth_status", "Lanhu authentication status", "检查指定蓝湖账号的本机 Cookie 是否可用，并读取该账号可访问的团队名称和角色；不会返回 Cookie。", {"account_id": ACCOUNT_ID_PROP}, []),
    _tool("lanhu_inspect_url", "Inspect Lanhu project", "解析蓝湖链接并按已确认版本分组及可选页面筛选画板，保留来源分组路径、版本和固化范围。", {"url": URL_PROP, "account_id": ACCOUNT_ID_PROP}, ["url"]),
    _tool("lanhu_get_screens", "List Lanhu screens", "按已确认任务精确筛选版本分组及可选页面，返回真实分组路径、画板版本、固化范围和页面进度；不能静默扩大范围。", {"url": URL_PROP, "account_id": ACCOUNT_ID_PROP}, ["url"]),
    _tool("lanhu_get_annotations", "Read Lanhu annotations", "读取蓝湖画板的精确图层坐标、宽高、父子层级、字体字号、字重、行高、颜色、圆角、边框和阴影。坐标与字号均保留源 px，并支持分页。", {"url": URL_PROP, "image_id": IMAGE_PROP, "offset": OFFSET_PROP, "limit": LIMIT_PROP, "account_id": ACCOUNT_ID_PROP}, ["url", "image_id"]),
    _tool("lanhu_get_assets", "List Lanhu exportable assets", "列出蓝湖画板中标记为可导出的原始切图及其图层位置、格式和宽高；不会返回签名下载 URL。", {"url": URL_PROP, "image_id": IMAGE_PROP, "offset": OFFSET_PROP, "limit": LIMIT_PROP, "account_id": ACCOUNT_ID_PROP}, ["url", "image_id"]),
]
WEBP_CONVERSION_PROP = {
    "type": "boolean",
    "title": "是否转换为 WebP",
    "description": "必选项，默认勾选；用户可取消勾选以保留原始格式。勾选后将可转换的静态图片输出为 WebP；转换成功后删除原格式源文件，仅保留 WebP，转换失败时保留原始切图。",
}
WEBP_QUALITY_PROP = {
    "type": "integer",
    "title": "WebP 质量（%）",
    "minimum": 0,
    "maximum": 100,
    "description": "WebP 质量范围 0–100，新任务默认 100。省略时使用任务已确认的质量，传入时须与其一致。",
}
_EXPORT_ASSET_PROPERTIES = {
    "url": URL_PROP,
    "account_id": ACCOUNT_ID_PROP,
    "image_id": IMAGE_PROP,
    "save_dir": SAVE_PROP,
    "asset_ids": ASSET_IDS_PROP,
    "asset_names": {"type": "object", "title": "业务资源名", "description": "必填；本批每个 asset_id 对应一个不含扩展名、符合当前 Android 项目命名风格的业务资源名，禁止 lanhu_ 占位名称。", "additionalProperties": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"}},
    "confirm_export_permission": CONFIRM_EXPORT_PROP,
    "convert_to_webp": WEBP_CONVERSION_PROP,
    "webp_quality": WEBP_QUALITY_PROP,
}
TASK_SESSION_ID_PROP = {
    "type": "string",
    "title": "已确认的任务会话 ID",
    "description": "必须是当前任务的 32 位 session_id；Bridge 会验证任务处于 inputs_confirmed 或后续阶段，并校验账号、设计稿和项目与已确认会话一致。",
    "pattern": "^[0-9a-f]{32}$",
    "minLength": 32,
    "maxLength": 32,
}


def _with_task_session_gate(tool):
    if tool["name"] not in _TASK_GATED_TOOL_NAMES:
        return tool
    schema = dict(tool["inputSchema"])
    properties = dict(schema["properties"])
    properties["task_session_id"] = TASK_SESSION_ID_PROP
    if tool["name"] in ("lanhu_inspect_url", "lanhu_get_screens"):
        properties["accept_scope_changes"] = {"type": "boolean", "description": "仅在已向用户说明分组/画板变化且用户授权更新范围后传 true；首次读取自动固化范围。"}
    required = list(schema["required"])
    for field in ("task_session_id", "account_id"):
        if field not in required:
            required.append(field)
    schema["properties"] = properties
    schema["required"] = required
    description = tool["description"].rstrip() + " 调用前必须提供当前 task_session_id 和 account_id；Bridge 会独立验证活动任务已确认且账号、设计稿和项目与会话一致。"
    return {**tool, "description": description, "inputSchema": schema}

_MCP_TOOLS = [_with_task_session_gate(tool) for tool in _COMMON_TOOLS] + [
    _tool(
        "design_collect_task_inputs",
        "Collect Design to Android task inputs",
        "legacy native-form endpoint retained for compatibility. 旧版兼容入口：通过 Codex MCP Elicitation 原生表单收集任务配置。当前 $design Skill 使用工具自带的 macOS 配置窗口；正常工作流中请勿调用此兼容入口。此工具仅读取本机已登记的 Android 项目列表，不访问蓝湖远程数据、不检查 Android 源码、不写入任务会话或项目文件。请将已知值作为可选默认参数传入。",
        {
            "account_id": ACCOUNT_ID_PROP,
            "project_id": PROJECT_ID_PROP,
            "convert_to_webp": WEBP_CONVERSION_PROP,
            "webp_quality": WEBP_QUALITY_PROP,
            "design_url": URL_PROP,
            "requirements_path": {"type": "string", "title": "需求文档路径", "maxLength": 4096},
            "group_name": {"type": "string", "title": "蓝湖分组名称", "maxLength": 256},
            "board_name": {"type": "string", "title": "准确画板名称", "maxLength": 256},
        },
        [],
    ),
    _with_task_session_gate(_tool("lanhu_export_assets", "Export Lanhu assets", "导出前必须传入已确认任务的 session_id、account_id 和 project_id；Bridge 会校验任务确认状态及所选账号/项目/设计稿一致。", {
        **_EXPORT_ASSET_PROPERTIES, "project_id": PROJECT_ID_PROP,
    }, ["url", "image_id", "project_id", "save_dir", "convert_to_webp", "asset_names"], False)),
]
_PLUGIN_TOOLS = [_with_task_session_gate(tool) for tool in _COMMON_TOOLS] + [
    _with_task_session_gate(_tool("lanhu_export_assets", "Export Lanhu assets", "导出前必须传入已确认任务的 task_session_id 和 account_id；Bridge 会验证活动任务的确认阶段、设计稿和当前 WebCodex 项目根目录与会话一致。每次必须选择是否转换为 WebP（默认勾选，用户可取消）；勾选后按 0–100 的质量百分比输出 WebP（默认 100），转换成功后删除原格式文件，转换失败保留原图。save_dir 必须是已确认 Android 项目根目录内的相对路径。", _EXPORT_ASSET_PROPERTIES, ["url", "image_id", "save_dir", "convert_to_webp", "asset_names"], False)),
]


def _native_plugin_schema(schema):
    """Project the MCP schema onto WebCodex's bounded Native Plugin profile.

    The bridge still validates session IDs, asset names, and all export inputs
    in the shared dispatch path; this only changes the advertised native schema.
    """
    result = {
        key: value for key, value in schema.items()
        if key not in ("pattern", "default", "minimum", "maximum")
    }
    if isinstance(result.get("properties"), dict):
        result["properties"] = {key: _native_plugin_schema(value) for key, value in result["properties"].items()}
    if isinstance(result.get("items"), dict):
        result["items"] = _native_plugin_schema(result["items"])
    if isinstance(result.get("additionalProperties"), dict):
        # The native profile accepts only a boolean here; the bridge checks every map value.
        result["additionalProperties"] = True
    return result


_PLUGIN_TOOLS = [
    {**tool, "inputSchema": _native_plugin_schema(tool["inputSchema"])}
    for tool in _PLUGIN_TOOLS
]


def _safe_json_loads(frame):
    return json.loads(frame.decode("utf-8"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid constant")))


def _rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _rpc_result(request_id, result):
    protocol_version = _MCP_PROTOCOL_VERSION.get()
    if protocol_version == "2026-07-28" and isinstance(result, dict) and "protocolVersion" not in result:
        result = dict(result)
        result.setdefault("resultType", "complete")
        metadata = result.setdefault("_meta", {})
        if isinstance(metadata, dict):
            metadata.setdefault("io.modelcontextprotocol/serverInfo", {"name": "design-to-android-lanhu", "version": VERSION})
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _mcp_write_message(output_stream, message):
    encoded = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_MCP_OUTPUT_BYTES:
        raise BridgeError("MCP 交互消息超过安全大小限制。", "elicitation_message_too_large")
    output_stream.write(encoded + b"\n")
    # Server-initiated requests must reach the MCP client before waiting for its response.
    output_stream.flush()


def _mcp_apply_request_meta(params):
    metadata = params.get("_meta") if isinstance(params, dict) else None
    current_version = _MCP_PROTOCOL_VERSION.get()
    if not isinstance(metadata, dict):
        if current_version == "2026-07-28":
            _MCP_PROTOCOL_VERSION.set(None)
            _MCP_CLIENT_CAPABILITIES.set({})
        return False
    protocol_version = metadata.get("io.modelcontextprotocol/protocolVersion")
    if not isinstance(protocol_version, str):
        if current_version == "2026-07-28":
            _MCP_PROTOCOL_VERSION.set(None)
            _MCP_CLIENT_CAPABILITIES.set({})
        return False
    _MCP_PROTOCOL_VERSION.set(protocol_version)
    client_capabilities = metadata.get("io.modelcontextprotocol/clientCapabilities")
    if isinstance(client_capabilities, dict):
        _MCP_CLIENT_CAPABILITIES.set(client_capabilities)
        return True
    _MCP_CLIENT_CAPABILITIES.set({})
    return False


def _mcp_request_capabilities(request_meta=None):
    capabilities = _MCP_CLIENT_CAPABILITIES.get()
    if _MCP_PROTOCOL_VERSION.get() == "2026-07-28":
        request_capabilities = request_meta.get("io.modelcontextprotocol/clientCapabilities") if isinstance(request_meta, dict) else None
        return request_capabilities if isinstance(request_capabilities, dict) else {}
    if isinstance(request_meta, dict):
        request_capabilities = request_meta.get("io.modelcontextprotocol/clientCapabilities")
        if isinstance(request_capabilities, dict):
            return request_capabilities
    return capabilities if isinstance(capabilities, dict) else {}


def _mcp_openai_form_capability_available(request_meta=None):
    capabilities = _mcp_request_capabilities(request_meta)
    extensions = capabilities.get("extensions")
    openai_elicitation = extensions.get("openai/elicitation") if isinstance(extensions, dict) else None
    return isinstance(openai_elicitation, dict) and isinstance(openai_elicitation.get("form"), dict)


def _mcp_form_capability_available(request_meta=None):
    capabilities = _mcp_request_capabilities(request_meta)
    elicitation = capabilities.get("elicitation")
    standard_form = isinstance(elicitation, dict) and isinstance(elicitation.get("form"), dict)
    openai_form = _mcp_openai_form_capability_available(request_meta)
    if _MCP_PROTOCOL_VERSION.get() == "2026-07-28":
        return standard_form and openai_form
    return standard_form or openai_form


def _mcp_input_required(message, requested_schema):
    return {
        "resultType": "input_required",
        "inputRequests": {
            "design_task_inputs": {
                "method": "elicitation/create",
                "params": {
                    "mode": "form",
                    "message": message,
                    "requestedSchema": {"type": "object", "properties": {}},
                    "_meta": {
                        "openai/elicitation": {
                            "requestedSchema": requested_schema,
                        },
                    },
                },
            },
        },
    }


def _mcp_request_form(message, requested_schema, request_meta=None):
    form_supported = _mcp_form_capability_available(request_meta)
    protocol_version = _MCP_PROTOCOL_VERSION.get()
    if not form_supported or not protocol_version or protocol_version < "2025-06-18":
        raise BridgeError(
            "当前 Codex MCP 客户端未声明可用的表单 Elicitation 能力。请确认客户端支持 MCP 表单，并允许 MCP Elicitation 提示。",
            "elicitation_unavailable",
        )
    transport = _MCP_TRANSPORT.get()
    if not isinstance(transport, tuple) or len(transport) != 2:
        raise BridgeError("当前 MCP 连接不支持双向表单交互。", "elicitation_transport_unavailable")
    input_stream, output_stream = transport
    request_id = "design-to-android-form-%s" % next(_MCP_ELICITATION_SEQUENCE)
    use_openai_form = protocol_version != "2026-07-28" and _mcp_openai_form_capability_available(request_meta)
    _mcp_write_message(output_stream, {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "openai/elicitation/create" if use_openai_form else "elicitation/create",
        "params": {
            "mode": "form",
            "message": message,
            "requestedSchema": requested_schema,
        },
    })
    while True:
        line = input_stream.readline(MAX_FRAME_BYTES + 2)
        if not line:
            raise BridgeError("Codex MCP 连接在表单提交前关闭。", "elicitation_connection_closed")
        if len(line) > MAX_FRAME_BYTES + 1 or not line.endswith(b"\n"):
            raise BridgeError("Codex 返回的表单响应超过安全大小或格式无效。", "elicitation_invalid_response")
        frame = line[:-1]
        if frame.endswith(b"\r"):
            frame = frame[:-1]
        try:
            response = _safe_json_loads(frame)
        except (ValueError, UnicodeDecodeError, RecursionError):
            continue
        if not isinstance(response, dict) or response.get("jsonrpc") != "2.0":
            continue
        if response.get("id") == request_id:
            if "error" in response:
                raise BridgeError("Codex 未能完成表单交互；请检查 MCP Elicitation 权限设置。", "elicitation_rejected")
            result = response.get("result")
            if not isinstance(result, dict) or result.get("action") not in ("accept", "decline", "cancel"):
                raise BridgeError("Codex 返回了无法识别的表单响应。", "elicitation_invalid_response")
            return result
        if response.get("method") == "notifications/cancelled":
            params = response.get("params") or {}
            if isinstance(params, dict) and params.get("requestId") == request_id:
                return {"action": "cancel"}
        if response.get("id") is not None and isinstance(response.get("method"), str):
            _mcp_write_message(output_stream, _rpc_error(response["id"], -32601, "method not found"))



def _optional_form_default(arguments, name):
    value = arguments.get(name)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _validate_form_design_url(value):
    raw = str(value or "").strip()
    if not raw or len(raw) > 4096:
        raise ValueError("蓝湖设计稿链接不能为空，且长度不能超过 4096 个字符。")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("只接受不包含账号密码的 HTTPS 蓝湖链接。")
    parse_lanhu_url(raw)
    sensitive_keys = {
        "accesskey", "accesstoken", "apikey", "auth", "authorization", "clientsecret",
        "cookie", "idtoken", "jwt", "key", "password", "passwd", "privatekey",
        "refreshtoken", "secret", "secretkey", "session", "sessionid", "sig",
        "signature", "token",
    }
    queries = [parsed.query]
    if parsed.fragment:
        fragment_query = parsed.fragment.split("?", 1)[1] if "?" in parsed.fragment else parsed.fragment
        queries.append(fragment_query.split("#", 1)[0])
    for query in queries:
        for key, _ in urllib.parse.parse_qsl(query, keep_blank_values=True):
            normalized = re.sub(r"[^a-z0-9]", "", key.lower())
            if normalized in sensitive_keys or normalized.endswith(("token", "secret", "cookie", "password", "key", "signature")):
                raise ValueError("设计稿链接包含疑似凭据参数，请移除敏感参数后再提交。")
    return raw


def _validate_form_image_output_path(project_root, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("图片输出绝对路径不能为空。")
    candidate = Path(value.strip()).expanduser()
    if not candidate.is_absolute():
        raise ValueError("图片输出路径必须填写绝对路径。")
    root = Path(project_root).resolve()
    output = Path(os.path.realpath(os.path.abspath(str(candidate))))
    try:
        common_root = os.path.commonpath([str(root), str(output)])
    except ValueError:
        common_root = ""
    if common_root != str(root) or output == root:
        raise ValueError("图片输出路径必须位于所选 Android 项目根目录内，不能写入项目目录之外。")
    if output.exists() and not output.is_dir():
        raise ValueError("图片输出路径已存在，但它不是目录。")
    relative_path = os.path.relpath(str(output), str(root))
    if relative_path in ("", ".") or relative_path == ".." or relative_path.startswith(".." + os.sep):
        raise ValueError("图片输出路径必须是 Android 项目根目录内的子目录。")
    return output, relative_path


def _collect_design_task_inputs(arguments, input_responses=None, request_meta=None):
    try:
        registered = {}
        for item in design_config.load_android_projects():
            project_id = item.get("project_id")
            if not isinstance(project_id, str):
                continue
            try:
                root = design_config.resolve_android_project(project_id)
                root = Path(_allowed_project_root(str(root)))
            except (OSError, ValueError, BridgeError):
                continue
            registered[project_id] = root
        if not registered:
            return {
                "status": "no_registered_projects",
                "message": "本机没有可用的已登记且已授权 Android 项目。请先运行 scripts/manage_projects.py add 注册项目，并确认 MCP 项目允许列表已包含该目录。",
            }
        default_project = _optional_form_default(arguments, "project_id")
        if default_project not in registered:
            default_project = design_config.default_android_project()
        if default_project not in registered and len(registered) == 1:
            default_project = next(iter(registered))
        default_root = registered.get(default_project)
        project_descriptions = [
            "%s — %s" % (project_id, root)
            for project_id, root in sorted(registered.items())
        ]
        project_root_default = str(default_root) if default_root else ""
        supplied_project_root = _optional_form_default(arguments, "project_root")
        if supplied_project_root:
            supplied_path = Path(supplied_project_root).expanduser()
            if supplied_path.is_absolute():
                try:
                    supplied_resolved = supplied_path.resolve()
                except OSError:
                    supplied_resolved = None
                if supplied_resolved is not None:
                    matching = [key for key, value in registered.items() if value == supplied_resolved]
                    if len(matching) == 1:
                        default_project = matching[0]
                        default_root = registered[default_project]
                        project_root_default = str(default_root)
        default_output_path = ""
        if default_root:
            default_output_path = str(default_root / "app" / "src" / "main" / "res" / "drawable-xxhdpi")
            supplied_output_path = _optional_form_default(arguments, "image_output_path")
            if supplied_output_path:
                try:
                    supplied_output, _ = _validate_form_image_output_path(default_root, supplied_output_path)
                    default_output_path = str(supplied_output)
                except ValueError:
                    pass
        convert_default = arguments.get("convert_to_webp")
        if not isinstance(convert_default, bool):
            convert_default = True
        quality_default = arguments.get("webp_quality")
        if isinstance(quality_default, bool) or not isinstance(quality_default, int) or not 0 <= quality_default <= 100:
            quality_default = 100
        design_url_default = _optional_form_default(arguments, "design_url") or ""
        requirements_default = _optional_form_default(arguments, "requirements_path") or ""
        group_default = _optional_form_default(arguments, "group_name") or ""
        board_default = _optional_form_default(arguments, "board_name") or ""
        project_property = {
            "type": "string",
            "title": "Android 项目根目录绝对路径",
            "description": "可从建议值中选择，也可以手动输入。只接受本机已登记且已加入 MCP 允许列表的项目根目录。可用项目：\n" + "\n".join(project_descriptions),
            "minLength": 1,
            "maxLength": 4096,
        }
        if project_root_default:
            project_property["default"] = project_root_default
        if _mcp_openai_form_capability_available(request_meta):
            project_property["x-openai-suggestions"] = [
                {"const": str(root), "title": "%s — %s" % (project_id, root)}
                for project_id, root in sorted(registered.items())
            ]
        properties = {
            "01_android_project_root": project_property,
            "02_image_output_path": {
                "type": "string",
                "title": "图片输出绝对路径",
                "description": "可编辑；必须位于所选 Android 项目根目录内。留空时自动使用 app/src/main/res/drawable-xxhdpi。",
                "minLength": 1 if default_output_path else 0,
                "maxLength": 4096,
                "default": default_output_path,
            },
            "03_convert_to_webp": {
                "type": "boolean",
                "title": "是否转换为 WebP",
                "description": "默认勾选。",
                "default": convert_default,
            },
            "04_webp_quality": {
                "type": "string",
                "title": "WebP 压缩质量",
                "description": "请输入 0–100 的整数；默认 100。",
                "minLength": 1,
                "maxLength": 3,
                "default": str(quality_default),
            },
            "05_design_url": {
                "type": "string",
                "title": "蓝湖设计稿完整 HTTPS 链接",
                "description": "只接受 lanhuapp.com 或 lanhu.com 的 HTTPS 链接。",
                "minLength": 1,
                "maxLength": 4096,
                "default": design_url_default,
            },
            "08_requirements_path": {
                "type": "string", "title": "需求文档路径",
                "description": "必填，填写本机已存在的 PDF、Word、Markdown 或 TXT 文档绝对路径。",
                "minLength": 1, "maxLength": 4096, "default": requirements_default,
            },
            "06_group_name": {
                "type": "string",
                "title": "蓝湖分组名称",
                "description": "填写设计稿所在的准确分组。",
                "minLength": 1,
                "maxLength": 256,
                "default": group_default,
            },
            "07_board_name": {
                "type": "string",
                "title": "准确画板名称",
                "description": "填写要实现的画板准确名称；允许分组范围时留空开发该分组。",
                "minLength": 0 if arguments.get("allow_group_scope") is True else 1,
                "maxLength": 256,
                "default": board_default,
            },
        }
        required = [
            "01_android_project_root",
            "03_convert_to_webp",
            "04_webp_quality",
            "05_design_url",
            "08_requirements_path",
            "06_group_name",
            "07_board_name",
        ]
        if default_output_path:
            required.insert(1, "02_image_output_path")
        requested_schema = {
            "type": "object",
            "properties": properties,
            "required": required,
        }
        project_list = "\n".join("- " + item for item in project_descriptions)
        message = (
            "请一次填写并提交 Design to Android 的任务配置。已知值已预填，所有字段均可编辑。\n\n"
            "1. Android 项目根目录绝对路径：可选建议值，也可以手动输入；必须是本机已登记且已授权的项目。\n"
            "可用项目：\n" + project_list + "\n"
            "2. 图片输出绝对路径：可编辑；必须位于所选 Android 项目根目录内。默认使用 app/src/main/res/drawable-xxhdpi。\n"
            "3. 是否转换为 WebP：默认勾选。\n"
            "4. WebP 压缩质量：输入 0–100 的整数，默认 100。\n"
            "5. 蓝湖设计稿完整 HTTPS 链接。\n"
            "6. 本地需求文档绝对路径（PDF、Word、Markdown 或 TXT，必填）。\n"
            "7. 蓝湖分组名称。\n"
            "8. 准确画板名称（留空开发整个分组）。\n\n"
            "提交前请核对项目与画板。此表单只读取本机项目注册表，不访问蓝湖远程数据、不检查 Android 源码，也不导出素材。"
        )
        if input_responses is None:
            if not _mcp_form_capability_available(request_meta):
                return {
                    "status": "unavailable",
                    "error_code": "elicitation_unavailable",
                    "message": "当前 Codex MCP 客户端未声明表单 Elicitation 能力，无法打开原生配置表单。请先更新或启用支持 MCP Form Elicitation 的 Codex 客户端。",
                }
            if _MCP_PROTOCOL_VERSION.get() == "2026-07-28":
                return _mcp_input_required(message, requested_schema)
            response = _mcp_request_form(message, requested_schema, request_meta)
            if response.get("action") == "decline":
                return {
                    "status": "declined",
                    "message": "Codex 客户端拒绝了 Design to Android 配置表单。未访问蓝湖或 Android 项目。",
                }
            if response.get("action") == "cancel":
                return {
                    "status": "cancelled",
                    "message": "用户取消了 Design to Android 配置表单。未访问蓝湖或 Android 项目。",
                }
            content = response.get("content")
        else:
            elicitation_response = input_responses.get("design_task_inputs") if isinstance(input_responses, dict) else None
            if not isinstance(elicitation_response, dict):
                return {"status": "invalid_submission", "errors": ["缺少 Design to Android 表单响应。"]}
            if elicitation_response.get("action") == "decline":
                return {"status": "declined", "message": "Codex 客户端拒绝了 Design to Android 配置表单。未访问蓝湖或 Android 项目。"}
            if elicitation_response.get("action") == "cancel":
                return {"status": "cancelled", "message": "用户取消了 Design to Android 配置表单。未访问蓝湖或 Android 项目。"}
            content = elicitation_response.get("content")
        if not isinstance(content, dict):
            return {"status": "invalid_submission", "errors": ["表单响应缺少字段内容。"]}
        errors = []
        project_root_value = content.get("01_android_project_root")
        project_id = None
        root = None
        if not isinstance(project_root_value, str) or not project_root_value.strip():
            errors.append("Android 项目根目录不能为空。")
        else:
            candidate_root = Path(project_root_value.strip()).expanduser()
            if not candidate_root.is_absolute() or not candidate_root.is_dir():
                errors.append("Android 项目根目录必须是存在的绝对路径。")
            else:
                try:
                    resolved_root = candidate_root.resolve()
                except OSError:
                    resolved_root = None
                matching_projects = [
                    key for key, value in registered.items()
                    if resolved_root is not None and value == resolved_root
                ]
                if not matching_projects:
                    errors.append("Android 项目根目录必须与本机已登记且已授权的项目路径完全一致；新项目请先使用 scripts/manage_projects.py add 注册。")
                elif default_project in matching_projects:
                    project_id = default_project
                    root = registered[project_id]
                elif len(matching_projects) == 1:
                    project_id = matching_projects[0]
                    root = registered[project_id]
                else:
                    errors.append("该 Android 项目根目录对应多个注册别名，无法自动确定项目，请先整理本机项目注册表。")
        image_output_path_value = content.get("02_image_output_path")
        if root is not None:
            initial_default_path = (
                str(default_root / "app" / "src" / "main" / "res" / "drawable-xxhdpi")
                if default_root else ""
            )
            if not isinstance(image_output_path_value, str) or not image_output_path_value.strip():
                image_output_path_value = str(root / "app" / "src" / "main" / "res" / "drawable-xxhdpi")
            elif initial_default_path and image_output_path_value.strip() == initial_default_path and root != default_root:
                image_output_path_value = str(root / "app" / "src" / "main" / "res" / "drawable-xxhdpi")
            try:
                image_output_path, save_dir = _validate_form_image_output_path(root, image_output_path_value)
            except ValueError as exc:
                errors.append(str(exc))
                image_output_path = None
                save_dir = None
        else:
            image_output_path = None
            save_dir = None
        convert_to_webp = content.get("03_convert_to_webp")
        if not isinstance(convert_to_webp, bool):
            errors.append("是否转换为 WebP 必须选择是或否。")
        quality_value = content.get("04_webp_quality")
        if isinstance(quality_value, int) and not isinstance(quality_value, bool):
            webp_quality = quality_value
        elif isinstance(quality_value, str) and quality_value.strip().isdigit():
            webp_quality = int(quality_value.strip())
        else:
            webp_quality = None
        if webp_quality is None or not 0 <= webp_quality <= 100:
            errors.append("WebP 压缩质量必须是 0–100 的整数。")
        try:
            design_url = _validate_form_design_url(content.get("05_design_url"))
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
            design_url = None
        from scripts.design_session import validate_requirements_path
        try:
            requirements_path = validate_requirements_path(content.get("08_requirements_path"))
        except ValueError as exc:
            errors.append(str(exc))
            requirements_path = None
        validated_names = {}
        for field, label in (("06_group_name", "蓝湖分组名称"), ("07_board_name", "准确画板名称")):
            value = content.get(field)
            if field == "07_board_name" and arguments.get("allow_group_scope") is True and (value is None or isinstance(value, str) and not value.strip()):
                validated_names[field] = ""
                continue
            if not isinstance(value, str) or not value.strip() or len(value.strip()) > 256:
                errors.append("%s不能为空且不能超过 256 个字符。" % label)
                validated_names[field] = None
            else:
                validated_names[field] = value.strip()
        if errors:
            return {"status": "invalid_submission", "errors": errors}
        account_id = arguments.get("account_id")
        if account_id is not None:
            try:
                design_config.validate_account_id(account_id)
            except ValueError:
                return {"status": "invalid_account", "message": "当前任务的蓝湖账号 ID 无效，请先重新选择已登记账号。"}
        return {
            "status": "accepted",
            "account_id": account_id,
            "project_id": project_id,
            "project_root": str(root),
            "image_output_path": str(image_output_path),
            "save_dir": save_dir,
            "convert_to_webp": convert_to_webp,
            "webp_quality": webp_quality,
            "design_url": design_url,
            "requirements_path": requirements_path,
            "group_name": validated_names["06_group_name"],
            "board_name": validated_names["07_board_name"],
        }
    except BridgeError as exc:
        return {
            "status": "error",
            "error_code": exc.code,
            "message": str(exc),
        }




def _webcodex_handle(frame):
    try:
        request = _safe_json_loads(frame)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return _rpc_error(None, -32700, "parse error")
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "invalid request")
    request_id = request.get("id")
    if not (isinstance(request_id, str) or type(request_id) in (int, float)):
        return _rpc_error(None, -32600, "invalid request")
    method = request.get("method")
    params = request.get("params") or {}
    if method == "initialize":
        if not isinstance(params, dict) or params.get("protocolVersion") != "webcodex-plugin-v1":
            return _rpc_error(request_id, -32602, "unsupported protocol version")
        return _rpc_result(request_id, {"protocolVersion": "webcodex-plugin-v1"})
    if method == "tools/list":
        return _rpc_result(request_id, {"tools": _PLUGIN_TOOLS})
    if method == "tools/call":
        if not isinstance(params, dict) or not isinstance(params.get("name"), str) or not isinstance(params.get("arguments"), dict):
            return _rpc_error(request_id, -32602, "invalid params")
        try:
            result = _dispatch(params["name"], params["arguments"], "webcodex")
            summary = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": summary[:6000]}],
                "structuredContent": result,
                "isError": False,
            })
        except BridgeError as exc:
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": str(exc)}],
                "structuredContent": {"error_code": exc.code, "message": str(exc)},
                "isError": True,
            })
        except Exception:
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": "蓝湖工具执行失败；详细异常未返回，以避免泄露本机路径或凭据。"}],
                "structuredContent": {"error_code": "internal_error"},
                "isError": True,
            })
    return _rpc_error(request_id, -32601, "method not found")


def _mcp_handle(frame):
    try:
        request = _safe_json_loads(frame)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return _rpc_error(None, -32700, "parse error")
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return _rpc_error(None, -32600, "invalid request")
    method = request.get("method")
    request_id = request.get("id")
    params = request.get("params") or {}
    if request_id is None:
        if method in ("notifications/initialized", "notifications/cancelled", "notifications/progress"):
            return None
        return None
    if method == "server/discover":
        request_meta_valid = _mcp_apply_request_meta(params)
        if _MCP_PROTOCOL_VERSION.get() != "2026-07-28" or not request_meta_valid:
            return _rpc_error(request_id, -32602, "unsupported protocol version")
        return _rpc_result(request_id, {
            "supportedVersions": ["2025-11-25"],
            "capabilities": {"tools": {"listChanged": False}},
            "instructions": _NORMAL_WORKFLOW,
            "ttlMs": 300000,
            "cacheScope": "public",
        })

    if method == "initialize":
        version = params.get("protocolVersion") if isinstance(params, dict) else None
        if version == "2026-07-28":
            return _rpc_error(request_id, -32602, "MCP 2026-07-28 uses per-request metadata and server/discover, not initialize.")
        client_capabilities = params.get("capabilities") if isinstance(params, dict) else None
        _MCP_PROTOCOL_VERSION.set(version if isinstance(version, str) else None)
        _MCP_CLIENT_CAPABILITIES.set(client_capabilities if isinstance(client_capabilities, dict) else {})
        return _rpc_result(request_id, {
            "protocolVersion": version or "2025-03-26",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "design-to-android-lanhu", "version": VERSION},
            "instructions": _NORMAL_WORKFLOW,
        })
    if method == "ping":
        request_meta_valid = _mcp_apply_request_meta(params)
        protocol_version = _MCP_PROTOCOL_VERSION.get()
        if protocol_version is None:
            return _rpc_error(request_id, -32602, "missing MCP protocol metadata or initialization handshake")
        if protocol_version == "2026-07-28" and not request_meta_valid:
            return _rpc_error(request_id, -32602, "MCP 2026-07-28 requests require clientCapabilities metadata")
        return _rpc_result(request_id, {})
    if method == "tools/list":
        request_meta_valid = _mcp_apply_request_meta(params)
        protocol_version = _MCP_PROTOCOL_VERSION.get()
        if protocol_version is None:
            return _rpc_error(request_id, -32602, "missing MCP protocol metadata or initialization handshake")
        if protocol_version == "2026-07-28" and not request_meta_valid:
            return _rpc_error(request_id, -32602, "MCP 2026-07-28 requests require clientCapabilities metadata")
        if protocol_version == "2026-07-28":
            return _rpc_result(request_id, {"tools": _MCP_TOOLS, "ttlMs": 300000, "cacheScope": "public"})
        return _rpc_result(request_id, {"tools": _MCP_TOOLS})
    if method == "tools/call":
        request_meta_valid = _mcp_apply_request_meta(params)
        protocol_version = _MCP_PROTOCOL_VERSION.get()
        if protocol_version is None:
            return _rpc_error(request_id, -32602, "missing MCP protocol metadata or initialization handshake")
        if protocol_version == "2026-07-28" and not request_meta_valid:
            return _rpc_error(request_id, -32602, "MCP 2026-07-28 requests require clientCapabilities metadata")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str) or not isinstance(params.get("arguments") or {}, dict):
            return _rpc_error(request_id, -32602, "invalid params")
        try:
            if params["name"] == "design_collect_task_inputs":
                request_meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else None
                result = _collect_design_task_inputs(
                    params.get("arguments") or {},
                    input_responses=params.get("inputResponses"),
                    request_meta=request_meta,
                )
                if isinstance(result, dict) and result.get("resultType") == "input_required":
                    return _rpc_result(request_id, result)
            else:
                result = _dispatch(params["name"], params.get("arguments") or {}, "mcp")
            text = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": text}],
                "structuredContent": result,
                "isError": False,
            })
        except BridgeError as exc:
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": str(exc)}],
                "structuredContent": {"error_code": exc.code, "message": str(exc)},
                "isError": True,
            })
        except Exception:
            return _rpc_result(request_id, {
                "content": [{"type": "text", "text": "蓝湖工具执行失败；详细异常未返回，以避免泄露本机路径或凭据。"}],
                "structuredContent": {"error_code": "internal_error"},
                "isError": True,
            })
    if method in ("resources/list", "prompts/list"):
        request_meta_valid = _mcp_apply_request_meta(params)
        protocol_version = _MCP_PROTOCOL_VERSION.get()
        if protocol_version is None:
            return _rpc_error(request_id, -32602, "missing MCP protocol metadata or initialization handshake")
        if protocol_version == "2026-07-28":
            if not request_meta_valid:
                return _rpc_error(request_id, -32602, "MCP 2026-07-28 requests require clientCapabilities metadata")
            result = {"resources": []} if method == "resources/list" else {"prompts": []}
            result.update({"ttlMs": 300000, "cacheScope": "public"})
            return _rpc_result(request_id, result)
        return _rpc_result(request_id, {"resources": []} if method == "resources/list" else {"prompts": []})
    return _rpc_error(request_id, -32601, "method not found")


def _serve(mode, input_stream=None, output_stream=None):
    input_stream = input_stream or sys.stdin.buffer
    output_stream = output_stream or sys.stdout.buffer
    handler = _webcodex_handle if mode == "webcodex" else _mcp_handle
    max_output = MAX_PLUGIN_OUTPUT_BYTES if mode == "webcodex" else MAX_MCP_OUTPUT_BYTES
    capabilities_token = _MCP_CLIENT_CAPABILITIES.set({}) if mode == "mcp" else None
    version_token = _MCP_PROTOCOL_VERSION.set(None) if mode == "mcp" else None
    try:
        while True:
            line = input_stream.readline(MAX_FRAME_BYTES + 2)
            if not line:
                return
            complete = line.endswith(b"\n")
            frame = line[:-1] if complete else line
            if complete and frame.endswith(b"\r"):
                frame = frame[:-1]
            if len(frame) > MAX_FRAME_BYTES:
                response = _rpc_error(None, -32600, "input exceeds limit")
            elif not complete:
                response = _rpc_error(None, -32600, "unterminated frame")
            else:
                transport_token = _MCP_TRANSPORT.set((input_stream, output_stream)) if mode == "mcp" else None
                try:
                    response = handler(frame)
                finally:
                    if transport_token is not None:
                        _MCP_TRANSPORT.reset(transport_token)
            if response is None:
                continue
            encoded = json.dumps(response, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            if len(encoded) > max_output:
                encoded = json.dumps(
                    _rpc_error(None, -32600, "response exceeds limit"),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            output_stream.write(encoded + b"\n")
            output_stream.flush()
            if not complete:
                return
    finally:
        if capabilities_token is not None:
            _MCP_CLIENT_CAPABILITIES.reset(capabilities_token)
        if version_token is not None:
            _MCP_PROTOCOL_VERSION.reset(version_token)


def _self_test():
    parsed = parse_lanhu_url(
        "https://lanhuapp.com/web/#/item/project/stage?tid=11111111-1111-4111-8111-111111111111&pid=22222222-2222-4222-8222-222222222222"
    )
    assert parsed["project_id"] == "22222222-2222-4222-8222-222222222222"
    assert parsed["team_id"] == "11111111-1111-4111-8111-111111111111"
    color = _parse_color({"value": "rgba(17,34,51,0.5)", "swatchName": "primary"})
    assert color and color["hex"] == "#11223380" and color["name"] == "primary"
    layers = _flatten_sketch([
        {"id": "root", "name": "页面", "type": "group", "left": 0, "top": 0, "width": 375, "height": 812, "opacity": 100, "index": 0},
        {"id": "title", "parentID": "root", "name": "标题", "type": "text", "left": 16, "top": 20, "width": 120, "height": 24, "opacity": 100, "index": 1, "font": {"content": "会员中心", "size": 18, "font": "PingFang SC", "fontWeight": "semibold", "color": {"value": "#112233"}}},
    ])
    assert len(layers) == 2
    assert layers[1]["parent_id"] == "root"
    assert layers[1]["bounds_px"]["width"] == 120
    assert layers[1]["text"]["font_size_px"] == 18
    assert layers[1]["text"]["font_weight"] == "600"
    assert _detect_extension(b"\x89PNG\r\n\x1a\nrest", "webp") == "png"
    assert _detect_extension(b"RIFF0000WEBPdata", "png") == "webp"
    print("self-test passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("mcp", "webcodex"), default="mcp")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        _self_test()
        return 0
    try:
        _serve(args.mode)
        return 0
    except (BrokenPipeError, OSError):
        sys.stderr.write("lanhu-bridge: protocol stream closed\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
