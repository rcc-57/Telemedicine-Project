// Browser port of head_analysis.MotionTracker. Angles are relative to a stable neutral pose.
const delta = (a, b) => ((a - b + 540) % 360) - 180
export class Motion {
  constructor() {
    this.nods = this.shakes = 0
    this.reset()
  }
  reset() {
    this.samples = []
    this.base = this.prev = this.pitchAt = this.turnAt = null
    this.sides = new Set()
    this.until = 0
  }
  update(angles, now) {
    if (now - this.last > 1000) this.reset()
    this.last = now
    if (!this.base) {
      this.samples.push(angles)
      if (
        angles.some((a, i) => {
          const list = this.samples.map((v) => v[i])
          return Math.abs(a) >= (i ? 25 : 30) || Math.max(...list) - Math.min(...list) >= 5
        })
      )
        this.samples = []
      if (this.samples.length < 10) return { state: 'calibrating', n: this.samples.length }
      this.base = angles.map((_, i) => this.samples.reduce((sum, v) => sum + v[i], 0) / 10)
    }
    const current = angles.map((a, i) => delta(a, this.base[i]))
    if (this.prev) current.forEach((v, i) => (current[i] = this.prev[i] + 0.65 * delta(v, this.prev[i])))
    this.prev = current
    const [pitch, yaw, roll] = current
    if (this.pitchAt && now - this.pitchAt > 2500) this.pitchAt = null
    if (Math.abs(pitch) >= 12 && !this.pitchAt) this.pitchAt = now
    if (Math.abs(pitch) < 4 && this.pitchAt) {
      if (now - this.pitchAt >= 150 && now - this.pitchAt <= 2500) {
        this.nods++
        this.gesture = 'Кивок'
        this.until = now + 1500
      }
      this.pitchAt = null
    }
    if (this.turnAt && now - this.turnAt > 3000) {
      this.turnAt = null
      this.sides.clear()
    }
    if (Math.abs(yaw) > 15) {
      this.turnAt ??= now
      this.sides.add(Math.sign(yaw))
    } else if (Math.abs(yaw) < 6 && this.sides.size === 2) {
      this.shakes++
      this.gesture = 'Покачивание'
      this.until = now + 1500
      this.turnAt = null
      this.sides.clear()
    }
    return {
      state: 'tracking',
      pitch,
      yaw,
      roll,
      nods: this.nods,
      shakes: this.shakes,
      label:
        now < this.until
          ? this.gesture
          : yaw > 15
            ? 'Поворот вправо'
            : yaw < -15
              ? 'Поворот влево'
              : pitch > 12
                ? 'Наклон вниз'
                : pitch < -12
                  ? 'Наклон вверх'
                  : 'Лицо в кадре',
    }
  }
}
