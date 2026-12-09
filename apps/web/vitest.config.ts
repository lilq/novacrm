import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
      "@nova/api-client": path.resolve(__dirname, "../../packages/api-client/src"),
      "@nova/shared": path.resolve(__dirname, "../../packages/shared/src"),
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    coverage: {
      provider: "v8",
      reporter: ["text", "json-summary"],
      // 覆盖率只对共享逻辑与关键路径设阈值（整页 CRUD 不计入，见 W1.6 口径）。
      // hooks（useAiStream/useWsEvents/useMe/useGeoLocation）待 W2.3 补齐集成测试后再上调；
      // 当前阈值为“不回归”地板：components/ui 与 lib 已高覆盖，hooks 尚未覆盖。
      include: ["src/hooks/**", "src/lib/**", "src/components/ui/**"],
      thresholds: { lines: 20, functions: 24, branches: 3 },
    },
  },
});
