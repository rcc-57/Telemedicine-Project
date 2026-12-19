import {
  createIcons,
  Activity,
  FlaskConical,
  Signal,
  Settings2,
  Video,
  VideoOff,
  Plus,
  ArrowRight,
  Copy,
  UserPlus,
  ScanFace,
  Scan,
  PhoneOff,
  MessageCircle,
  AudioLines,
  X,
  Paperclip,
  SendHorizontal,
  Info,
  Download,
  ShieldCheck,
  Mic,
  MicOff,
  Volume2,
  VolumeX,
  Maximize2,
  MessagesSquare,
  Stethoscope,
  UserRound,
  Check,
} from 'lucide'
import { Media } from './media.js'

const icons = {
  Activity,
  FlaskConical,
  Signal,
  Settings2,
  Video,
  VideoOff,
  Plus,
  ArrowRight,
  Copy,
  UserPlus,
  ScanFace,
  Scan,
  PhoneOff,
  MessageCircle,
  AudioLines,
  X,
  Paperclip,
  SendHorizontal,
  Info,
  Download,
  ShieldCheck,
  Mic,
  MicOff,
  Volume2,
  VolumeX,
  Maximize2,
  MessagesSquare,
  Stethoscope,
  UserRound,
  Check,
}
const paint = () => createIcons({ icons })
const $ = (id) => document.getElementById(id)
const icon = (name) => '<i data-lucide="' + name + '"></i>'
const name = (role) => (role === 'doctor' ? 'Врач' : 'Пациент')
const at = (t) => new Date(t).toLocaleTimeString('ru-RU')
let cfg,
  session,
  ws,
  epoch,
  media,
  paired = false,
  ai = 'off',
  timer,
  retry,
  disconnectedAt,
  toastTimer,
  chat = true
let rows = [],
  messages = new Set(),
  lastRows = [],
  preferences = {},
  started = 0,
  expired = false,
  modal = ''
