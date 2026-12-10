import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

import { Button } from "./button";

describe("Button (W1.1)", () => {
  it("renders a button with destructive variant classes", () => {
    render(<Button variant="destructive">删除</Button>);
    const el = screen.getByText("删除");
    expect(el.tagName).toBe("BUTTON");
    // 阶段 1.2 起变体走语义 token（`--destructive` 的值仍是 red-600），不再断言调色板类名
    expect(el.className).toContain("bg-destructive");
    expect(el.className).not.toContain("bg-red-600");
  });

  it("asChild renders the child element (Radix Slot)", () => {
    render(
      <Button asChild>
        <a href="/x">前往</a>
      </Button>,
    );
    const el = screen.getByText("前往");
    expect(el.tagName).toBe("A");
  });
});
