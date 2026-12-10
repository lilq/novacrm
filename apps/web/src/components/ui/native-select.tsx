import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * 原生下拉（阶段 1.3 / ADR-053 NativeSelect 策略）。
 *
 * 为什么不是 Radix Select：全仓 57 处 `<select>` 都是简单枚举选择，原生元素在移动端有系统
 * 选择器、性能与可访问性都更好；Radix Select 接 RHF 需要 `Controller`，迁移成本与回滚风险都更高。
 * 只有需要搜索/多选/自定义项渲染的地方才用 Radix Select（当前 0 处）。
 *
 * 样式与迁移前 `i7ui.INPUT` 对齐（border + px-2 py-1.5），替换时视觉不变。
 */
function NativeSelect({ className, children, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      data-slot="native-select"
      className={cn(
        "border border-input bg-background text-foreground rounded px-2 py-1.5 text-sm",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        "disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    >
      {children}
    </select>
  );
}

export { NativeSelect };