const doctor = () => session?.role === 'doctor'
function notify(text) {
  clearTimeout(toastTimer)
  $('toast').textContent = text
  $('toast').hidden = false
  toastTimer = setTimeout(() => ($('toast').hidden = true), 4400)
}
function popup(title, body, kind = '') {
  modal = kind
  $('dialogBody').innerHTML = '<h2>' + title + '</h2>' + body
  if (!$('dialog').open) $('dialog').showModal()
  paint()
}
const hideDialog = () => $('dialog').close()
$('close').onclick = hideDialog
function send(type, extra = {}) {
  if (ws?.readyState !== 1 || !session) return false
  ws.send(JSON.stringify({ type, epoch, ...extra }))
  return true
}
function tile(local, role) {
  const key = local ? 'local' : 'remote'
  return (
    '<div class="tile ' +
    key +
    ' ' +
    role +
    '" id="' +
    key +
    'Tile">' +
    '<div class="avatar"><div class="portrait">' +
    icon(role === 'doctor' ? 'stethoscope' : 'user-round') +
    '</div><span>Камера выключена</span></div>' +
    '<video hidden playsinline autoplay ' +
    (local ? 'muted' : '') +
    ' id="' +
    key +
    'Video"></video>' +
    '<canvas id="' +
    key +
    'Canvas"></canvas><div class="tileTop"><span class="tag">' +
    name(role) +
    (local ? ' · Вы' : '') +
    '</span><button class="expand" aria-label="На весь экран" title="На весь экран">' +
    icon('maximize-2') +
    '</button></div><div class="mutedMic">' +
    icon('mic-off') +
    '</div></div>'
  )
}
function tiles() {
  $('tiles').innerHTML = tile(true, session.role) + tile(false, doctor() ? 'patient' : 'doctor')
  for (const btn of document.querySelectorAll('.expand'))
    btn.onclick = () => {
      if (document.fullscreenElement) document.exitFullscreen()
      else
        btn
          .closest('.tile')
          .requestFullscreen()
          .catch(() => notify('Полный экран недоступен'))
    }
  paint()
}
function control(id, on, glyph, text) {
  const el = $(id)
  if (el.dataset.icon !== glyph) {
    el.innerHTML = icon(glyph) + '<span>' + text + '</span>'
    el.dataset.icon = glyph
    el.title = text
    el.setAttribute('aria-label', text)
  }
  el.setAttribute('aria-pressed', String(!!on))
}
function update() {
  if (!media || media.closed) return
  const m = media,
    peer = m.remoteState,
    connected = m.pc?.connectionState === 'connected'
  const status = disconnectedAt
    ? 'Восстановление'
    : !paired
      ? 'Ожидание'
      : connected
        ? 'На связи'
        : 'Соединение…'
  $('connection').classList.toggle('online', connected && paired)
  $('connection').querySelector('span').textContent = status
  $('localVideo').hidden = !m.video
  $('localTile').querySelector('.tag').textContent =
    name(session.role) + ' · Вы' + (m.test ? ' · Тест' : '')
  $('remoteTile').querySelector('.tag').textContent =
    (doctor() ? 'Пациент' : 'Врач') + (peer.test ? ' · Тест' : '')
  $('remoteVideo').hidden = !peer.video || !connected
  $('remoteTile').querySelector('.avatar span').textContent = paired
    ? 'Камера выключена'
    : 'Ожидание собеседника'
  $('localTile').querySelector('.mutedMic').hidden = !!m.audio
  $('remoteTile').querySelector('.mutedMic').hidden = !!peer.audio
  $('draft').disabled = $('send').disabled = $('attach').disabled = !paired
  $('start').disabled = !paired || !cfg.ai
  $('demo').classList.toggle('enabled', !!m.test)
  $('demo').querySelector('span').textContent = m.test ? 'Тестовые источники' : 'Демо'
  control('mic', m.audio, m.audio ? 'mic' : 'mic-off', 'Микрофон')
  control('camera', m.video, m.video ? 'video' : 'video-off', 'Камера')
  control('speaker', m.speaker, m.speaker ? 'volume-2' : 'volume-x', 'Звук')
  for (const el of document.querySelectorAll('[data-mode]'))
    el.classList.toggle('active', el.dataset.mode === m.mode)
  paint()
}
function resetLists() {
  messages.clear()
  rows = []
  $('draft').value = ''
  $('messages').innerHTML =
    '<div class="empty"><div>' +
    icon('messages-square') +
    '</div><strong>Начните диалог</strong>Здесь появятся сообщения и изображения участников</div>'
  $('rows').innerHTML =
    '<div class="empty"><div>' +
    icon('audio-lines') +
    '</div><strong>Транскрипт консультации</strong>Здесь появятся обработанные реплики врача и пациента</div>'
  $('export').disabled = true
  $('chatTab').querySelector('b').hidden = $('textTab').querySelector('b').hidden = true
  paint()
}
const masks = {
  ИМЯ: ['имя', '#ceabff'],
  АДРЕС: ['адрес', '#89caff'],
  ПОЧТА: ['почта', '#ffb46b'],
  ДОКУМЕНТ: ['документ', '#ff8a96'],
  ДАТА_РОЖДЕНИЯ: ['дата рождения', '#ffe083'],
  ОРГАНИЗАЦИЯ: ['организация', '#ffa1d9'],
}
const maskPattern = /\[([А-Я_]+)_\d+\]/g
function cleanText(el, text) {
  let cursor = 0
  for (const match of text.matchAll(maskPattern)) {
    const mask = masks[match[1]]
    if (!mask) continue
    el.append(text.slice(cursor, match.index))
    const tag = document.createElement('mark')
    tag.textContent = mask[0]
    tag.style.color = mask[1]
    el.append(tag)
    cursor = match.index + match[0].length
  }
  el.append(text.slice(cursor))
}
function append(row, speech = false) {
  if (speech) {
    if (rows.some((r) => r.id === row.id)) return
    rows.push(row)
    rows.sort((a, b) => a.at - b.at || a.id - b.id)
  } else {
    const key = row.role + row.id
    if (messages.has(key)) return
    messages.add(key)
  }
  const list = $(speech ? 'rows' : 'messages')
  list.querySelector('.empty')?.remove()
  const el = document.createElement('div')
  el.className = 'bubble ' + row.role + (!speech && row.role === session.role ? ' mine' : '')
  el.innerHTML = '<div class="meta"><b>' + name(row.role) + '</b>' + at(row.at) + '</div>'
  if (row.image) {
    const link = document.createElement('a'),
      img = new Image()
    link.download = 'image.' + row.image.split(';')[0].split('/')[1]
    link.href = img.src = row.image
    img.alt = 'Скачать изображение'
    img.onload = () => (list.scrollTop = list.scrollHeight)
    link.append(img)
    el.append(link)
  } else if (speech) cleanText(el, row.text)
  else el.append(row.text)
  list.insertBefore(el, speech ? list.children[rows.indexOf(row)] || null : null)
  list.scrollTop = list.scrollHeight
  $('export').disabled = !rows.length
  if (chat === speech) $(speech ? 'textTab' : 'chatTab').querySelector('b').hidden = false
  if (!$('side').classList.contains('show')) $('showSide').classList.add('unread')
}
function exportRows(items) {
  const body = items
    .map(
      (r) =>
        at(r.at) +
        ' · ' +
        name(r.role) +
        '\n' +
        r.text.replace(maskPattern, (m, k) => '[' + (masks[k]?.[0] || 'скрыто') + ']'),
    )
    .join('\n\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([body], { type: 'text/plain;charset=utf-8' }))
  a.download = 'consultation.txt'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 2000)
}
$('export').onclick = () => doctor() && exportRows(rows)
$('lastExport').onclick = () => exportRows(lastRows)
function tab(value) {
  chat = value
  $('chat').hidden = !chat
  $('transcript').hidden = chat
  $('chatTab').classList.toggle('active', chat)
  $('textTab').classList.toggle('active', !chat)
  $(chat ? 'chatTab' : 'textTab').querySelector('b').hidden = true
  const list = $(chat ? 'messages' : 'rows')
  list.scrollTop = list.scrollHeight
}
$('chatTab').onclick = () => tab(true)
$('textTab').onclick = () => tab(false)
$('showSide').onclick = () => {
  $('side').classList.add('show')
  $('showSide').classList.remove('unread')
}
$('closeSide').onclick = () => $('side').classList.remove('show')
$('composer').onsubmit = (e) => {
  e.preventDefault()
  const text = $('draft').value.trim()
  if (!text) return
  if (new TextEncoder().encode(text).length > 4000) return notify('Максимум 4000 байт текста')
  if (send('chat', { id: crypto.randomUUID(), text })) $('draft').value = ''
}
$('attach').onclick = () => $('file').click()
$('file').onchange = async () => {
  const file = $('file').files[0],
    current = session,
    scope = epoch
  if (!file) return
  $('file').value = ''
  if (file.size > 5 * 1024 * 1024) return notify('Максимальный размер — 5 МБ')
  try {
    let blob = file
    if (/\.hei[cf]$/i.test(file.name)) {
      const bm = await createImageBitmap(file),
        c = document.createElement('canvas')
      c.width = bm.width
      c.height = bm.height
      c.getContext('2d').drawImage(bm, 0, 0)
      bm.close()
      blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', 0.9))
    }
    const sha = [...new Uint8Array(await crypto.subtle.digest('SHA-256', await blob.arrayBuffer()))]
      .map((x) => x.toString(16).padStart(2, '0'))
      .join('')
    const reader = new FileReader()
    reader.onload = () => {
      if (current === session && scope === epoch)
        send('chat', { id: crypto.randomUUID(), sha, image: reader.result.split(',')[1] })
    }
    reader.readAsDataURL(blob)
  } catch {
    notify('Не удалось прочитать файл. Выберите JPEG или PNG.')
  }
}
function setAi(state, run = 0) {
  ai = state
  media?.setRun(state === 'on' ? run : 0)
  $('start').hidden = $('export').hidden = !doctor()
  $('revoke').hidden = doctor() || state === 'off'
  $('revoke').textContent = state === 'ask' ? 'Ответить на запрос' : 'Отозвать согласие'
  $('start').textContent = state === 'off' ? 'Включить транскрибацию' : 'Остановить транскрибацию'
  $('aiStatus').textContent = !cfg.ai
    ? 'Whisper или Ollama недоступны'
    : state === 'ask'
      ? 'Ожидаем согласие пациента'
      : state === 'on'
        ? 'Слушаем участников'
        : doctor()
          ? 'Расшифровка на компьютере врача'
          : 'Транскрибацию включает врач'
  $('textTab').classList.toggle('recording', state === 'on')
  if (state === 'ask' && !doctor()) askAi()
  else if (modal === 'ai' && $('dialog').open) hideDialog()
  if (state === 'on') notify('Транскрибация включена. Номера телефонов остаются видимыми.')
}
function askAi() {
  popup(
    'Разрешить транскрибацию?',
    '<p>Звук обоих микрофонов обрабатывается на компьютере врача. Оба участника увидят текст, врач сможет его скачать. Номера телефонов не скрываются. Обработку можно остановить в любой момент.</p><button class="primary" id="allow">Разрешить</button><button id="deny">Отказаться</button>',
    'ai',
  )
  $('allow').onclick = () => {
    send('allow')
    hideDialog()
  }
  $('deny').onclick = () => {
    send('revoke')
    hideDialog()
  }
}
function askTrack() {
  popup(
    'Включить трекинг лица?',
    '<p>Ваш браузер определит положение головы. Рамку, опорные точки, углы и движения увидит врач. Вы можете отключить трекинг под видео.</p><button id="agree" class="primary">Включить</button><button id="decline">Только видео</button>',
    'track',
  )
  $('agree').onclick = () => {
    hideDialog()
    media.trackingAllowed = true
    media.setMode(media.mode)
  }
  $('decline').onclick = () => {
    hideDialog()
    media.setMode('off')
  }
}
$('start').onclick = () => send(ai === 'off' ? 'start' : 'stop')
$('revoke').onclick = () => (ai === 'ask' ? askAi() : send('revoke'))
$('mic').onclick = () => media.toggle('audio')
$('camera').onclick = () => media.toggle('video')
$('speaker').onclick = () => {
  media.speaker = !media.speaker
  media.other.muted = !media.speaker
  media.play()
  update()
}
$('calibrate').onclick = () => media.calibrate()
for (const b of document.querySelectorAll('[data-mode]')) b.onclick = () => media.setMode(b.dataset.mode)
$('demo').onclick = () => {
  if (!media) return
  popup(
    'Проверка без камеры',
    '<p>В этом окне можно заменить камеру тестовым портретом, а микрофон — синтезированной фразой. Фраза повторяется каждые 12 секунд. Включите пример в обоих окнах для проверки двух ролей.</p><button class="primary" id="example">' +
      (media.test ? 'Вернуть реальные устройства' : 'Включить тестовые источники') +
      '</button><button id="another">Открыть окно пациента</button>',
  )
  $('another').hidden = !doctor()
  $('another').onclick = () => window.open('/#patient-' + session.code, '_blank', 'noopener')
  $('example').onclick = async () => {
    hideDialog()
    const m = media
    await Promise.all(['audio', 'video'].map((k) => m.toggle(k, false)))
    m.test = !m.test
    m.trackingAllowed = false
    if (m.test) await Promise.all(['audio', 'video'].map((k) => m.toggle(k, true)))
    m.announce()
  }
}
function copy(value) {
  navigator.clipboard
    .writeText(value)
    .then(() => notify('Скопировано'))
    .catch(() => notify('Скопируйте вручную: ' + value))
}
$('copy').onclick = () => copy(session.code)
$('invite').onclick = () => {
  const addr = cfg.address || location.origin + '/#patient'
  popup(
    'Пригласить пациента',
    '<p>Код комнаты <b>' +
      session.code +
      '</b></p><p>' +
      (cfg.demo ? 'На этом Mac' : 'В общей сети Wi-Fi') +
      ' откройте<br><b>' +
      addr +
      '</b></p><button class="primary" id="link">Скопировать адрес</button>' +
      (cfg.demo
        ? '<button id="openPatient">Открыть пациента</button>'
        : '<small>На Windows предварительно настройте доверие к Svyaz.cer по инструкции.</small>'),
  )
  $('link').onclick = () => {
    hideDialog()
    copy(addr)
  }
  if (cfg.demo)
    $('openPatient').onclick = () => {
      hideDialog()
      window.open('/#patient-' + session.code, '_blank', 'noopener')
    }
}
$('network').onclick = async () => {
  let details = ''
  if (media?.pc) {
    const stats = await media.pc.getStats()
    for (const s of stats.values()) {
      if (s.type === 'candidate-pair' && s.nominated && s.currentRoundTripTime != null)
        details += '<p>Время отклика · ' + Math.round(s.currentRoundTripTime * 1000) + ' мс</p>'
      if (s.type === 'inbound-rtp' && s.kind === 'video' && s.frameWidth)
        details +=
          '<p>Входящее видео · ' +
          s.frameWidth +
          '×' +
          s.frameHeight +
          ' · ' +
          (s.framesPerSecond || 0) +
          ' кадр/с</p>'
    }
  }
  popup(
    'Состояние системы',
    '<p>Режим · ' +
      (cfg.demo ? 'Два окна на Mac' : 'Локальная сеть') +
      '</p><p>Доступ к устройствам · ' +
      (isSecureContext ? 'защищённый контекст' : 'требуется HTTPS') +
      '</p><p>Речевые модели · ' +
      (cfg.ai ? 'установлены' : 'недоступны') +
      '</p>' +
      details,
  )
}
$('settings').onclick = async () => {
  const list = await navigator.mediaDevices.enumerateDevices().catch(() => [])
  popup(
    'Устройства',
    '<p>Названия появятся после разрешения доступа. Используйте наушники для проверки двух окон.</p><div id="options"></div><button id="apply" class="primary">Применить</button>',
  )
  const opts = {}
  for (const [key, kind, label] of [
    ['audio', 'audioinput', 'Микрофон'],
    ['video', 'videoinput', 'Камера'],
    ['output', 'audiooutput', 'Динамики'],
  ]) {
    if (key === 'output' && !HTMLMediaElement.prototype.setSinkId) continue
    const select = (opts[key] = document.createElement('select'))
    select.add(new Option('Системное устройство', ''))
    list
      .filter((d) => d.kind === kind && d.deviceId)
      .forEach((d, i) => select.add(new Option(d.label || label + ' ' + (i + 1), d.deviceId)))
    select.value = preferences[key] || ''
    $('options').append(label, select)
  }
  $('apply').onclick = async () => {
    hideDialog()
    for (const [k, el] of Object.entries(opts)) {
      if (el.value === (preferences[k] || '')) continue
      preferences[k] = el.value
      if (!media) continue
      if (k === 'output')
        await media.other.setSinkId(el.value).catch(() => notify('Недоступен выбранный выход'))
      else if (media[k]) await media.toggle(k, true)
    }
  }
}
function clock() {
  const elapsed = Math.max(0, Math.floor((Date.now() - started) / 1000))
  $('clock').textContent = [Math.floor(elapsed / 60), elapsed % 60]
    .map((v) => String(v).padStart(2, '0'))
    .join(':')
  if (elapsed >= 3300 && !expired) {
    notify('До закрытия комнаты осталось менее 5 минут')
    expired = true
  }
}
function end(reason, leave = false) {
  clearInterval(timer)
  clearTimeout(retry)
  if (leave) send('leave')
  lastRows = doctor() && leave ? rows : []
  $('lastExport').hidden = !lastRows.length
  session = null
  paired = false
  disconnectedAt = 0
  epoch = 0
  const socket = ws
  ws = null
  socket?.close()
  media?.close()
  media = null
  hideDialog()
  resetLists()
  $('tiles').replaceChildren()
  $('code').textContent = ''
  $('call').hidden = true
  $('lobby').hidden = false
  $('demo').hidden = true
  document.title = 'Связь · Видеоконсультация'
  $('showSide').classList.remove('unread')
  $('lobbyStatus').textContent = reason
  $('create').disabled = $('join').disabled = false
  $('side').classList.remove('show')
}
async function receive(m) {
  if (m.type === 'denied' || m.type === 'ended') return end(m.text || 'Врач завершил консультацию')
  if (m.type === 'joined') {
    const resume = !!session
    if (resume && epoch !== m.epoch) {
      resetLists()
      media.generation++
      media.stopTrack('audio')
      media.stopTrack('video')
      media.test = false
    }
    session = m
    disconnectedAt = 0
    epoch = m.epoch
    if (!resume) {
      lastRows = []
      expired = false
      started = m.created
      $('code').textContent = m.code
      $('invite').hidden = !doctor()
      $('call').hidden = false
      $('lobby').hidden = true
      $('demo').hidden = !cfg.demo
      document.title = name(m.role) + ' · ' + m.code + ' · Связь'
      tiles()
      resetLists()
      tab(true)
      media = new Media(doctor(), send, () => ws, notify, update, askTrack)
      media.devices = preferences
      media.other.muted = false
      if (preferences.output) media.other.setSinkId(preferences.output).catch(() => {})
      setAi('off')
      clock()
      timer = setInterval(clock, 1000)
      update()
    }
    return
  }
  if (m.type === 'pair') {
    if (m.epoch !== epoch) {
      epoch = m.epoch
      resetLists()
      setAi('off')
      if (!m.ready && !m.reconnect) {
        media.generation++
        media.stopTrack('audio')
        media.stopTrack('video')
        media.test = false
      }
    }
    paired = m.ready
    if (paired) await media.connect()
    else {
      media.disconnect()
      if (m.reconnect) notify('Собеседник восстанавливает соединение')
    }
    update()
    return
  }
  if (!session || m.epoch !== epoch) return
  switch (m.type) {
    case 'ai':
      setAi(m.state, m.run)
      break
    case 'message':
      append(m.row)
      break
    case 'row':
      append(m.row, true)
      break
    case 'progress':
      if (ai === 'on') $('aiStatus').textContent = m.text
      break
    case 'notice':
      notify(m.text)
      break
    default:
      await media.signal(m.type, m.data)
  }
}
function openSocket(hello) {
  $('lobbyStatus').textContent = 'Подключение…'
  $('create').disabled = $('join').disabled = true
  const socket = (ws = new WebSocket(location.origin.replace(/^http/, 'ws') + '/ws'))
  socket.onopen = () => socket.send(JSON.stringify(hello))
  let chain = Promise.resolve()
  socket.onmessage = (e) => {
    chain = chain
      .then(() => socket === ws && receive(JSON.parse(e.data)))
      .catch((e) => {
        console.warn('Ошибка события', e.name, e.message)
        notify('Не удалось обновить соединение. Проверьте сеть.')
      })
  }
  socket.onclose = () => {
    if (socket !== ws) return
    if (!session) return end('Сервер недоступен. Проверьте адрес.')
    disconnectedAt ||= Date.now()
    paired = false
    media.disconnect()
    setAi('off')
    if (Date.now() - disconnectedAt > 26000) return end('Соединение потеряно. Войдите заново.')
    retry = setTimeout(
      () => openSocket({ type: 'resume', code: session.code, role: session.role, token: session.token }),
      1100,
    )
  }
}
$('hangup').onclick = () => end('Консультация завершена', true)
$('home').onclick = (e) => {
  e.preventDefault()
  if (!session) location.reload()
}
$('create').onclick = () => openSocket({ type: 'create' })
$('joinForm').onsubmit = (e) => {
  e.preventDefault()
  const code = $('joinCode').value.trim().toUpperCase()
  if (!/^[A-F0-9]{6}$/.test(code))
    return ($('lobbyStatus').textContent = 'Введите 6 символов от 0 до 9 и от A до F')
  openSocket({ type: 'join', code })
}
window.addEventListener('pagehide', () => send('leave'))
async function init() {
  paint()
  cfg = await (await fetch('/config')).json()
  const param = location.hash.slice(1)
  history.replaceState(null, '', '/')
  $('lobby').hidden = false
  $('netText').textContent = cfg.demo ? 'На этом Mac' : 'Локальная сеть'
  $('or').hidden = $('create').hidden = !cfg.local || param.startsWith('patient')
  if (!$('create').hidden) $('intro').textContent = 'Начните консультацию в роли врача'
  if (cfg.local && param === 'doctor') $('create').click()
  if (param.startsWith('patient-')) {
    $('joinCode').value = param.slice(8)
    $('joinForm').requestSubmit()
  }
}
init().catch(() => {
  $('lobby').hidden = false
  $('lobbyStatus').textContent = 'Проверьте соединение и обновите страницу'
})
