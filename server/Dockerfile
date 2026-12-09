# NovaCRM api / worker-interactive 镜像（Python 3.12，TECH §1.2）
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# curl 供 G0-1 机检（docker exec worker curl https://任意外网 必须失败）；
# libpq 由 psycopg[binary] 自带，无需系统包
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
# rapidocr 会传递安装 opencv-python（GUI 版，需 libxcb 等 X11 库）——slim 镜像改用 headless 版。
# 关键：① 先升级 pip（基础镜像自带 pip 偏旧，回溯能力不足会把可解析依赖误判为 ResolutionImpossible）；
#       ② 用 && 串联，任一步失败都让构建失败（此前用 `;` 把 pip 安装失败掩盖成“构建成功”→ 产出缺依赖的坏镜像）。
RUN python -m pip install --upgrade pip \
 && pip install -r requirements.txt \
 && (pip uninstall -y opencv-python opencv-python-qt5 2>/dev/null || true) \
 && pip install --no-cache-dir opencv-python-headless

COPY . .

RUN chmod +x entrypoint.sh
# 健康检查用
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
