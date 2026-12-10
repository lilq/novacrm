/** 设计系统入口（阶段 2）：把原子收敛到一个 barrel，页面侧只写一行导入。
 *
 * 为什么需要：55 条路由迁移时每个文件要 3–5 行 ui 导入，既吵又容易漏（漏了就是裸标签回潮）。
 * 统一入口后 `import { Button, Input, Table } from "@/components/ui"` 一行搞定。
 * 新原子必须在这里登记，`check_ui_atoms.py` 的"无裸标签"才有意义。
 */
export { Button, buttonVariants } from "./button";
export { Input } from "./input";
export { Textarea } from "./textarea";
export { NativeSelect } from "./native-select";
export { Label } from "./label";
export { Badge, badgeVariants } from "./badge";
export { Card, CardHeader, CardTitle, CardContent, CardFooter } from "./card";
export {
  Table, TableHeader, TableBody, TableRow, TableHead, TableCell, TableCaption,
} from "./table";
export { Tabs, TabsList, TabsTrigger, TabsContent } from "./tabs";
export {
  Dialog, DialogTrigger, DialogClose, DialogContent, DialogHeader, DialogFooter,
  DialogTitle, DialogDescription,
} from "./dialog";
export {
  AlertDialog, AlertDialogTrigger, AlertDialogContent, AlertDialogTitle,
  AlertDialogDescription, AlertDialogFooter, AlertDialogAction, AlertDialogCancel,
} from "./alert-dialog";
export { Checkbox } from "./checkbox";
export { Switch } from "./switch";
export { Progress } from "./progress";
export { Skeleton } from "./skeleton";
export { ScrollArea } from "./scroll-area";
export { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "./tooltip";
export {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
} from "./dropdown-menu";
