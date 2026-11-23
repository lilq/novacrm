# doc-convert（I6；TECH §1.2bis〔T101〕：DOCX→PDF 唯一允许路径——LibreOffice headless 独立进程）
# 无出网路由、无业务库凭据（SECURITY §7.3/§7.4）；并发上限 = CPU 核数 ÷ 2（SOFFICE 并发闸在 app 内）
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# libreoffice-writer（DOCX 引擎）+ fonts-noto-cjk（中文版式保真）+ fontconfig（fc-list 字体清单）
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-writer fontconfig fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN pip install fastapi uvicorn python-multipart structlog

COPY main.py .
# 字体清单指纹（启动时生成；convert(fonts_required=[...]) 与之比对，缺失即 fonts_missing）
RUN fc-list : family | sort -u > /app/fonts_baseline.txt

EXPOSE 8092
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8092"]
