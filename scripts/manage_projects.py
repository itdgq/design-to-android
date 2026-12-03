#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Register and select local Android projects for Design to Android."""

import argparse
from contextlib import nullcontext
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import design_config
from scripts import design_session, install_codex


def _config_path():
    return install_codex._codex_home() / "config.toml"


def _repo_root():
    return Path(__file__).resolve().parents[1]


def _print_projects():
    projects = design_config.load_android_projects()
    if not projects:
        print("尚未登记 Android 项目。")
        return
    print("本机 Android 项目：")
    for item in projects:
        image_path = Path(item["root"]) / "app" / "src" / "main" / "res" / "drawable-xxhdpi"
        status = "目录存在" if item["exists"] else "目录不存在"
        default_mark = " [默认]" if item["is_default"] else ""
        print("  %s%s" % (item["project_id"], default_mark))
        print("    根目录：%s" % item["root"])
        print("    图片目录：%s" % image_path)
        print("    状态：%s" % status)


def change_project(project_id, new_root=None, *, replace=False, set_default=False,
                   allow_default_removal=False, expected_root=None, dry_run=False):
    """在任务确认共用的锁内更新登记、目标目录授权和已移除项目的表单记录。"""
    project_id = design_config.validate_project_id(project_id)
    if new_root is not None:
        new_root = Path(new_root).expanduser()
        if not new_root.is_absolute() or not new_root.is_dir():
            raise ValueError("Android 项目根目录必须是已存在的绝对路径。")
        new_root = new_root.resolve()

    with nullcontext() if dry_run else design_session._session_lock():
        projects = design_config.load_android_projects()
        existing = next((item for item in projects if item["project_id"] == project_id), None)
        old_root = Path(existing["root"]).resolve() if existing and Path(existing["root"]).is_absolute() else None
        if new_root is None:
            if existing is None:
                raise ValueError("未登记 Android 项目：%s" % project_id)
            if expected_root is not None and expected_root != old_root:
                raise ValueError("项目根目录与打开窗口时不一致，拒绝删除。")
            if existing["is_default"] and not allow_default_removal:
                raise ValueError("当前默认项目不能直接删除，请先切换默认项目。")
        elif existing is not None and new_root != old_root and not replace:
            raise ValueError("该别名已指向另一个目录；如确实要更改，请显式添加 --replace。")

        revoke = None
        if old_root is not None and old_root != new_root and not any(
            item["project_id"] != project_id and Path(item["root"]).is_absolute()
            and Path(item["root"]).resolve() == old_root for item in projects
        ):
            revoke = old_root
        with design_config.confirmation_transaction():
            install_codex._replace_mcp_allowed_roots(
                _repo_root(), [new_root] if new_root is not None else [], _config_path(), dry_run,
                merge=True, remove_root=revoke,
            )
            if not dry_run:
                if new_root is None:
                    design_config.remove_android_project(project_id, allow_default=allow_default_removal)
                    design_config.remove_project_preferences(project_id)
                else:
                    design_config.register_android_project(project_id, new_root, set_default=set_default)
    return new_root if new_root is not None else old_root


def main(argv=None):
    parser = argparse.ArgumentParser(description="在本机登记、切换和移除 Android 项目，不修改 Android 源码。")
    subparsers = parser.add_subparsers(dest="action", required=True)

    add_parser = subparsers.add_parser("add", help="登记一个 Android 项目并加入 MCP 写入允许列表。")
    add_parser.add_argument("--id", required=True, help="项目别名，例如 hemachangting。")
    add_parser.add_argument("--root", required=True, help="项目根目录绝对路径。")
    add_parser.add_argument("--default", action="store_true", help="将该项目设为默认项目。")
    add_parser.add_argument("--replace", action="store_true", help="允许将已登记别名改指向另一个目录。")
    add_parser.add_argument("--dry-run", action="store_true", help="只预览，不写入注册表或 Codex 配置。")

    remove_parser = subparsers.add_parser("remove", help="移除登记并撤销该 Android 项目的 MCP 路径授权。")
    remove_parser.add_argument("--id", required=True, help="要移除的项目别名。")
    remove_parser.add_argument("--dry-run", action="store_true", help="只预览，不执行修改。")

    default_parser = subparsers.add_parser("set-default", help="切换默认 Android 项目。")
    default_parser.add_argument("--id", required=True, help="项目别名。")

    subparsers.add_parser("list", help="列出本机已登记的 Android 项目。")
    args = parser.parse_args(argv)

    try:
        if args.action == "list":
            _print_projects()
            return 0

        if args.action == "set-default":
            with design_session._session_lock():
                design_config.set_default_android_project(args.id)
            print("默认 Android 项目已切换为：%s" % args.id)
            return 0

        if args.action == "add":
            project_id = args.id
            root = change_project(project_id, args.root, replace=args.replace, set_default=args.default, dry_run=args.dry_run)
            if args.dry_run:
                print("DRY RUN：将登记 %s -> %s。" % (project_id, root))
                return 0
            print("Android 项目登记成功：%s" % project_id)
            print("项目根目录：%s" % root)
            print("图片目录（自动推导）：%s" % (root / "app" / "src" / "main" / "res" / "drawable-xxhdpi"))
            print("MCP 路径授权已更新；重启 Codex 后生效。")
            return 0

        if args.action == "remove":
            project_id = args.id
            root = change_project(project_id, dry_run=args.dry_run)
            if args.dry_run:
                print("DRY RUN：将移除项目登记及其表单设置：%s -> %s。" % (project_id, root))
                return 0
            print("已移除项目登记和表单设置，并更新对应的 MCP 路径授权：%s" % project_id)
            print("Android 项目目录和其中的任何文件均未删除。")
            return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print("操作失败：" + str(exc))
        return 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())