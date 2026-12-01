
export const TARGET_RATE = 16000;
const CHUNK = 4096;

export function resample(input: Float32Array, from: number, to: number): Float32Array {
  if (from === to || input.length === 0) {
    return input;
  }
  const length = Math.max(1, Math.round((input.length * to) / from));
  const out = new Float32Array(length);
  const step = (input.length - 1) / Math.max(1, length - 1);
  for (let i = 0; i < length; i += 1) {
    const position = i * step;
    const low = Math.floor(position);
    const high = Math.min(input.length - 1, low + 1);
    const fraction = position - low;
    out[i] = input[low] * (1 - fraction) + input[high] * fraction;
  }
  return out;
}

export function toPcm16(input: Float32Array): Int16Array {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    const value = Math.max(-1, Math.min(1, input[i]));
    out[i] = value < 0 ? value * 0x8000 : value * 0x7fff;
  }
  return out;
}

interface Input {
  stream: MediaStream;
  context: AudioContext;
  source: MediaStreamAudioSourceNode;
  processor: ScriptProcessorNode;
}

async function openInput(onAudio: (chunk: Float32Array, rate: number) => void): Promise<Input> {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("这个浏览器没有麦克风接口");
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });

  let context: AudioContext;
  try {
    context = new AudioContext({ sampleRate: TARGET_RATE });
  } catch {
    context = new AudioContext();
  }

  const source = context.createMediaStreamSource(stream);
  const processor = context.createScriptProcessor(CHUNK, 1, 1);
  processor.onaudioprocess = (event) => {
    onAudio(new Float32Array(event.inputBuffer.getChannelData(0)), context.sampleRate);
  };

  const mute = context.createGain();
  mute.gain.value = 0;
  source.connect(processor);
  processor.connect(mute);
  mute.connect(context.destination);
  await context.resume();

  return { stream, context, source, processor };
}

async function closeInput(input: Input): Promise<void> {
  input.processor.disconnect();
  input.source.disconnect();
  input.stream.getTracks().forEach((track) => track.stop());
  await input.context.close();
}

export class StreamingMic {
  private input: Input | null = null;
  private live = false;

  get isLive(): boolean {
    return this.live;
  }

  async start(onPcm: (pcm: Int16Array) => void): Promise<void> {
    if (this.live) {
      return;
    }
    this.live = true;
    try {
      this.input = await openInput((chunk, rate) => {
        if (this.live) {
          onPcm(toPcm16(rate === TARGET_RATE ? chunk : resample(chunk, rate, TARGET_RATE)));
        }
      });
    } catch (error) {
      this.live = false;
      throw error;
    }
  }

  async stop(): Promise<void> {
    this.live = false;
    if (this.input) {
      await closeInput(this.input);
      this.input = null;
    }
  }
}
