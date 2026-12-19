// AudioContext resamples the microphone to 16 kHz before this processor.
class PCM extends AudioWorkletProcessor {
  constructor() {
    super()
    this.data = new Int16Array(320)
    this.i = 0
    this.run = 0
    this.port.onmessage = ({ data }) => {
      // Discard the partial frame when consent changes.
      this.i = 0
      this.run = data
    }
  }
  process(inputs) {
    const channel = inputs[0]?.[0]
    if (channel)
      for (const sample of channel) {
        this.data[this.i++] = Math.max(-32768, Math.min(32767, Math.round(sample * 32768)))
        if (this.i === this.data.length) {
          this.port.postMessage({ run: this.run, samples: this.data }, [this.data.buffer])
          this.data = new Int16Array(320)
          this.i = 0
        }
      }
    return true
  }
}
registerProcessor('pcm', PCM)
