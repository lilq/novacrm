import type { EChartsOption } from "echarts";

export interface LineSeries {
  name: string;
  data: number[];
}

/** 构造折线图 option（W1.2 纯函数，便于单测；组件用 echarts/core 按需渲染）。 */
export function buildLineOption(title: string, categories: string[], series: LineSeries[]): EChartsOption {
  return {
    title: { text: title },
    tooltip: { trigger: "axis" },
    legend: { data: series.map((s) => s.name) },
    xAxis: { type: "category", data: categories },
    yAxis: { type: "value" },
    series: series.map((s) => ({ name: s.name, type: "line" as const, smooth: true, data: s.data })),
  };
}
