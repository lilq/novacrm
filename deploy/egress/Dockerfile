# NovaCRM egress-proxy 镜像（OPS §1.2 〔O13〕：Smokescreen，MIT，Stripe 开源）
# 出站默认拒绝：I0 白名单为空（无 AI 出站需求）；I1 起按需添加 LLM 域名白名单。
# 策略要求（GATE-0 G0-1）：
#   - 仅 https:443
#   - 拒绝全部私网/链路本地段（10/8、172.16/12、192.168/16、127/8、169.254/16 显式、fc00::/7、::1）
#   - resolve-then-connect 同一 IP（Smokescreen 内建，防 DNS 重绑定）
FROM debian:12-slim

COPY smokescreen /usr/local/bin/smokescreen
RUN chmod +x /usr/local/bin/smokescreen && useradd --system --no-create-home smokescreen

COPY smokescreen.acl.yaml /etc/smokescreen/smokescreen.acl.yaml
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && chown -R smokescreen:smokescreen /etc/smokescreen

USER smokescreen
EXPOSE 8080 9810
ENTRYPOINT ["/entrypoint.sh"]
