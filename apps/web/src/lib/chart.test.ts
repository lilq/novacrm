import { describe, it, expect } from "vitest";

import { buildLineOption } from "./chart";

describe("buildLineOption (W1.2)", () => {
  it("builds category axis + line series", () => {
    const opt = buildLineOption("趋势", ["一月", "二月"], [{ name: "线索", data: [3, 5] }]) as any;
    expect(opt.title.text).toBe("趋势");
    expect(opt.xAxis.data).toEqual(["一月", "二月"]);
    expect(opt.series).toHaveLength(1);
    expect(opt.series[0].type).toBe("line");
    expect(opt.series[0].data).toEqual([3, 5]);
    expect(opt.legend.data).toEqual(["线索"]);
  });
});
