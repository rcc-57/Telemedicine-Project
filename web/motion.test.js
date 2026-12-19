import { Motion } from './motion.js'
import assert from 'node:assert/strict'
const m = new Motion()
let time = 0
function pose(p = 0, y = 0) {
  return m.update([p, y, 0], (time += 100))
}
for (let i = 0; i < 9; i++) assert.equal(pose().state, 'calibrating')
assert.equal(pose().state, 'tracking')
pose(24)
pose(22)
pose()
pose()
assert.equal(pose().nods, 1)
pose(0, 30)
pose(0, -35)
pose()
pose()
assert.equal(pose().shakes, 1)
time += 2000
assert.equal(pose().state, 'calibrating')
console.log('PASS: calibration, nod, shake and reset')
