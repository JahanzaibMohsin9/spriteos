const LONGEST_MS = 15_000
const NOBODY_MS = 6_000
const PAUSE_MS = 1_100
// Speech needs little. A small recording is what makes the answer quick on a slow connection.
const BITS_PER_SECOND = 32_000

export interface Recording {
  /** Resolves when the speaker has finished, or `stop` is called. */
  done: Promise<Blob>
  stop: () => void
}

/** Records one spoken question, and stops by itself at the first pause after it. */
export async function record(): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  const recorder = new MediaRecorder(stream, { audioBitsPerSecond: BITS_PER_SECOND })
  const chunks: Blob[] = []
  recorder.ondataavailable = (event) => chunks.push(event.data)
  const stop = () => {
    if (recorder.state !== 'inactive') recorder.stop()
  }

  const context = new AudioContext()
  void context.resume()
  const meter = context.createAnalyser()
  context.createMediaStreamSource(stream).connect(meter)
  const wave = new Float32Array(meter.fftSize)
  const began = performance.now()
  let room = 1
  let loudFor = 0
  let heardAt = 0
  const timer = setInterval(() => {
    const now = performance.now()
    if (now - began > (heardAt ? LONGEST_MS : NOBODY_MS)) return stop()
    meter.getFloatTimeDomainData(wave)
    const level = Math.sqrt(wave.reduce((sum, v) => sum + v * v, 0) / wave.length)
    // The quietest moment so far is the room. Speech is well above it, for longer than a click.
    if (level > 0) room = Math.min(room, level)
    loudFor = level > Math.max(0.012, room * 3) ? loudFor + 1 : 0
    if (loudFor >= 3) heardAt = now
    if (heardAt && now - heardAt > PAUSE_MS) stop()
  }, 50)

  const done = new Promise<Blob>((resolve) => {
    recorder.onstop = () => {
      clearInterval(timer)
      stream.getTracks().forEach((track) => track.stop())
      void context.close()
      resolve(new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }))
    }
  })
  recorder.start()
  return { done, stop }
}
