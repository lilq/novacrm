import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

/** 合并类名（shadcn 标准 `cn`）。 */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
