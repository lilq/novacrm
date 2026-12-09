import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "./dialog";

describe("Dialog (W1.1 shadcn/Radix)", () => {
  it("open 时渲染标题与描述", () => {
    render(
      <Dialog open>
        <DialogContent>
          <DialogTitle>对话框标题</DialogTitle>
          <DialogDescription>说明文案</DialogDescription>
        </DialogContent>
      </Dialog>,
    );
    expect(screen.getByText("对话框标题")).toBeTruthy();
    expect(screen.getByText("说明文案")).toBeTruthy();
  });
});
