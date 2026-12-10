import * as React from "react";
import * as LabelPrimitive from "@radix-ui/react-label";

import { cn } from "@/lib/utils";

/**
 * 表单标签（阶段 1.3）：用 Radix Label 而不是裸 `<label>`——点击标签会聚焦关联控件，
 * 且 `htmlFor` 缺失时仍能把点击转给第一个可聚焦后代（RHF 的 register 场景常用）。
 */
function Label({ className, ...props }: React.ComponentProps<typeof LabelPrimitive.Root>) {
  return (
    <LabelPrimitive.Root
      data-slot="label"
      className={cn("text-sm font-medium text-foreground select-none", className)}
      {...props}
    />
  );
}

export { Label };
