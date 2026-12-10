import * as React from "react";

import { cn } from "@/lib/utils";

/** 多行输入（阶段 1.3）：与 Input 同一套 token；默认 3 行，`rows` 可覆盖。 */
function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex min-h-[72px] w-full rounded-md border border-input bg-background px-3 py-1.5 text-sm text-foreground shadow-sm",
        "placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        "disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
