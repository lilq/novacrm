import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

import { Card, CardContent, CardTitle } from "./card";
import { Input } from "./input";

describe("ui primitives (W1.1)", () => {
  it("Input renders with placeholder", () => {
    render(<Input placeholder="搜索" />);
    expect(screen.getByPlaceholderText("搜索").tagName).toBe("INPUT");
  });

  it("Card renders title and content", () => {
    render(
      <Card>
        <CardTitle>标题</CardTitle>
        <CardContent>内容</CardContent>
      </Card>,
    );
    expect(screen.getByText("标题")).toBeTruthy();
    expect(screen.getByText("内容")).toBeTruthy();
  });
});
