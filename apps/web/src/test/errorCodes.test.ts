import { describe, it, expect } from "vitest";

import { ERROR_CODES } from "@nova/shared";

describe("shared error-code contract (W1.3)", () => {
  it("includes COMMON.INVALID (backend 422 error code)", () => {
    expect(ERROR_CODES.COMMON_INVALID).toBe("COMMON.INVALID");
  });
  it("includes COMMON.NOT_FOUND", () => {
    expect(ERROR_CODES.COMMON_NOT_FOUND).toBe("COMMON.NOT_FOUND");
  });
});
