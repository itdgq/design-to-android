#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Manage per-user Lanhu accounts and securely import Cookie credentials."""

import argparse
from getpass import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import design_config


def _read_clipboard():
    if sys.platform != "darwin":
        raise RuntimeError("剪贴板模式仅支持 macOS。")
    try:
        result = subprocess.run(
            ["/usr/bin/pbpaste"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        raise RuntimeError("无法读取 macOS 剪贴板，请确认已复制 Cookie 后重试。")
    value = result.stdout.strip()
    if not value:
        raise RuntimeError("剪贴板为空，请先在已登录蓝湖的浏览器中复制 Cookie。")
    return value


def _parse_cookie(value):
    value = value.strip()
    lines = value.splitlines()
    cookie_line = next(
        (line.strip() for line in lines if line.lstrip().lower().startswith("cookie:")),
        None,
    )
    if cookie_line is not None:
        value = cookie_line.split(":", 1)[1].strip()
    elif value.lower().startswith("cookie:"):
        value = value.split(":", 1)[1].strip()

    cookies = {}
    for part in value.split(";"):
        part = part.strip()
        if "=" in part:
            key, _, item = part.partition("=")
            cookies[key.strip()] = item.strip()
    return cookies


def _save_cookie(cookies, account_id, label=None, set_default=False):
    target = design_config.register_lanhu_account(account_id, label, set_default)
    return _write_cookie_file(cookies, target)


def _write_cookie_file(cookies, target):
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError("凭据路径是符号链接，拒绝写入。")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = "session=%s; user_token=%s" % (
        cookies["session"],
        cookies["user_token"],
    )
    fd, temp_path = tempfile.mkstemp(prefix=".cookie-", dir=str(target.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        design_config.replace_config_file(temp_path, target)
        os.chmod(str(target), 0o600)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
    return target


def parse_form_cookie(value):
    if not isinstance(value, str) or len(value) > 65536:
        raise ValueError("蓝湖 Cookie 格式无效或内容过长。")
    cookies = _parse_cookie(value)
    if any(not cookies.get(key) or any(c in cookies[key] for c in ("\r", "\n", "\0"))
           for key in ("session", "user_token")):
        raise ValueError("蓝湖 Cookie 缺少有效的 session 或 user_token，请复制完整请求 Cookie。")
    return {key: cookies[key] for key in ("session", "user_token")}


def save_existing_account_cookie(cookies, account_id):
    """仅更新用户在窗口所选账号的凭据，不更改登记、名称或默认值。"""
    if account_id not in {x["account_id"] for x in design_config.load_lanhu_accounts()}:
        raise ValueError("所选蓝湖账号未登记。")
    return _write_cookie_file(cookies, design_config.lanhu_cookie_path(account_id))


def _print_accounts():
    accounts = design_config.load_lanhu_accounts()
    if not accounts:
        print("尚未导入蓝湖账号。")
        return 0
    print("本机蓝湖账号（不会读取或显示 Cookie 内容）：")
    for item in accounts:
        default_mark = " [默认]" if item["is_default"] else ""
        state = "凭据文件存在" if item["cookie_configured"] else "尚未导入凭据"
        legacy_mark = " [旧版兼容]" if item["legacy"] else ""
        print("  %s — %s%s%s：%s" % (
            item["account_id"],
            item["label"],
            default_mark,
            legacy_mark,
            state,
        ))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="在本机安全管理多个蓝湖账号。")
    parser.add_argument("--clipboard", action="store_true", help="从 macOS 剪贴板读取 Cookie，不回显内容。")
    parser.add_argument("--account-id", help="账号唯一标识，例如 work 或 client_a；默认 default。")
    parser.add_argument("--label", help="账号显示名称，不包含任何凭据。")
    parser.add_argument("--set-default", action="store_true", help="导入后将该账号设为默认账号。")
    parser.add_argument("--list-accounts", action="store_true", help="列出本机已登记账号，不显示 Cookie。")
    parser.add_argument("--set-default-account", metavar="ACCOUNT_ID", help="切换默认蓝湖账号。")
    parser.add_argument("--remove-account", metavar="ACCOUNT_ID", help="删除指定账号及其本机 Cookie 文件。")
    args = parser.parse_args(argv)

    actions = sum(bool(value) for value in (
        args.list_accounts,
        args.set_default_account,
        args.remove_account,
    ))
    if actions > 1 or (actions and (args.account_id or args.label or args.clipboard or args.set_default)):
        parser.error("账号查询/切换/删除命令不能与 Cookie 导入参数同时使用。")

    try:
        if args.list_accounts:
            return _print_accounts()
        if args.set_default_account:
            design_config.set_default_lanhu_account(args.set_default_account)
            print("默认蓝湖账号已切换为：%s" % args.set_default_account)
            return 0
        if args.remove_account:
            directory = design_config.remove_lanhu_account(args.remove_account)
            if directory.is_symlink():
                raise RuntimeError("账号目录是符号链接，拒绝删除。")
            if directory.exists():
                shutil.rmtree(directory)
            print("已删除本机账号及其 Cookie 文件：%s" % args.remove_account)
            return 0
    except (OSError, ValueError) as exc:
        print("操作失败：" + str(exc))
        return 2

    account_id = args.account_id or "default"
    label = args.label or account_id
    if args.clipboard:
        print("正在从本机剪贴板安全读取 Cookie（不会显示内容）...")
        try:
            value = _read_clipboard()
        except RuntimeError as exc:
            print("导入失败：" + str(exc))
            return 2
    else:
        print("请在蓝湖已登录的浏览器开发者工具中复制请求 Cookie。")
        print("只在本机此终端粘贴；不要把 Cookie 发给 ChatGPT、Codex 对话或他人。")
        value = getpass("Cookie（隐藏输入）: ")

    cookies = _parse_cookie(value)
    if not cookies.get("session") or not cookies.get("user_token"):
        print("导入失败：未找到完整的 session 和 user_token。请复制完整 Cookie 请求标头后重试。")
        return 2

    try:
        target = _save_cookie(cookies, account_id, label, args.set_default)
    except (OSError, ValueError) as exc:
        print("导入失败：本机凭据文件写入失败，请检查 ~/.design-to-android 目录权限。")
        print("错误类型：%s" % type(exc).__name__)
        return 2

    print("导入成功。账号：%s；凭据已保存到本机权限受限文件，未回显任何 Cookie 内容。" % account_id)
    print("凭据文件：%s" % target)
    print("下一步：在 Codex 中调用 lanhu_auth_status，并传入 account_id=%s 验证登录状态。" % account_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
