import * as React from "react";

import { cn } from "@/lib/utils";

/** 骨架屏（阶段 1.3）：加载态统一占位，替代各页面各写一版的「加载中…」。 */
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return <div data-slot="skeleton" className={cn("animate-pulse rounded-md bg-secondary", className)} {...props} />;
}

export { Skeleton };
