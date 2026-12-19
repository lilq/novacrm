/** CC12：已安装技能包声明的 Copilot 快捷指令（声明式；点击填入输入框，不自动执行）。 */
import { useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { Button } from "@/components/ui";

interface CommandRow {
  package_id: string;
  command: string;
}

export function AiPackageCommands({ onPick }: { onPick: (command: string) => void }) {
  const q = useQuery({
    queryKey: ["ai-package-commands"],
    retry: false,
    queryFn: () => api.get<{ enabled: boolean; commands: CommandRow[] }>("/ai/packages/commands"),
  });
  const commands = q.data?.data.commands ?? [];
  if (!commands.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5" data-testid="package-commands">
      {commands.slice(0, 8).map((c) => (
        <Button
          key={`${c.package_id}:${c.command}`}
          className="rounded border px-2 py-0.5 text-[11px] hover:bg-secondary"
          title={`来自技能包 ${c.package_id}`}
          onClick={() => onPick(c.command)}
        >
          {c.command}
        </Button>
      ))}
    </div>
  );
}
