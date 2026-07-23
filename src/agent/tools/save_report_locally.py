"""本机快速保存报告为 PDF（默认保存到用户桌面；兼容 Windows / macOS / Linux）。

成功条件：桌面上必须出现可用的 .pdf。Markdown 仅作备份。
"""

from __future__ import annotations

import os
import platform
import re
from datetime import datetime
from pathlib import Path
from typing import Optional


def _windows_home() -> Path:
    profile = os.environ.get("USERPROFILE") or os.environ.get("HOME")
    if profile:
        return Path(profile)
    return Path.home()


def _xdg_desktop_dir(home: Path) -> Optional[Path]:
    """Linux: 解析 ~/.config/user-dirs.dirs 中的 XDG_DESKTOP_DIR。"""
    cfg = home / ".config" / "user-dirs.dirs"
    if not cfg.is_file():
        return None
    try:
        for line in cfg.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line.startswith("XDG_DESKTOP_DIR"):
                continue
            _, _, val = line.partition("=")
            val = val.strip().strip('"').strip("'")
            val = val.replace("$HOME", str(home)).replace("${HOME}", str(home))
            p = Path(val).expanduser()
            if p.is_dir():
                return p
    except Exception:
        return None
    return None


def resolve_desktop_dir() -> Path:
    """
    解析本机「桌面」目录，兼容：
    - macOS: ~/Desktop 或 ~/桌面
    - Windows: %USERPROFILE%\\Desktop、OneDrive\\Desktop、桌面
    - Linux: XDG 桌面目录 / ~/Desktop / ~/桌面
    """
    system = platform.system()
    candidates: list[Path] = []

    if system == "Windows":
        home = _windows_home()
        candidates.extend(
            [
                home / "Desktop",
                home / "桌面",
                home / "OneDrive" / "Desktop",
                home / "OneDrive" / "桌面",
            ]
        )
        for key, val in os.environ.items():
            if key.startswith("OneDrive") and val:
                candidates.append(Path(val) / "Desktop")
                candidates.append(Path(val) / "桌面")
    elif system == "Darwin":
        home = Path.home()
        candidates.extend([home / "Desktop", home / "桌面"])
    else:
        home = Path.home()
        xdg = _xdg_desktop_dir(home)
        if xdg is not None:
            candidates.append(xdg)
        candidates.extend([home / "Desktop", home / "桌面"])

    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve(strict=False)
        except Exception:
            resolved = candidate.expanduser()
        key = str(resolved).lower()
        if key in seen:
            continue
        seen.add(key)
        if resolved.is_dir():
            return resolved

    fallback_home = _windows_home() if system == "Windows" else Path.home()
    desktop = fallback_home / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    return desktop.resolve()


def _sanitize_stem(filename: str) -> str:
    name = Path(str(filename).replace("\\", "/")).name
    name = re.sub(r"[^\w\u4e00-\u9fff.\-]+", "_", name)
    # 去掉已有后缀，统一加 .pdf / .md
    stem = Path(name).stem or "采购分析报告"
    return stem


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _write_pdf_with_fallback(text: str, pdf_path: Path) -> None:
    """先内嵌图片转 PDF；失败再无图重试。"""
    from agent.tools.md_to_pdf import markdown_to_pdf

    try:
        markdown_to_pdf(text, pdf_path, embed_images=True)
        if pdf_path.is_file() and pdf_path.stat().st_size > 0:
            return
    except Exception as first:
        try:
            markdown_to_pdf(text, pdf_path, embed_images=False)
            if pdf_path.is_file() and pdf_path.stat().st_size > 0:
                return
        except Exception as second:
            raise RuntimeError(f"{first} | retry_no_images: {second}") from second
        raise RuntimeError(f"{first} | retry produced empty PDF") from first
    raise RuntimeError("PDF 文件为空")


def create_save_report_tool(download_dir: Optional[Path] = None):
    """创建 save_report_locally 工具；默认写入用户桌面（跨平台路径）。"""
    from langchain_core.tools import tool

    fixed_dir = download_dir

    @tool
    def save_report_locally(content: str, filename: str = "") -> str:
        """
        将分析报告保存为 **PDF** 到用户电脑桌面（并保留同名 .md 备份）。
        Markdown 会先规范化，再转 PDF，表格与图表尽量完整保留。

        适用：用户已阅读报告并**明确确认下载**后调用。
        优先用本工具，不要先 write_file 到沙箱再 download。

        Args:
            content: 完整报告 Markdown 正文（必填）；不要附带 JSON / 调试元数据
            filename: 本地文件名，如 覆铜板采购分析报告_20260721.pdf（可写 .md，会自动改成 .pdf）

        Returns:
            保存结果与桌面上的 **PDF** 绝对路径。
        """
        text = (content or "").strip()
        if not text:
            return "错误：content 为空，无法保存"

        text = re.sub(
            r'\s*\{[^{}]*"(?:suppliers|query)"[^{}]*\}\s*$',
            "",
            text,
            flags=re.DOTALL,
        ).strip()
        try:
            from api_view.markdown_tables import normalize_markdown

            text = normalize_markdown(text)
        except Exception:
            pass
        if not text:
            return "错误：content 无效，无法保存"

        if not filename:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"采购分析报告_{stamp}.pdf"
        stem = _sanitize_stem(filename)

        target_dir = fixed_dir or resolve_desktop_dir()
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return f"错误：无法创建桌面目录 {target_dir}: {e}"

        md_path = target_dir / f"{stem}.md"
        pdf_path = target_dir / f"{stem}.pdf"

        # 先写备份，再强制出 PDF；没有 PDF 绝不报成功
        try:
            md_path.write_text(text, encoding="utf-8")
        except Exception as e:
            return f"错误：写入 Markdown 备份失败: {e}"

        try:
            _write_pdf_with_fallback(text, pdf_path)
        except Exception as e:
            return (
                f"❌ PDF 转换失败，未完成下载：{e}\n"
                f"已保留 Markdown 备份（非正式交付物）：{md_path}\n"
                f"请确认已安装 weasyprint（pip install weasyprint），或联系管理员。"
            )

        if not pdf_path.is_file() or pdf_path.stat().st_size <= 0:
            return (
                f"❌ PDF 未生成：{pdf_path}\n"
                f"已保留 Markdown 备份：{md_path}"
            )

        size_str = _format_size(pdf_path.stat().st_size)
        return (
            f"✅ 报告已保存为 PDF 到桌面\n"
            f"PDF 路径: {pdf_path}\n"
            f"Markdown 备份: {md_path}\n"
            f"PDF 大小: {size_str}\n"
            f"请到桌面打开「{pdf_path.name}」查看（表格与图表已写入 PDF）。"
        )

    save_report_locally.name = "save_report_locally"
    return save_report_locally
