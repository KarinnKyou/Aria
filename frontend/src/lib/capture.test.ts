import { describe, expect, it } from "vitest";

import { resample, toPcm16 } from "./capture";

describe("resample", () => {
  it("keeps the signal length proportional to the rate change", () => {
    const input = new Float32Array(4800);
    expect(resample(input, 48000, 16000).length).toBe(1600);
  });

  it("returns the input untouched when rates match", () => {
    const input = new Float32Array([0.1, 0.2, 0.3]);
    expect(resample(input, 16000, 16000)).toBe(input);
  });

  it("interpolates between samples instead of dropping them", () => {
    const input = new Float32Array([0, 1, 0, 1]);
    const out = resample(input, 4, 2);
    expect(out.length).toBe(2);
    expect(out[0]).toBeCloseTo(0, 5);
    expect(out[1]).toBeCloseTo(1, 5);
  });
});

describe("toPcm16", () => {
  it("maps the float range onto int16", () => {
    const out = toPcm16(new Float32Array([0, 1, -1, 0.5]));
    expect(out[0]).toBe(0);
    expect(out[1]).toBe(32767);
    expect(out[2]).toBe(-32768);
    expect(out[3]).toBe(16383);
  });

  it("clips out-of-range samples", () => {
    const out = toPcm16(new Float32Array([2, -2]));
    expect(out[0]).toBe(32767);
    expect(out[1]).toBe(-32768);
  });
});
