import { describe, expect, it } from "vitest";

import { resolveTheme } from "./theme";

describe("resolveTheme", () => {
  it("follows the system when nothing is stored", () => {
    expect(resolveTheme({ stored: null, systemDark: true })).toBe("dark");
    expect(resolveTheme({ stored: null, systemDark: false })).toBe("light");
  });

  it("keeps a stored dark override even when the system is light", () => {
    expect(resolveTheme({ stored: "dark", systemDark: false })).toBe("dark");
  });

  it("keeps a stored light override even when the system is dark", () => {
    expect(resolveTheme({ stored: "light", systemDark: true })).toBe("light");
  });

  it("ignores invalid storage values", () => {
    expect(resolveTheme({ stored: "sepia", systemDark: false })).toBe("light");
  });
});
