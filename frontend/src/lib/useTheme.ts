import { useEffect, useState } from "react";

import { applyTheme, resolveTheme, type Theme } from "./theme";

export type ThemeMode = "dark" | "light" | "system";
export type ThemeSource = "flag" | "system";

function normalizeMode(value: unknown): ThemeMode {
  return value === "dark" || value === "light" || value === "system" ? value : "system";
}

export function readLaunchMode(): ThemeMode {
  const injected = (window as unknown as { ariaTheme?: { mode?: unknown } }).ariaTheme;
  if (injected?.mode) {
    return normalizeMode(injected.mode);
  }
  try {
    return normalizeMode(new URLSearchParams(window.location.search).get("theme"));
  } catch {
    return "system";
  }
}

function systemDark(): boolean {
  return typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export function useTheme() {
  const [mode] = useState<ThemeMode>(readLaunchMode);
  const source: ThemeSource = mode === "system" ? "system" : "flag";
  const [theme, setTheme] = useState<Theme>(() => {
    const current = document.documentElement.dataset.theme;
    if (current === "dark" || current === "light") {
      return current;
    }
    return resolveTheme({
      stored: mode === "system" ? null : mode,
      systemDark: systemDark(),
    });
  });

  useEffect(() => {
    if (mode !== "system") {
      setTheme(mode);
      return;
    }
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => {
      setTheme(resolveTheme({ stored: null, systemDark: media.matches }));
    };
    onChange();
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [mode]);

  useEffect(() => {
    applyTheme(theme);
    document.documentElement.dataset.themeSource = source;
  }, [source, theme]);

  return { theme, mode, source };
}
