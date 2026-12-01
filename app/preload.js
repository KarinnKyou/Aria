"use strict";

const { contextBridge } = require("electron");

const raw = process.argv.find((value) => value.startsWith("--aria-theme="));
const value = raw ? raw.slice("--aria-theme=".length) : "system";
const mode = value === "light" || value === "dark" || value === "system" ? value : "system";

contextBridge.exposeInMainWorld("ariaTheme", {
  mode,
  source: mode === "system" ? "system" : "flag",
});
