import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

/**
 * 徽标原子（阶段 1.3）：色阶与迁移前的 `i7ui.Badge` 一一对应，保证替换时视觉不变。
 * 语义色（success/warning/danger/info）走 Tailwind 调色板而非 token——它们是**状态色**，
 * 与品牌 token 正交；只有 `primary` 用品牌 token。
 */
const badgeVariants = cva("inline-flex items-center rounded px-1.5 py-0.5 text-xs font-normal", {
  variants: {
    tone: {
      neutral: "bg-gray-100 text-gray-500",
      success: "bg-green-100 text-green-700",
      warning: "bg-amber-100 text-amber-700",
      danger: "bg-red-100 text-red-700",
      info: "bg-blue-50 text-blue-700",
      primary: "bg-primary text-primary-foreground",
      outline: "border border-border text-foreground",
    },
  },
  defaultVariants: { tone: "neutral" },
});

function Badge({
  className,
  tone,
  ...props
}: React.ComponentProps<"span"> & VariantProps<typeof badgeVariants>) {
  return <span data-slot="badge" className={cn(badgeVariants({ tone }), className)} {...props} />;
}

export { Badge, badgeVariants };
