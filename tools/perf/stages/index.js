// 业务流注册表：场景层经此按 PERF_STAGE 环境变量选择 stage（PERF_DESIGN §5.1 解耦点）。
import crm from "./crm.js";
import aiCopilot from "./ai-copilot.js";
import aiKb from "./ai-kb.js";
import aiNl2sql from "./ai-nl2sql.js";
import bid from "./bid.js";

export const STAGES = {
  crm,
  "ai-copilot": aiCopilot,
  "ai-kb": aiKb,
  "ai-nl2sql": aiNl2sql,
  bid,
};

export function resolveStage(name) {
  const s = STAGES[name];
  if (!s) {
    throw new Error(`未知 stage: ${name}（可选：${Object.keys(STAGES).join(" / ")}）`);
  }
  return s;
}
