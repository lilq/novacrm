# 参与 NovaCRM

感谢关注。本项目以 **issue 反馈为主**：外部 PR 请先开 issue 说明范围与动机，达成一致后再提交，避免方向不一致的返工。

## 环境要求

| 依赖 | 版本 |
|---|---|
| Python | 3.12 |
| Node | 22+（根 `engines` ≥ 22.11） |
| pnpm | 随仓库 `packageManager` 字段 |
| Docker Compose | 部署态与本机栈 |
| PostgreSQL / Valkey / SeaweedFS | 由 `deploy/docker-compose.yml` 提供 |

无 Docker 的本机原生部署见 [`docs/review/NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md`](docs/review/NovaCRM_本地无Docker部署问题清单与解决方案_20261209.md)。

## 提交前的门禁

提交 PR 前必须本地通过：

```bash
make gate        # 静态机检 + deps-check + 红线评测 + 单测（-m "not db"）
make web-check   # 前端：tsc -b + vitest run + vite build（CI 的 web job 跑同一条）
make gate-all    # gate + web-check（本地全量）
make gate-full   # 需 compose 栈在跑：+ 治理断言 + RLS 双租户 db 测试 + golden + E2E
```

`make gate` 为 fail-closed：环境不满足即红，不允许跳过或改成告警。其余命令见根 [`Makefile`](Makefile)。
前端单独一个目标是因为 `server-gate` job 不装 node——把 `web-check` 并入 `gate` 只会让该 job 永久红。

## 文档状态词（四态，禁止自创）

README / TECH §1.2 / CHANGELOG 里描述能力状态时**只用这四个词**，且每个词都要有可举证依据：

| 状态词 | 含义 | 举证要求 |
|---|---|---|
| 未开始 | 只在设计文档里，仓内无代码 | — |
| 接入中 | 已有代码但未覆盖到验收面（如组件已落地但页面未迁完） | 需写明已覆盖 / 待覆盖的范围 |
| 灰度中 | 已实现且有开关，但**不是默认路径** | 必须指名开关（`sys_feature_flag` 键或环境变量）与回滚方式 |
| 已实现 | 默认生效，且有机检断言守着 | 必须指出是哪条 `scripts/check_*.py` 或 `--write-baseline` 基线 |

标注只在证据齐备时移除；某波延期时按上表**退回**对应状态词，并在 PR 里写明原因（不允许含糊成“优化中”这类第五种说法）。

## 代码边界（硬约束）

- `server/rules/` **禁止 import `server/ai/`**：确定性规则不得依赖模型，AI 不可用时业务照常运行。
- 依赖**未登记即不可引入**：唯一事实源为 [`docs/design/TECH_DESIGN.md`](docs/design/TECH_DESIGN.md) §1，`check_manifest.py` 差集断言在 CI 阻断合并。
- 契约变更须在 [`docs/build/BUILD_CONTRACTS.md`](docs/build/BUILD_CONTRACTS.md) 留下兼容说明（`check_contracts.py` 会校验载体存在）。
- 双端共享逻辑（`packages/shared`）改动须保持导出对齐（双端导出机检）。
- 不提交密钥、令牌、真实客户数据；本地演示只用种子数据。

## 依赖升级与分支策略

- **依赖只走锁文件**：Python 由 `make gen-locks` 从 `requirements*.in` 生成 `requirements*.lock.txt`（base/dev/heavy 三份），JS 由 `pnpm-lock.yaml` 统一。锁文件是**生成物**，不手工编辑。
- **不按单包机器人 PR 升级**：dependabot 的 PR/分支仅作版本提示，维护者统一关闭，需要升级时改 `requirements*.in` 或 `package.json` 后重跑 `make gen-locks` / `pnpm install` 并提交锁。理由：`requirements-heavy.lock.txt` 里的 `nvidia-*`、`opt-einsum` 等是 torch 等上游的解析结果，单行合并会被下次重锁覆盖，且容易与 torch 版本不兼容。
- **合并前必须绿**：任一依赖变更都要求 `make gate`（含 deps-check 锁一致性断言）通过。
- **分支模型**：长期只有 `main`（产出）与 `ci/ios-build`（手动触发 `.github/workflows/ios-build.yml` 的云端 iOS 构建专用分支）；特性分支以 `<type>/<scope>-<summary>` 命名，合并后删除，不留残枝。
- **版本发布**：在 `main` 的发布提交上打 annotated tag（如 `v0.1.0`），Release 正文取自 [`.github/RELEASE_NOTES_v0.1.0.md`](.github/RELEASE_NOTES_v0.1.0.md) 这类发布说明文件；tag 不随后续提交移动。

## 提交信息规范

```
<type>(<scope>): <subject>
```

- `type`：`feat` / `fix` / `docs` / `build` / `chore` / `refactor` / `test` / `perf`
- `scope`：模块名或目录，如 `ai`、`web`、`mobile`、`infra`、`deploy`、`ci`
- 一个提交只做一件事；格式化与逻辑改动分开。

## 文档站本地预览

文档站与 CI 用同一套版本锁，避免渲染差异：

```bash
python3 -m venv .venv-docs
.venv-docs/bin/pip install "mkdocs>=1.6,<2" "mkdocs-material==9.6.9"
.venv-docs/bin/mkdocs serve   # http://127.0.0.1:8000
```

`.venv-docs/` 与构建产物 `site/` 已在 `.gitignore` 中。

## PR 流程

1. 开 issue 对齐范围（缺陷请附复现步骤与 `make doctor` 输出）。
2. 分支开发，保持改动聚焦；改动涉及设计语义时同步更新 `docs/design` 或 `docs/build`。
3. 自查：`make gate` 通过、无密钥、双端导出对齐、文档同步。
4. 提交 PR，填写模板勾选项，说明「做了什么 / 为什么 / 怎么验证」。
5. 评审意见在 PR 内闭环，合并由维护者执行。

## 安全问题

不要用公开 issue 报告安全问题，见 [`SECURITY.md`](SECURITY.md)。

## License

贡献内容以 [MIT](LICENSE) 授权。
