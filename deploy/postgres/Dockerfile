# NovaCRM postgres-primary 镜像
# 基座：pgvector/pgvector:pg19（PG19 + pgvector 0.8+，PostgreSQL License；2026-12 中间件升级，见
# docs/review/NovaCRM_本地全功能部署模型与中间件选型方案_20261207.md §6）
# 附加：pg_jieba 中文分词（BSD-3-Clause，一期定案，TECH 〔T63〕；失败按判据切 PGroonga）
# 构建即 GATE-0 的 pg_jieba@PG19 可编译 spike（BUILD_ITERATIONS §3 I0）。
FROM pgvector/pgvector:pg19

ARG PG_JIEBA_REF=v2.0.1

RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential cmake git ca-certificates postgresql-server-dev-19 \
 && rm -rf /var/lib/apt/lists/*

# pg_jieba 源码与 cppjieba 子模块按 ref 钉扎，构建后清理源码（镜像不含编译链依赖以外的内容）
RUN git clone --recursive --depth 1 --branch "${PG_JIEBA_REF}" https://github.com/jaiminpan/pg_jieba.git /tmp/pg_jieba \
 && cd /tmp/pg_jieba \
 && mkdir build && cd build \
 && cmake .. -DCMAKE_BUILD_TYPE=Release -DPostgreSQL_TYPE_INCLUDE_DIR=/usr/include/postgresql/19/server/ \
 && make -j"$(nproc)" \
 && make install \
 && cd / && rm -rf /tmp/pg_jieba \
 && apt-get purge -y build-essential cmake git \
 && apt-get autoremove -y

# 启动时自动创建扩展（initdb 后由 init 脚本执行）
COPY ./initdb/ /docker-entrypoint-initdb.d/
