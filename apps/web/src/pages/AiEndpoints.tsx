/** P52 数据密级与 AI 服务商(只读面):端点登记表(ai/config/model_endpoints*.yaml——ADR-023
 *  「运行期不得有第二个来源」,表化随 I8 专项先补 YAML↔表对账机检)+ 数据密级口径说明。 */
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Badge, CARD, PageHead, TD, TH } from "./i7ui";
import { AiEndpointOpsPanel } from "@/components/AiEndpointOpsPanel";

interface Endpoint {
  endpoint_id: string; kind: string; provider: string; ctx_window: number; out_max?: number | null;
  capabilities: string[]; serving: string; data_policy_fit: string; status: string;
  weight_revision: string | null; sha256: string | null; model?: string | null; base_url?: string | null;
  max_concurrency?: number | null; first_token_p95_ms?: number | null; evidence_tier?: string | null;
}

const KIND_LABEL: Record<string, string> = { prod: "生产", dev: "开发档(smoke)" };
const FIT: Record<string, string> = {
  cloud_allowed: "允许出站(云端)", local_only: "仅本地推理", local_or_cloud: "本地/云均可",
};

export default function AiEndpoints() {
  const eps = useQuery({ queryKey: ["ai-endpoints"], queryFn: () => api.get<{ endpoints: Endpoint[]; note: string }>("/ai/gov/endpoints"), retry: false });
  return (
    <div className="space-y-4">
      <PageHead page="P52" title="数据密级与 AI 服务商" desc="模型端点登记表(能力/上下文预算/数据密级适配):请求未登记端点即拒(GATE-0 G0-6);kind=dev 不进生产路由(ADR-011),开发档证据 ≠ 生产证据。" />
      <div className={`${CARD} overflow-hidden`}>
        <Table className="w-full text-sm">
          <TableHeader className="bg-secondary text-muted-foreground">
            <TableRow>
              <TableHead className={TH}>端点</TableHead><TableHead className={TH}>档位</TableHead><TableHead className={TH}>服务商</TableHead><TableHead className={TH}>模型</TableHead>
              <TableHead className={TH}>上下文窗口</TableHead><TableHead className={TH}>输出上限</TableHead><TableHead className={TH}>能力</TableHead>
              <TableHead className={TH}>承载</TableHead><TableHead className={TH}>数据密级适配</TableHead><TableHead className={TH}>状态</TableHead><TableHead className={TH}>证据级</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(eps.data?.data.endpoints ?? []).map((e) => (
              <TableRow key={e.endpoint_id} className="border-t">
                <TableCell className={`${TD} font-medium`}>{e.endpoint_id}</TableCell>
                <TableCell className={TD}><Badge tone={e.kind === "prod" ? "green" : "amber"}>{KIND_LABEL[e.kind] ?? e.kind}</Badge></TableCell>
                <TableCell className={TD}>{e.provider}</TableCell>
                <TableCell className={TD}>{e.model ?? "-"}</TableCell>
                <TableCell className={TD}>{e.ctx_window.toLocaleString()}</TableCell>
                <TableCell className={TD}>{e.out_max?.toLocaleString() ?? "-"}</TableCell>
                <TableCell className={TD}>{(e.capabilities ?? []).join(" / ")}</TableCell>
                <TableCell className={TD}>{e.serving}</TableCell>
                <TableCell className={TD}>{FIT[e.data_policy_fit] ?? e.data_policy_fit}</TableCell>
                <TableCell className={TD}><Badge tone={e.status === "active" ? "green" : "gray"}>{e.status}</Badge></TableCell>
                <TableCell className={TD}>{e.evidence_tier ?? "-"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {eps.isSuccess && !eps.data.data.endpoints.length && <div className="p-8 text-sm text-gray-400 text-center">登记表为空</div>}
        {eps.isError && <div className="p-6 text-sm text-destructive">端点登记面仅租户管理员可见。</div>}
      </div>
      <AiEndpointOpsPanel />
      <div className={`${CARD} p-4 text-sm`}>
        <div className="font-medium mb-2">登记载体说明</div>
        <div className="text-muted-foreground">
          登记载体 = <code className="text-xs">ai/config/model_endpoints*.yaml</code>(check_manifest / check_contracts 双机检的权威);
          新增端点走配置评审——<b>模型侧变更 = 发布事件</b>(〔O57〕/〔R96〕)。表化(TECH §6)随 I8 专项:
          先补「YAML ↔ 表」对账机检再引入,运行期不得有第二个来源(ADR-023)。
        </div>
        <div className="text-muted-foreground mt-2">
          数据密级四档(L1 公开 / L2 内部 / L3 敏感 / L4 受限)与调用 data_class 白名单在 ToolSpec
          (AI_SECURITY §5.3):L4 无条件脱敏、禁入任何 prompt 与导出模板。
        </div>
      </div>
    </div>
  );
}
