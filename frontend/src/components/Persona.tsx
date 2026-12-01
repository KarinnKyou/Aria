/**
 * AI Elements Persona 的精简副本，Apache-2.0，来源见 public/NOTICE.md。
 *
 * 与上游的差异：
 * 1. 只保留 halo 变体，Rive 资产与 wasm 都在本地，不访问 CDN。
 * 2. 颜色固定为深色控制台的浅色，不再读取系统主题。
 * 3. `cn` 换成本仓库实现，去掉 Tailwind 依赖。
 *
 * 状态机输入名与上游一致：listening、thinking、speaking、asleep。
 */

import type { RiveParameters } from "@rive-app/react-webgl2";
import {
  RuntimeLoader,
  useRive,
  useStateMachineInput,
  useViewModel,
  useViewModelInstance,
  useViewModelInstanceColor,
} from "@rive-app/react-webgl2";
import { memo, useEffect, useMemo, useRef, useState } from "react";

import type { PersonaState } from "../lib/types";

const base = import.meta.env.BASE_URL;
const HALO_RIV = `${base}rive/halo-2.0.riv`;

RuntimeLoader.setWasmUrl(`${base}rive/rive.wasm`);
RuntimeLoader.setWasmFallbackUrl(`${base}rive/rive_fallback.wasm`);

const stateMachine = "default";

const useStrictModeSafeInit = () => {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setReady(true));
    return () => {
      cancelAnimationFrame(id);
      setReady(false);
    };
  }, []);
  return ready;
};

export interface PersonaProps {
  state: PersonaState;
  onLoad?: RiveParameters["onLoad"];
  onLoadError?: RiveParameters["onLoadError"];
  onReady?: () => void;
  className?: string;
}

const PersonaWithModel = memo(
  ({ rive, children }: { rive: ReturnType<typeof useRive>["rive"]; children: React.ReactNode }) => {
    const viewModel = useViewModel(rive, { useDefault: true });
    const instance = useViewModelInstance(viewModel, { rive, useDefault: true });
    const color = useViewModelInstanceColor("color", instance);
    const [themeRevision, setThemeRevision] = useState(0);

    useEffect(() => {
      const onChange = () => setThemeRevision((value) => value + 1);
      window.addEventListener("aria-theme", onChange);
      return () => window.removeEventListener("aria-theme", onChange);
    }, []);

    useEffect(() => {
      const raw = getComputedStyle(document.documentElement)
        .getPropertyValue("--persona-rive")
        .split(",")
        .map((value) => Number.parseInt(value.trim(), 10));
      if (raw.length === 3 && raw.every((value) => Number.isFinite(value))) {
        color?.setRgb(raw[0], raw[1], raw[2]);
      } else {
        color?.setRgb(232, 236, 248);
      }
    }, [color, themeRevision]);

    return children;
  },
);

PersonaWithModel.displayName = "PersonaWithModel";

export const Persona = memo(
  ({ state, onLoad, onLoadError, onReady, className }: PersonaProps) => {
    const callbacks = useRef({ onLoad, onLoadError, onReady });
    const [displayReady, setDisplayReady] = useState(false);
    useEffect(() => {
      callbacks.current = { onLoad, onLoadError, onReady };
    }, [onLoad, onLoadError, onReady]);

    const stable = useMemo(
      () => ({
        onLoad: ((loaded: Parameters<NonNullable<RiveParameters["onLoad"]>>[0]) =>
          callbacks.current.onLoad?.(loaded)) as RiveParameters["onLoad"],
        onLoadError: ((error: Parameters<NonNullable<RiveParameters["onLoadError"]>>[0]) =>
          callbacks.current.onLoadError?.(error)) as RiveParameters["onLoadError"],
        onReady: () => callbacks.current.onReady?.(),
      }),
      [],
    );

    const ready = useStrictModeSafeInit();
    const { rive, RiveComponent } = useRive(
      ready
        ? {
            autoplay: true,
            onLoad: stable.onLoad,
            onLoadError: stable.onLoadError,
            onRiveReady: stable.onReady,
            src: HALO_RIV,
            stateMachines: stateMachine,
          }
        : null,
    );

    const listening = useStateMachineInput(rive, stateMachine, "listening");
    const thinking = useStateMachineInput(rive, stateMachine, "thinking");
    const speaking = useStateMachineInput(rive, stateMachine, "speaking");
    const asleep = useStateMachineInput(rive, stateMachine, "asleep");

    useEffect(() => {
      if (listening) listening.value = state === "listening";
      if (thinking) thinking.value = state === "thinking";
      if (speaking) speaking.value = state === "speaking";
      if (asleep) asleep.value = state === "asleep";
      if (!rive || !asleep) return;
      const id = requestAnimationFrame(() => setDisplayReady(true));
      return () => cancelAnimationFrame(id);
    }, [state, listening, thinking, speaking, asleep, rive]);

    return (
      <PersonaWithModel rive={rive}>
        <RiveComponent
          className={`halo-rive ${className ?? ""}`}
          style={{ visibility: displayReady ? "visible" : "hidden" }}
        />
      </PersonaWithModel>
    );
  },
);

Persona.displayName = "Persona";
