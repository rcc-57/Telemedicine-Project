import { FaceLandmarker } from '@mediapipe/tasks-vision'
const $ = (id) => document.getElementById(id)
const labels = {
  off: 'Трекинг выключен',
  none: 'Лицо не найдено',
  many: 'В кадре несколько лиц',
  loading: 'Загрузка модели…',
  error: 'Трекинг недоступен',
  waiting: 'Ожидаем данные…',
  camera: 'Камера пациента выключена',
}

export class Media {
  constructor(doctor, send, socket, notify, update, confirmTracking) {
    this.doctor = doctor
    this.send = send
    this.socket = socket
    this.notify = notify
    this.update = update
    this.confirmTracking = confirmTracking
    this.local = new MediaStream()
    this.remote = new MediaStream()
    this.own = $('localVideo')
    this.other = $('remoteVideo')
    this.own.srcObject = this.local
    this.other.srcObject = this.remote
    this.patient = doctor ? this.other : this.own
    this.canvas = $(doctor ? 'remoteCanvas' : 'localCanvas')
    this.mode = 'box'
    this.speaker = true
    this.run = 0
    this.devices = {}
    this.generation = 0
    this.remoteState = {}
    this.trackingAllowed = false
    this.timer = setInterval(() => this.tick(), 100)
    this.update()
  }
  async play() {
    if (
      !this.other.srcObject?.getTracks().length ||
      (!this.remoteState.audio && !this.remoteState.video)
    )
      return
    try {
      await this.other.play()
    } catch {
      if (!this.other.muted) {
        this.other.muted = true
        this.speaker = false
        this.notify('Нажмите «Звук», чтобы услышать собеседника')
        this.update()
      }
      this.other.play().catch(() => {})
    }
  }
  async connect() {
    this.disconnect()
    const pc = (this.pc = new RTCPeerConnection({ iceServers: [] }))
    clearTimeout(this.connectTimer)
    this.connectTimer = setTimeout(() => {
      if (pc === this.pc && pc.connectionState !== 'connected') {
        this.notify('Медиа не подключились. Проверьте Wi-Fi, VPN и доступ к локальной сети.')
      }
    }, 8500)
    this.candidates = []
    this.trans = {}
    if (this.doctor)
      for (const kind of ['audio', 'video']) {
        const t = (this.trans[kind] = pc.addTransceiver(kind, { direction: 'sendrecv' }))
        const track = this.local.getTracks().find((x) => x.kind === kind)
        if (track) await t.sender.replaceTrack(track)
      }
    const dc = (this.dc = pc.createDataChannel('face', {
      negotiated: true,
      id: 1,
      ordered: false,
      maxRetransmits: 0,
    }))
    dc.onmessage = ({ data }) => {
      if (!this.doctor || pc !== this.pc || data.length > 12000) return
      try {
        const f = JSON.parse(data)
        if (f.seq <= this.lastSeq || !Number.isSafeInteger(f.seq)) return
        this.lastSeq = f.seq
        this.showFace(f)
      } catch {}
    }
    pc.ontrack = ({ track }) => {
      if (pc !== this.pc) return
      this.remote.addTrack(track)
      track.onunmute = () => {
        this.play()
        this.update()
      }
      this.play()
    }
    pc.onicecandidate = ({ candidate }) => {
      if (candidate && pc === this.pc) this.send('ice', { data: candidate })
    }
    pc.onconnectionstatechange = () => {
      if (pc !== this.pc) return
      this.update()
      if (pc.connectionState === 'failed' || pc.connectionState === 'disconnected') {
        clearTimeout(this.retry)
        this.retry = setTimeout(() => {
          if (pc === this.pc && pc.connectionState !== 'connected') {
            if (this.doctor) this.connect()
            else this.send('restart')
          }
        }, 4000)
      }
    }
    this.announce()
    if (this.doctor) {
      await pc.setLocalDescription(await pc.createOffer())
      if (pc === this.pc) this.send('offer', { data: pc.localDescription })
    }
  }
  async signal(type, data) {
    if (type === 'devices') {
      this.remoteState = data || {}
      this.play()
      this.update()
      return
    }
    if (type === 'restart' && this.doctor) {
      await this.connect()
      return
    }
    if (type === 'calibrate') {
      this.calibrate(false)
      return
    }
    if (type === 'offer' && (!this.pc || this.pc.remoteDescription)) {
      const devices = this.remoteState
      await this.connect()
      this.remoteState = devices
      this.announce()
    }
    const pc = this.pc
    if (!pc) return
    if (type === 'ice') {
      const alternatives = [data]
      // The signaling server observes the LAN address even when the OS prefers a VPN.
      if (data.lan && data.candidate.includes(' typ host ') && / udp /i.test(data.candidate)) {
        const fields = data.candidate.split(' ')
        fields[4] = data.lan
        alternatives.unshift({ ...data, candidate: fields.join(' ') })
      }
      for (const entry of alternatives) {
        if (!pc.remoteDescription) this.candidates.push(entry)
        else await pc.addIceCandidate(entry)
      }
    } else if (type === 'offer' || type === 'answer') {
      await pc.setRemoteDescription(data)
      if (type === 'offer') {
        for (const t of pc.getTransceivers()) {
          const kind = t.receiver.track.kind
          t.direction = 'sendrecv'
          this.trans[kind] = t
          await t.sender.replaceTrack(this[kind] || null)
        }
        await pc.setLocalDescription(await pc.createAnswer())
        this.send('answer', { data: pc.localDescription })
      }
      for (const c of this.candidates.splice(0)) await pc.addIceCandidate(c)
    }
  }
  disconnect() {
    clearTimeout(this.connectTimer)
    clearTimeout(this.retry)
    this.lastSeq = -1
    this.seq = 0
    this.dc?.close()
    this.pc?.close()
    this.pc = null
    this.trans = {}
    this.remote = new MediaStream()
    this.other.srcObject = this.remote
    this.remoteState = {}
    if (this.doctor) this.showFace({ state: 'camera' })
    this.update()
  }
  announce() {
    this.send('devices', {
      data: {
        video: !!this.video,
        audio: !!this.audio,
        tracking: this.trackingAllowed && this.mode !== 'off',
        test: this.test,
      },
    })
    this.update()
  }
  async exampleVideo() {
    const c = document.createElement('canvas'),
      ctx = c.getContext('2d')
    c.width = 640
    c.height = 480
    const img = new Image()
    img.src = '/portrait.png'
    await img.decode()
    const draw = () => {
      const dx = 16 * Math.sin(performance.now() / 1700)
      if (!this.doctor) {
        ctx.drawImage(img, 62 + dx, 0, 320, 240, 0, 0, 640, 480)
        return
      }
      const g = ctx.createRadialGradient(320, 220, 0, 320, 220, 450)
      g.addColorStop(0, '#2d645d')
      g.addColorStop(1, '#132333')
      ctx.fillStyle = g
      ctx.fillRect(0, 0, 640, 480)
      ctx.fillStyle = '#8de4bb'
      for (let i = 0; i < 41; i++) {
        const amp =
          6 +
          Math.pow(Math.cos((i - 20) * 0.076), 2) *
            Math.abs(Math.sin(i * 0.68 + performance.now() / 450)) *
            100
        ctx.beginPath()
        ctx.roundRect(76 + i * 12, 240 - amp, 7, amp * 2, 4)
        ctx.fill()
      }
    }
    draw()
    this.drawTimer = setInterval(draw, 1000 / 15)
    return c.captureStream(15).getVideoTracks()[0]
  }
  async exampleAudio() {
    const ac = (this.testContext = new AudioContext())
    await ac.resume()
    const dest = ac.createMediaStreamDestination()
    const wav = await ac.decodeAudioData(
      await (await fetch(this.doctor ? '/doctor.wav' : '/patient.wav')).arrayBuffer(),
    )
    const play = () => {
      const source = ac.createBufferSource()
      source.buffer = wav
      source.connect(dest)
      source.start()
    }
    play()
    this.replay = setInterval(play, 12000)
    return dest.stream.getAudioTracks()[0]
  }
  async toggle(kind, enable = !this[kind]) {
    if (this.busy?.[kind] || this.closed) return
    this.busy ??= {}
    this.busy[kind] = true
    const generation = this.generation
    try {
      this.stopTrack(kind)
      if (enable) {
        const id = this.devices[kind]
        const options =
          kind === 'audio'
            ? { echoCancellation: true, noiseSuppression: true }
            : { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 20 } }
        if (id) options.deviceId = { exact: id }
        const track = this.test
          ? await (kind === 'audio' ? this.exampleAudio() : this.exampleVideo())
          : (await navigator.mediaDevices.getUserMedia({ [kind]: options })).getTracks()[0]
        if (this.closed || generation !== this.generation) {
          track.stop()
          this.stopTrack(kind)
          return
        }
        this[kind] = track
        this.local.addTrack(track)
        track.onended = () => {
          this.toggle(kind, false)
          this.notify('Устройство отключено')
        }
        if (kind === 'audio') {
          try {
            await this.monitor(track)
          } catch {
            this.notify('Нет доступа к обработке аудио. Проверьте настройки браузера.')
          }
        }
        if (kind === 'video' && !this.doctor) {
          if (this.test) this.trackingAllowed = true
          else if (this.mode !== 'off' && !this.trackingAllowed) this.confirmTracking()
          this.startTracker()
        }
      }
      await this.trans?.[kind]?.sender.replaceTrack(this[kind] || null)
      if (kind === 'video' && this.video) this.own.play().catch(() => {})
    } catch (e) {
      if (!this[kind]) this.stopTrack(kind)
      console.warn('Device:', e.name)
      this.notify(
        kind === 'video'
          ? 'Камера недоступна. Проверьте разрешение и выбранное устройство.'
          : 'Проверьте разрешение на микрофон и настройки звука.',
      )
    } finally {
      this.busy[kind] = false
      this.announce()
    }
  }
  stopTrack(kind) {
    if (kind === 'video') {
      clearInterval(this.drawTimer)
      if (!this.doctor) this.stopTracker()
    } else {
      clearInterval(this.replay)
      this.testContext?.close().catch(() => {})
      this.testContext = null
      this.audioContext?.close().catch(() => {})
      this.audioContext = null
      this.audioPort = null
      if (this.run && this.audio) {
        this.sendAudio()
        this.send('flush')
      }
      $('localTile')?.classList.remove('talking')
    }
    const track = this[kind]
    if (track) {
      this.local.removeTrack(track)
      track.stop()
      this[kind] = null
    }
  }
  async monitor(track) {
    const ac = (this.audioContext = new AudioContext({ sampleRate: 16000 }))
    await ac.resume()
    await ac.audioWorklet.addModule('/audio.js')
    if (ac !== this.audioContext) return
    const processor = new AudioWorkletNode(ac, 'pcm')
    this.audioPort = processor.port
    this.audioPort.postMessage(this.run)
    ac.createMediaStreamSource(new MediaStream([track])).connect(processor)
    processor.connect(ac.destination)
    let talking = false,
      ticks = 0
    processor.port.onmessage = ({ data: { run, samples } }) => {
      if (ac !== this.audioContext) return
      talking ||= samples.some((v) => Math.abs(v) > 1400)
      if (++ticks === 5) {
        $('localTile')?.classList.toggle('talking', talking)
        ticks = 0
        talking = false
      }
      if (!run || run !== this.run) return
      this.packet ??= new ArrayBuffer(3208)
      new Int16Array(this.packet, 8).set(samples, this.offset)
      this.offset += samples.length
      if (this.offset === 1600) this.sendAudio()
    }
  }
  sendAudio() {
    // Send the last complete 20 ms frames on mute, zero-padding to 100 ms.
    const packet = this.packet
    this.packet = null
    this.offset = 0
    if (!packet || !this.run) return
    const view = new DataView(packet)
    view.setUint32(0, this.run, true)
    view.setUint32(4, this.audioSeq++, true)
    const ws = this.socket()
    if (ws?.readyState === 1 && ws.bufferedAmount < 1024 * 1024) ws.send(packet)
  }
  setRun(run) {
    if (this.run !== run) {
      this.run = run
      this.audioSeq = 0
      this.packet = null
      this.offset = 0
      this.audioPort?.postMessage(run)
    }
  }
  setMode(mode) {
    this.mode = mode
    if (!this.doctor) {
      if (mode === 'off') {
        this.trackingAllowed = false
        this.stopTracker()
        this.share({ state: 'off' })
      } else if (this.video && !this.trackingAllowed) this.confirmTracking()
      else this.startTracker()
      this.announce()
    }
    this.render(this.face || {})
    this.update()
  }
  startTracker() {
    if (
      this.closed ||
      this.doctor ||
      this.worker ||
      !this.trackingAllowed ||
      !this.video ||
      this.mode === 'off'
    )
      return
    const worker = (this.worker = new Worker('/tracker.js'))
    this.showFace({ state: 'loading' })
    this.busyFrame = true
    worker.onmessage = ({ data }) => {
      if (worker !== this.worker) return
      this.busyFrame = false
      if (data.ready) return
      if (data.state === 'error') {
        this.stopTracker()
        this.showFace(data)
        return
      }
      this.showFace(data)
      this.share(data)
    }
    worker.onerror = () => {
      this.stopTracker()
      this.showFace({ state: 'error' })
    }
  }
  share(face) {
    if (this.dc?.readyState === 'open' && this.dc.bufferedAmount < 48000)
      this.dc.send(JSON.stringify({ ...face, seq: ++this.seq }))
  }
  stopTracker() {
    this.worker?.terminate()
    this.worker = null
    this.showFace({ state: 'camera' })
  }
  calibrate(send = true) {
    if (this.doctor && send) this.send('calibrate')
    this.worker?.postMessage('reset')
    this.notify('Смотрите прямо в камеру около двух секунд')
  }
  async tick() {
    if (
      this.worker &&
      !this.busyFrame &&
      this.own.readyState >= 2 &&
      this.own.currentTime !== this.videoTime
    ) {
      const worker = this.worker
      this.videoTime = this.own.currentTime
      this.busyFrame = true
      try {
        const image = await createImageBitmap(this.own)
        if (worker !== this.worker) {
          image.close()
          return
        }
        worker.postMessage({ image, ts: performance.now() }, [image])
      } catch {
        this.busyFrame = false
      }
    }
    const available = this.doctor ? this.remoteState.video : !!this.video
    const tracking = this.doctor ? this.remoteState.tracking : this.trackingAllowed
    if (!available || !tracking || this.mode === 'off')
      this.render({ state: available ? 'off' : 'camera' })
    else if (
      performance.now() - (this.lastFace || 0) > 600 &&
      !['loading', 'error'].includes(this.face?.state)
    )
      this.render({ state: 'waiting' })
  }
  showFace(face) {
    if (this.doctor && (!this.remoteState.tracking || !this.remoteState.video))
      face = { state: 'camera' }
    this.lastFace = performance.now()
    this.face = face
    this.render(face)
  }
  render(face) {
    if (this.closed) return
    const state = this.mode === 'off' ? 'off' : face.state || 'waiting'
    const ready = state === 'tracking'
    const text = ready
      ? face.label
      : state === 'calibrating'
        ? 'Калибровка • смотрите прямо ' + face.n + '/10'
        : labels[state]
    const node = $('faceState')
    if (node.textContent !== text) node.textContent = text
    node.classList.toggle('online', ready)
    $('calibrate').disabled = !ready && state !== 'calibrating'
    const metrics = $('metrics')
    if (ready) {
      const values = [
        ['Поворот', Math.round(face.yaw) + '°'],
        ['Наклон', Math.round(face.pitch) + '°'],
        ['Крен', Math.round(face.roll) + '°'],
        ['Кивки', +face.nods],
        ['Покачивания', +face.shakes],
      ]
      metrics.replaceChildren(
        ...values.map(([k, v]) => {
          const el = document.createElement('span'),
            b = document.createElement('b')
          b.textContent = v
          el.append(k + ' ', b)
          return el
        }),
      )
    } else if (metrics.childNodes.length) metrics.replaceChildren()
    const c = this.canvas,
      ctx = c.getContext('2d')
    ctx.clearRect(0, 0, c.width, c.height)
    if (!face.points || !['tracking', 'calibrating'].includes(state)) return
    const w = this.patient.videoWidth,
      h = this.patient.videoHeight
    if (!w || !h) return
    if (c.width !== w || c.height !== h) {
      c.width = w
      c.height = h
    }
    const p = face.points,
      x = (i) => (p[i * 2] * w) / 4096,
      y = (i) => (p[i * 2 + 1] * h) / 4096
    ctx.strokeStyle = '#7affa9'
    ctx.fillStyle = '#87ffbf'
    ctx.lineWidth = 2
    const xs = [],
      ys = []
    for (let i = 0; i < p.length / 2; i++) {
      xs.push(x(i))
      ys.push(y(i))
    }
    const left = Math.min(...xs),
      top = Math.min(...ys)
    ctx.strokeRect(left, top, Math.max(...xs) - left, Math.max(...ys) - top)
    if (this.mode === 'points') {
      for (const { start: i } of [...FaceLandmarker.FACE_LANDMARKS_CONTOURS, { start: 1 }]) {
        ctx.beginPath()
        ctx.arc(x(i), y(i), 1.8, 0, Math.PI * 2)
        ctx.fill()
      }
    } else if (this.mode === 'mesh') {
      ctx.lineWidth = 0.6
      ctx.strokeStyle = '#97ffdcad'
      ctx.beginPath()
      for (const { start: a, end: b } of FaceLandmarker.FACE_LANDMARKS_TESSELATION) {
        ctx.moveTo(x(a), y(a))
        ctx.lineTo(x(b), y(b))
      }
      ctx.stroke()
    }
  }
  close() {
    this.closed = true
    this.generation++
    clearInterval(this.timer)
    this.setRun(0)
    this.stopTrack('video')
    this.stopTrack('audio')
    this.disconnect()
    this.own.srcObject = this.other.srcObject = null
  }
}
