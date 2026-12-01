export type Theme = "dark" | "light";

export interface ResolveThemeInput {
  stored: string | null;
  systemDark: boolean;
}

export function resolveTheme({ stored, systemDark }: ResolveThemeInput): Theme {
  if (stored === "dark" || stored === "light") {
    return stored;
  }
  return systemDark ? "dark" : "light";
}

export function applyTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  window.dispatchEvent(new Event("aria-theme"));
}

