/** P08 客户 360：客户 + 联系人 + 商机 + 时间线。 */
import { useQuery } from "@tanstack/react-query";
import { useParams, Link } from "react-router-dom";
import { api } from "@/api/client";

interface Customer360Data {
  customer: { id: number; customer_name: string; customer_code: string; social_credit_code: string | null; owner_user_id: number | null; mobile_mask: string | null; address: string | null; last_time: string | null };
  contacts: { id: number; name: string; mobile_mask: string | null; is_primary: boolean }[];
  opportunities: { id: number; project_name: string; stage_code: string | null; estimate_amount: number | null; end_type: number | null }[];
  timeline: { id: number; category: string | null; content: string | null; time: string }[];
}

export default function Customer360() {
  const { id } = useParams();
  const { data, isLoading } = useQuery({ queryKey: ["customer", id], queryFn: () => api.get<Customer360Data>(`/customers/${id}`) });
  if (isLoading) return <div className="text-sm text-gray-400">加载中…</div>;
  const d = data?.data;
  if (!d) return <div className="text-sm text-gray-400">客户不存在</div>;

  return (
    <div className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">{d.customer.customer_name} <span className="text-sm text-gray-400 ml-2">{d.customer.customer_code}</span></h2>
        <Link to="/customers" className="text-sm text-gray-500 hover:text-blue-600">← 返回列表</Link>
      </div>
      <div className="bg-white rounded-lg shadow p-5 grid grid-cols-3 gap-y-3 text-sm">
        <Field label="负责人" value={d.customer.owner_user_id ?? "-"} />
        <Field label="电话" value={d.customer.mobile_mask ?? "-"} />
        <Field label="统一社会信用代码" value={d.customer.social_credit_code ?? "-"} />
        <Field label="地址" value={d.customer.address ?? "-"} />
        <Field label="最后跟进" value={d.customer.last_time?.slice(0, 10) ?? "-"} />
      </div>
      <div className="grid grid-cols-2 gap-4">
        <Card title={`联系人（${d.contacts.length}）`}>
          {d.contacts.map((c) => (
            <div key={c.id} className="flex justify-between py-1.5 border-b last:border-0 text-sm">
              <span>{c.is_primary && <span className="text-blue-600 mr-1">主</span>}{c.name}</span>
              <span className="text-gray-500">{c.mobile_mask ?? ""}</span>
            </div>
          ))}
        </Card>
        <Card title={`商机（${d.opportunities.length}）`}>
          {d.opportunities.map((o) => (
            <Link key={o.id} to={`/opportunities/${o.id}`} className="flex justify-between py-1.5 border-b last:border-0 text-sm hover:text-blue-600">
              <span>{o.project_name}</span>
              <span className="text-gray-400">{o.stage_code ?? "-"}{o.end_type != null ? `（${["", "赢单", "输单", "关闭"][o.end_type]}）` : ""}</span>
            </Link>
          ))}
        </Card>
      </div>
      <Card title="时间线">
        {d.timeline.map((t) => (
          <div key={t.id} className="py-2 border-b last:border-0 text-sm">
            <div className="text-gray-700">{t.content}</div>
            <div className="text-xs text-gray-400">{t.time?.slice(0, 16).replace("T", " ")} · {t.category}</div>
          </div>
        ))}
        {!d.timeline.length && <div className="text-sm text-gray-400 py-2">暂无记录</div>}
      </Card>
    </div>
  );
}

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="text-xs text-gray-400">{label}</div>
      <div>{value}</div>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-lg shadow p-4">
      <div className="text-sm font-medium mb-2">{title}</div>
      {children}
    </div>
  );
}
