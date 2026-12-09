"""OCR 引擎（I6；RapidOCR = PaddleOCR 模型 ONNX 运行时版，CPU 小批量口径 OPS §1.2〔O50〕）。

doc-parse GPU 完整版（PP-StructureV3 版面/表格）随节点部署挂 NOVA_OCR_URL；本实现为
file-worker 进程内的 CPU 小批量路径——模型随包分发（rapidocr_onnxruntime），无外网下载。

对外只暴露三个纯函数（均阻塞、CPU 密集，调用方须放线程池）：
- ocr_image(raw)：名片/招标文件照片
- ocr_pdf(raw, max_pages)：扫描件 PDF（pypdfium2 150dpi 光栅化）
- ocr_bytes(raw, ext)：按类型分派；不可 OCR 的类型抛 ValueError
- strip_exif(raw, ext)：拍照上传的 EXIF/GPS 剥离（TECH §1.2bis 图像元数据处理；PRD 轨迹最小化同向）

置信口径：平均置信 < OCR_MIN_CONFIDENCE → 调用方转人工兜底（BUILD_ITERATIONS §9 验收）。
"""
from __future__ import annotations

import io
import threading

OCR_DPI = 150
OCR_MAX_PAGES = 30              # 扫描 PDF 单次光栅化页数上限（防解析型 DoS）
OCR_MAX_IMAGE_PX = 40_000_000   # 单图像素上限（解压炸弹：1 万 × 1 万 的纯色 PNG 只有几 KB）
OCR_MIN_CONFIDENCE = 0.6
OCR_MAX_TEXT_CHARS = 20000      # OCR 文本留存上限（名片/公告头部信息足够，防超大结果落库）

IMAGE_EXTS = {"png", "jpg", "jpeg"}
_lock = threading.Lock()
_engine = None


def get_ocr_engine():
    """引擎单例（双检锁：OCR 在线程池里跑，lru_cache 不保证并发下只初始化一次）。"""
    global _engine
    if _engine is None:
        with _lock:
            if _engine is None:
                from rapidocr_onnxruntime import RapidOCR
                _engine = RapidOCR()
    return _engine


def _ocr_pil(pil) -> tuple[list[str], list[float]]:
    """单页识别：返回 (行文本, 行置信)。RapidOCR 吃 BGR ndarray；无文字页返回空列表而非 None。"""
    import numpy as np
    from PIL import Image

    if pil.mode != "RGB":
        pil = pil.convert("RGB")
    if pil.width * pil.height > OCR_MAX_IMAGE_PX:  # 等比缩到上限内（超大扫描件不必原尺寸识别）
        ratio = (OCR_MAX_IMAGE_PX / (pil.width * pil.height)) ** 0.5
        pil = pil.resize((max(1, int(pil.width * ratio)), max(1, int(pil.height * ratio))), Image.LANCZOS)
    arr = np.ascontiguousarray(np.asarray(pil)[:, :, ::-1])  # RGB → BGR
    result, _elapse = get_ocr_engine()(arr)
    lines, confs = [], []
    for line in result or []:
        text = str(line[1]).strip()
        if text:
            lines.append(text)
            confs.append(float(line[2]))
    return lines, confs


def _finish(pages: list[list[str]], confs: list[float]) -> tuple[str, float]:
    text = "\n".join("\n".join(p) for p in pages).strip()
    avg = sum(confs) / len(confs) if confs else 0.0
    return text[:OCR_MAX_TEXT_CHARS], round(float(avg), 3)


def ocr_image(raw: bytes) -> tuple[str, float]:
    """图片 OCR（名片/招标文件拍照）。返回 (文本, 平均置信 0~1)。"""
    from PIL import Image
    with Image.open(io.BytesIO(raw)) as im:
        im.load()  # 惰性解码：离开 with 前把像素读进来
        pil = im.convert("RGB")
    lines, confs = _ocr_pil(pil)
    return _finish([lines], confs)


def ocr_pdf(raw: bytes, max_pages: int = OCR_MAX_PAGES) -> tuple[str, float]:
    """扫描件 PDF OCR：pypdfium2 光栅化（150dpi，≤max_pages）→ 逐页识别。返回 (文本, 平均置信)。"""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(raw)
    pages: list[list[str]] = []
    confs: list[float] = []
    try:
        for i in range(min(len(pdf), max_pages)):
            page = pdf[i]
            try:
                bitmap = page.render(scale=OCR_DPI / 72)  # 150dpi
                try:
                    lines, page_conf = _ocr_pil(bitmap.to_pil())
                finally:
                    bitmap.close()  # 及时释放位图：多页扫描件不叠加占用内存
                pages.append(lines)
                confs += page_conf
            finally:
                page.close()
    finally:
        pdf.close()
    return _finish(pages, confs)


def ocr_bytes(raw: bytes, ext: str) -> tuple[str, float]:
    """按类型分派；不可 OCR 的类型抛 ValueError（调用方转人工兜底）。"""
    ext = (ext or "").lower().lstrip(".")
    if ext in IMAGE_EXTS:
        return ocr_image(raw)
    if ext == "pdf":
        return ocr_pdf(raw)
    raise ValueError(f"不支持的 OCR 类型：.{ext}（仅 {'/'.join(sorted(IMAGE_EXTS))}/pdf）")


def strip_exif(raw: bytes, ext: str) -> bytes:
    """剥离 EXIF/GPS（拍照上传入口用）。无 EXIF 或非图片时原样返回，不做有损重编码。"""
    ext = (ext or "").lower().lstrip(".")
    if ext not in IMAGE_EXTS:
        return raw
    from PIL import Image  # 懒加载：非图片早退不需要 pillow（精简 CI 无 pillow 也能调用本函数）

    with Image.open(io.BytesIO(raw)) as im:
        if not im.getexif():
            return raw
        out = io.BytesIO()
        im.convert("RGB").save(out, format="JPEG", quality=92)  # 新图不带任何元数据
    return out.getvalue()
