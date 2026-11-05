#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Register and select local Android projects for Design to Android."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import design_config
from scripts import install_codex


def _project_roots(projects):
    roots = []
    for item in projects:
        if item["exists"]:
            root = Path(item["root"]).resolve()
            if root not in roots:
                roots.append(root)
    return roots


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
            design_config.set_default_android_project(args.id)
            print("默认 Android 项目已切换为：%s" % args.id)
            return 0

        if args.action == "add":
            project_id = design_config.validate_project_id(args.id)
            root = Path(args.root).expanduser()
            if not root.is_absolute() or not root.is_dir():
                raise ValueError("Android 项目根目录必须是已存在的绝对路径。")
            root = root.resolve()
            existing = {item["project_id"]: item for item in design_config.load_android_projects()}
            if project_id in existing and Path(existing[project_id]["root"]).resolve() != root and not args.replace:
                raise ValueError("该别名已指向另一个目录；如确实要更改，请显式添加 --replace。")
            projects = design_config.load_android_projects()
            roots = [Path(item["root"]).resolve() for item in projects if item["project_id"] != project_id and item["exists"]]
            if root not in roots:
                roots.append(root)
            install_codex._replace_mcp_allowed_roots(_repo_root(), roots, _config_path(), True)
            if args.dry_run:
                print("DRY RUN：将登记 %s -> %s。" % (project_id, root))
                print("DRY RUN：将 MCP 允许列表更新为 %s。" % roots)
                return 0
            design_config.register_android_project(project_id, root, set_default=args.default)
            install_codex._replace_mcp_allowed_roots(_repo_root(), roots, _config_path(), False)
            print("Android 项目登记成功：%s" % project_id)
            print("项目根目录：%s" % root)
            print("图片目录（自动推导）：%s" % (root / "app" / "src" / "main" / "res" / "drawable-xxhdpi"))
            print("MCP 路径授权已更新；重启 Codex 后生效。")
            return 0

        if args.action == "remove":
            project_id = design_config.validate_project_id(args.id)
            projects = design_config.load_android_projects()
            existing = next((item for item in projects if item["project_id"] == project_id), None)
            if existing is None:
                raise ValueError("未登记 Android 项目：%s" % project_id)
            if existing["is_default"]:
                raise ValueError("当前默认项目不能直接删除，请先切换默认项目。")
            roots = [Path(item["root"]).resolve() for item in projects if item["project_id"] != project_id and item["exists"]]
            install_codex._replace_mcp_allowed_roots(_repo_root(), roots, _config_path(), True)
            if args.dry_run:
                print("DRY RUN：将移除项目登记 %s -> %s。" % (project_id, existing["root"]))
                print("DRY RUN：将 MCP 允许列表更新为 %s。" % roots)
                return 0
            install_codex._replace_mcp_allowed_roots(_repo_root(), roots, _config_path(), False)
            design_config.remove_android_project(project_id)
            print("已移除项目登记并撤销 MCP 路径授权：%s" % project_id)
            print("Android 项目目录和其中的任何文件均未删除。")
            return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print("操作失败：" + str(exc))
        return 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())