/** P53 通知与用量（I2 基础版）：功能开关自助管理（租户级）；用量随 P45 AI 团队页查看。 */
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useTranslation } from "react-i18next";
import { useState } from "react";

interface FlagRow { tenant_id: number | null; enabled: boolean }
interface FlagsResp { [key: string]: FlagRow[] }

const FLAG_LABELS: Record<string, string> = {
  ff_daily_brief: "每日简报（工作台跟进建议）",
  ff_pool_rules: "线索/客户公海（自动回收与领取）",
  ff_rag: "知识问答（问一问 P02，混合检索）",
  ff_tools: "AI 工具助手（Copilot：建任务/跟进/补要素，全部提案确认）",
  ff_org_roles: "组织与角色",
  ff_mobile_app: "APP 端能力",
  ff_kill_switch: "AI 全局止血（开启后所有 AI 入口暂停）",
  // I7
  ff_group: "集团账户（集团查重 / 跨子公司审批 / 集团视图）",
  ff_nl2sql: "AI 问数（P36，只读安全视图）",
  ff_memory: "记忆（AI 记住的：抽取、检索与面板）",
};

const TOGGLEABLE = ["ff_daily_brief", "ff_pool_rules", "ff_rag", "ff_tools", "ff_group", "ff_nl2sql", "ff_memory"];

export default function Settings() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const flags = useQuery({ queryKey: ["flags"], queryFn: () => api.get<FlagsResp>("/flags") });

  const setFlag = useMutation({
    mutationFn: (p: { flag_key: string; enabled: boolean }) => api.post("/flags/set", p),
    onSuccess: () => {
      setMsg(null);
      void qc.invalidateQueries({ queryKey: ["flags"] });
    },
    onError: (e) => setMsg(e instanceof ApiError ? `操作失败：${e.message}` : "操作失败"),
  });

  const data = flags.data?.data ?? {};
  const isOn = (key: string) => (data[key] ?? []).some((r) => r.enabled);

  return (
    <div className="space-y-4 max-w-2xl">
      <h2 className="text-lg font-semibold">{t("settings.title")}</h2>
      {msg && <div className="text-sm text-red-600 bg-red-50 rounded px-3 py-2">{msg}</div>}
      <div className="bg-white rounded-lg shadow divide-y">
        {Object.entries(FLAG_LABELS).map(([key, label]) => {
          const on = isOn(key);
          const toggleable = TOGGLEABLE.includes(key) || key === "ff_kill_switch";
          return (
            <div key={key} className="flex items-center justify-between px-4 py-3 text-sm">
              <div>
                <div className="font-medium">{label}</div>
                <div className="text-xs text-gray-400 mt-0.5">
                  {key} · {on ? "已开启" : "已关闭"}
                  {!toggleable && "（随迭代自动生效，不可在此切换）"}
                  {key === "ff_kill_switch" && "（影响全部 AI 入口，业务读写不受影响）"}
                </div>
              </div>
              {toggleable && (
                <button
                  onClick={() => setFlag.mutate({ flag_key: key, enabled: !on })}
                  disabled={setFlag.isPending}
                  className={`w-12 h-6 rounded-full relative transition-colors ${on ? "bg-blue-600" : "bg-gray-300"}`}
                  aria-label={label}
                >
                  <span className={`absolute top-0.5 w-5 h-5 bg-white rounded-full transition-all ${on ? "left-6" : "left-0.5"}`} />
                </button>
              )}
            </div>
          );
        })}
      </div>
      <div className="text-xs text-gray-400">
        {t("settings.hint")}
      </div>
    </div>
  );
}
