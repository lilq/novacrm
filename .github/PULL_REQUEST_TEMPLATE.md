## 做了什么

<!-- 一句话说明改动目标 -->

## 为什么

<!-- 关联 issue：Closes #__ / 背景与动机 -->

## 怎么验证

<!-- 复现步骤、命令输出、关键日志/截图 -->

## 自查清单

- [ ] `make gate` 通过（fail-closed，未跳过任何机检）
- [ ] 涉及 `server/rules/` 的改动未引入 `server/ai/` 依赖
- [ ] 契约变更已在 `docs/build/BUILD_CONTRACTS.md` 留下兼容说明
- [ ] 新增依赖已在 `docs/design/TECH_DESIGN.md` §1 登记
- [ ] 双端共享逻辑改动已保持导出对齐（`packages/shared`）
- [ ] 涉及设计语义的改动已同步 `docs/design` 或 `docs/build`
- [ ] 无密钥、令牌、真实客户数据进入提交
- [ ] 数据库迁移可回滚（`make migration-roundtrip`），或本次不涉及迁移
