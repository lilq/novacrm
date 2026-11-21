/** P11 商机列表（P12 看板 I2）。 */
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";

interface Opp {
  id: number; project_name: string; customer_id: number; stage_code: string | null;
  estimate_amount: number | null; owner_user_id: number | null; end_type: number | null;
  estimate_bid_date: string | null; window_expired: boolean; tender_code: string | null; last_time: string | null;
}

export default function Opportunities() {
  const { data, isLoading } = useQuery({ queryKey: ["opps"], queryFn: () => api.get<Opp[]>("/opportunities") });
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">商机 / 项目</h2>
      <div className="bg-white rounded-lg shadow overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-gray-500">
            <tr>
              <th className="text-left px-4 py-2.5">项目名称</th>
              <th className="text-left px-4 py-2.5">阶段</th>
              <th className="text-left px-4 py-2.5">预计金额</th>
              <th className="text-left px-4 py-2.5">预计投标</th>
              <th className="text-left px-4 py-2.5">招标编号</th>
              <th className="text-left px-4 py-2.5">终态</th>
            </tr>
          </thead>
          <tbody>
            {(data?.data ?? []).map((o) => (
              <tr key={o.id} className="border-t hover:bg-gray-50">
                <td className="px-4 py-2.5">
                  <Link to={`/opportunities/${o.id}`} className="hover:text-blue-600">
                    {o.window_expired && <span className="text-amber-500 mr-1" title="超窗预警">▲</span>}
                    {o.project_name}
                  </Link>
                </td>
                <td className="px-4 py-2.5">{o.stage_code ?? "-"}</td>
                <td className="px-4 py-2.5">{o.estimate_amount != null ? `¥${Number(o.estimate_amount).toLocaleString()}` : "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{o.estimate_bid_date?.slice(0, 10) ?? "-"}</td>
                <td className="px-4 py-2.5 text-gray-500">{o.tender_code ?? "-"}</td>
                <td className="px-4 py-2.5">{o.end_type != null ? ["", "赢单", "输单", "关闭"][o.end_type] : "进行中"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {isLoading && <div className="p-4 text-sm text-gray-400">加载中…</div>}
        {!isLoading && !data?.data?.length && <div className="p-8 text-sm text-gray-400 text-center">暂无商机（由线索立项生成）</div>}
      </div>
    </div>
  );
}
