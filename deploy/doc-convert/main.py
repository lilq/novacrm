"""doc-convert 服务（I6；TECH §1.2bis 契约：convert(in_file, out_mime=pdf, timeout=90s,
fonts_required=[清单指纹])——字体缺失即失败返回 fonts_missing，不产出「版式差不多」的 PDF；
扩容方向是加 CPU 副本而不是放宽 fonts_required。LibreOffice profile 每任务独立临时目录，用后即焚。

并发：soffice 是阻塞子进程——用 asyncio 子进程 API + 信号量（= CPU 核数 ÷ 2），
此前 subprocess.run 直接跑在事件循环里，一个 90s 转换会把整个服务卡死（健康探针超时连锁重启）。
"""
from __future__ import annotations

import asyncio
import base64
import subprocess
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

app = FastAPI(title="doc-convert", docs_url=None, redoc_url=None)

FONTS_BASELINE = Path("/app/fonts_baseline.txt")
MAX_IN_BYTES = 200 * 1024 * 1024  # 标书包口径
CONVERT_TIMEOUT_S = 90


def _fonts() -> list[str]:
    return FONTS_BASELINE.read_text().splitlines() if FONTS_BASELINE.exists() else []


def _fonts_missing(required: list[str]) -> list[str]:
    installed = "\n".join(_fonts()).lower()
    return [f for f in required if f and f.strip().lower() not in installed]


_nproc = int(subprocess.run(["nproc", "--all"], capture_output=True, text=True).stdout.strip() or 2)
_convert_sem = asyncio.Semaphore(max(_nproc // 2, 1))


@app.get("/healthz")
async def healthz() -> dict:
    """探活（compose healthcheck 用；不触发 soffice 冷启动）。"""
    return {"status": "ok", "fonts": len(_fonts())}


@app.post("/convert")
async def convert(file: UploadFile = File(...),
                  out_mime: str = Form("application/pdf"),
                  fonts_required: str = Form("")) -> dict:
    """DOCX→PDF（唯一允许路径；TXT/RTF→PDF 同引擎，仅供分册快照预览）。"""
    if out_mime != "application/pdf":
        raise HTTPException(status_code=422, detail={"code": "CONVERT.MIME", "errors": [f"仅支持输出 application/pdf（收到 {out_mime}）"]})
    raw = await file.read()
    if not raw or len(raw) > MAX_IN_BYTES:
        raise HTTPException(status_code=422, detail={"code": "CONVERT.SIZE", "errors": ["空文件或超 200MB"]})

    # fonts_required：逗号分隔字族；缺失即失败——不产出版式漂移的 PDF（〔T101〕交付级风险）
    required = [f.strip() for f in (fonts_required or "").split(",") if f.strip()]
    missing = _fonts_missing(required)
    if missing:
        raise HTTPException(status_code=422, detail={"code": "fonts_missing", "errors": [f"缺少字体：{', '.join(missing)}"]})

    name = (file.filename or "in.docx")
    suffix = Path(name).suffix.lower()
    if suffix not in (".docx", ".txt", ".rtf"):
        raise HTTPException(status_code=422, detail={"code": "CONVERT.TYPE", "errors": [f"仅支持 docx/txt/rtf（收到 {suffix}）"]})

    # LibreOffice profile 每任务独立临时目录，用后即焚（§1.2bis）；并发 = CPU 核数 ÷ 2
    async with _convert_sem:
        return await _do_convert(suffix, raw)


async def _do_convert(suffix: str, raw: bytes) -> dict:
    with tempfile.TemporaryDirectory(prefix="conv-") as td:
        src = Path(td) / f"in{suffix}"
        src.write_bytes(raw)
        outdir = Path(td) / "out"
        outdir.mkdir()
        try:
            proc = await asyncio.create_subprocess_exec(
                "soffice", "--headless", f"-env:UserInstallation=file://{td}/profile",
                "--convert-to", "pdf", "--outdir", str(outdir), str(src),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=CONVERT_TIMEOUT_S)
        except asyncio.TimeoutError:
            # 超时必须杀进程：LibreOffice 孤儿进程会吃满 CPU 并锁下一个 profile
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            raise HTTPException(status_code=504, detail={"code": "CONVERT.TIMEOUT",
                                                         "errors": [f"转换超时（>{CONVERT_TIMEOUT_S}s）"]}) from None
        pdf = outdir / "in.pdf"
        if proc.returncode != 0 or not pdf.exists():
            raise HTTPException(status_code=422, detail={"code": "CONVERT.FAILED",
                                                         "errors": [stderr.decode("utf-8", "replace")[:300] or "soffice 转换失败"]})
        data = pdf.read_bytes()
    return {"code": "OK", "mime": "application/pdf", "size": len(data),
            "data_b64": base64.b64encode(data).decode()}
