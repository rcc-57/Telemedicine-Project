import { FaceLandmarker, FilesetResolver } from '@mediapipe/tasks-vision'
import { Motion } from './motion.js'
let model,
  motion = new Motion()
async function init() {
  const url = self.location.origin
  const files = await FilesetResolver.forVisionTasks(url + '/wasm')
  model = await FaceLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: url + '/face.task', delegate: 'CPU' },
    runningMode: 'VIDEO',
    numFaces: 2,
    outputFacialTransformationMatrixes: true,
    minFaceDetectionConfidence: 0.6,
    minFacePresenceConfidence: 0.6,
  })
  postMessage({ ready: true })
}
function analyse(image, ts) {
  const res = model.detectForVideo(image, ts)
  if (res.faceLandmarks.length !== 1) {
    motion.reset()
    return { state: res.faceLandmarks.length ? 'many' : 'none' }
  }
  // MediaPipe JS matrices use column-major storage.
  const a = res.facialTransformationMatrixes?.[0]?.data
  if (!a || !a.every(Number.isFinite)) {
    motion.reset()
    return { state: 'none' }
  }
  const angles = [
    Math.atan2(a[6], a[10]),
    Math.atan2(-a[2], Math.hypot(a[0], a[1])),
    Math.atan2(a[1], a[0]),
  ].map((v) => (v * 180) / Math.PI)
  const points = res.faceLandmarks[0].flatMap((p) =>
    [p.x, p.y].map((v) => Math.max(0, Math.min(4096, Math.round(v * 4096)))),
  )
  return { ...motion.update(angles, ts), points }
}
self.onmessage = ({ data }) => {
  if (data === 'reset') {
    motion = new Motion()
    return
  }
  try {
    postMessage(analyse(data.image, data.ts))
  } catch {
    postMessage({ state: 'error' })
  } finally {
    data.image.close()
  }
}
init().catch((e) => {
  console.warn('Face Landmarker', e.message)
  postMessage({ state: 'error' })
})
