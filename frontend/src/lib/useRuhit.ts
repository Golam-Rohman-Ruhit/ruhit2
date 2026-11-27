/**
 * Ruhit 2 client.
 *
 * Voice input records with MediaRecorder, segments speech with an energy VAD,
 * and transcribes through the local Whisper endpoint (/api/stt). That removes
 * the browser SpeechRecognition limitation entirely: continuous background
 * listening works in the Electron window, on a hidden window, and offline.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  model?: string
  tier?: string
  tools?: string[]
  pending?: boolean
}

export type OrbState = 'idle' | 'thinking' | 'speaking' | 'listening'

const SESSION_KEY = 'ruhit2-session'
const VAD_THRESHOLD = 0.016 // RMS above which we consider it speech
const SILENCE_MS = 450 // silence that ends an utterance
const WAKE_WINDOW_MS = 9000 // keep listening for a command after the wake word
// One assistant, two names. Whisper reliably mis-hears "Ruhit" as রহিত /
// রুইত / "ru hit", so those variants wake it too.
const WAKE_RE =
  /(?:^|[^\w])(ruhit|ru\s*hit|jarvis)(?:\s*(?:2|two))?|(?:রুহি(?:ত|তো|তু)?|রহিত|রুইত|জার্ভিস)/i

function newId() {
  return Math.random().toString(36).slice(2, 10)
}

function sessionId() {
  let id = localStorage.getItem(SESSION_KEY)
  if (!id) {
    id = `s-${Date.now().toString(36)}`
    localStorage.setItem(SESSION_KEY, id)
  }
  return id
}

export function useRuhit() {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [state, setState] = useState<OrbState>('idle')
  const [level, setLevel] = useState(0)
  const [connected, setConnected] = useState(false)
  const [activeModel, setActiveModel] = useState('')
  const [activeTier, setActiveTier] = useState('')
  const [listening, setListening] = useState(false)
  const [wakeEnabled, setWakeEnabled] = useState(false)
  const [voiceReplies, setVoiceReplies] = useState(true)
  const [notice, setNotice] = useState('')
  const [heard, setHeard] = useState('')
  const [whatsappStatus, setWhatsappStatus] = useState('')
  const [whatsappQr, setWhatsappQr] = useState<string | null>(null)

  const ws = useRef<WebSocket | null>(null)
  const audioCtx = useRef<AudioContext | null>(null)
  const analyser = useRef<AnalyserNode | null>(null)
  const raf = useRef<number>(0)
  const current = useRef<string>('')
  const speakRef = useRef<(text: string) => Promise<void>>(async () => {})
  // Sentence-level speech queue: voice starts on the first finished sentence
  // instead of waiting for the whole answer.
  const speechChain = useRef<Promise<void>>(Promise.resolve())
  const speechBuf = useRef('')
  const speakChunk = useRef<(text: string) => void>(() => {})
  const ttsPlaying = useRef(false)
  const currentAudio = useRef<HTMLAudioElement | null>(null)

  // microphone / VAD
  const stream = useRef<MediaStream | null>(null)
  const recorder = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const vadTimer = useRef<number>(0)
  const speaking = useRef(false)
  const silence = useRef(0)
  const awakeUntil = useRef(0)
  const listeningRef = useRef(false)
  const wakeRef = useRef(false)

  // ---- audio level (drives the orb) --------------------------------------
  useEffect(() => {
    const tick = () => {
      if (analyser.current) {
        const data = new Uint8Array(analyser.current.frequencyBinCount)
        analyser.current.getByteFrequencyData(data)
        let sum = 0
        for (const v of data) sum += v
        setLevel(Math.min(1, sum / data.length / 90))
      }
      raf.current = requestAnimationFrame(tick)
    }
    raf.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf.current)
  }, [])

  // ---- websocket ---------------------------------------------------------
  const connect = useCallback(() => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    const socket = new WebSocket(`${proto}://${location.host}/ws`)
    ws.current = socket

    socket.onopen = () => setConnected(true)
    socket.onclose = () => {
      setConnected(false)
      setTimeout(connect, 1500)
    }

    socket.onmessage = (event) => {
      const msg = JSON.parse(event.data)
      if (msg.type === 'user_ack') {
        setState('thinking')
      } else if (msg.type === 'tier') {
        setActiveTier(msg.label)
        setMessages((prev) => {
          const next = [...prev]
          const last = next[next.length - 1]
          if (last && last.role === 'assistant') next[next.length - 1] = { ...last, tier: msg.label }
          return next
        })
      } else if (msg.type === 'model') {
        setActiveModel(msg.model)
        current.current = msg.model
      } else if (msg.type === 'fallback') {
        setNotice(`${msg.model} failed — trying next model`)
        setTimeout(() => setNotice(''), 3500)
      } else if (msg.type === 'token') {
        if (voiceReplies) {
          speechBuf.current += msg.text
          speakChunk.current(msg.text)
        }
        setState('speaking')
        setMessages((prev) => {
          const next = [...prev]
          const last = next[next.length - 1]
          if (last && last.role === 'assistant' && last.pending) {
            next[next.length - 1] = { ...last, text: last.text + msg.text, model: current.current }
          }
          return next
        })
      } else if (msg.type === 'tool') {
        setMessages((prev) => {
          const next = [...prev]
          const last = next[next.length - 1]
          if (last && last.role === 'assistant' && last.pending) {
            next[next.length - 1] = { ...last, tools: [...(last.tools || []), msg.name] }
          }
          return next
        })
      } else if (msg.type === 'done') {
        if (voiceReplies && speechBuf.current.trim()) {
          const rest = speechBuf.current.trim()
          speechBuf.current = ''
          speechChain.current = speechChain.current.then(() => speakRef.current(rest)).catch(() => {})
        }
        speechBuf.current = ''
        setMessages((prev) => {
          const next = [...prev]
          const last = next[next.length - 1]
          if (last && last.role === 'assistant') {
            next[next.length - 1] = { ...last, pending: false }
          }
          return next
        })
        setState('idle')
      } else if (msg.type === 'error') {
        setNotice(msg.message)
        setState('idle')
        if (voiceReplies) {
          void speakRef.current(
            msg.message.includes('all models')
              ? 'I could not reach any model, sir. Please check the network.'
              : msg.message,
          )
        }
        setMessages((prev) => [
          ...prev,
          { id: newId(), role: 'assistant', text: `⚠ ${msg.message}`, pending: false },
        ])
      }
    }
  }, [voiceReplies])

  useEffect(() => {
    connect()
    return () => ws.current?.close()
  }, [connect])

  // ---- TTS ---------------------------------------------------------------
  const speak = useCallback(async (text: string) => {
    const lang = /[ঀ-৿]/.test(text) ? 'bn' : 'en'
    const clean = text.replace(/[*_`#>]+/g, '').slice(0, 800)
    if (!clean.trim()) return

    if (!audioCtx.current) audioCtx.current = new AudioContext()
    if (!analyser.current) {
      analyser.current = audioCtx.current.createAnalyser()
      analyser.current.fftSize = 256
      analyser.current.connect(audioCtx.current.destination)
    }

    // Streaming playback: the <audio> element starts on the first chunk, so the
    // voice begins ~0.3-0.5 s after the first sentence instead of after the
    // whole file has been synthesised and downloaded.
    const url = `/api/tts/stream?lang=${lang}&text=${encodeURIComponent(clean)}`
    const el = new Audio()
    el.src = url
    el.preload = 'auto'
    currentAudio.current = el

    try {
      const source = audioCtx.current.createMediaElementSource(el)
      source.connect(analyser.current)
    } catch {
      /* element already attached — play without the analyser */
    }

    ttsPlaying.current = true
    setState('speaking')

    await new Promise<void>((resolve) => {
      const finish = () => {
        ttsPlaying.current = false
        currentAudio.current = null
        resolve()
      }
      el.onended = finish
      el.onerror = finish
      el.play().catch(finish)
    })
    setLevel(0)
    setState(listeningRef.current ? 'listening' : 'idle')
  }, [])
  speakRef.current = speak

  // Speak each completed sentence as soon as it exists (chained so clips never
  // overlap), which makes replies feel immediate.
  speakChunk.current = (incoming: string) => {
    if (!incoming) return
    const buf = speechBuf.current
    const match = buf.match(/^[\s\S]*?[.!?।](?=\s|$)/)
    if (!match || match[0].trim().length < 12) return
    const sentence = match[0].trim()
    speechBuf.current = buf.slice(match[0].length)
    speechChain.current = speechChain.current
      .then(() => speak(sentence))
      .catch(() => {})
  }

  // ---- send --------------------------------------------------------------
  const send = useCallback((text: string) => {
    const clean = text.trim()
    if (!clean || !ws.current || ws.current.readyState !== WebSocket.OPEN) return
    setMessages((prev) => [
      ...prev,
      { id: newId(), role: 'user', text: clean },
      { id: newId(), role: 'assistant', text: '', pending: true },
    ])
    setState('thinking')
    ws.current.send(JSON.stringify({ type: 'user', text: clean, session: sessionId() }))
  }, [])

  const handleTranscript = useCallback(
    (text: string) => {
      const clean = text.trim()
      if (!clean) return
      setHeard(clean)

      const isWake = WAKE_RE.test(clean)
      const command = clean.replace(WAKE_RE, '').replace(/^[,.\s]+/, '').trim()

      if (isWake) {
        awakeUntil.current = Date.now() + WAKE_WINDOW_MS
        // "Ruhit" turns the interface on, even if the window was hidden in
        // the tray.
        ;(window as any).ruhitDesktop?.showWindow?.()
        void speak('Hello Ruhit.')
        if (command) send(command)
        return
      }

      if (wakeRef.current && Date.now() < awakeUntil.current) {
        send(clean)
        return
      }

      // "jarvis"/"ruhit" heard as part of a longer sentence still counts.
      if (wakeRef.current && clean.length > 6 && /(open|close|search|what|how|tell|play|write|send|খোলো|বলো|খুঁজে|পাঠাও)/i.test(clean)) {
        awakeUntil.current = Date.now() + WAKE_WINDOW_MS
        ;(window as any).ruhitDesktop?.showWindow?.()
        send(clean)
        return
      }

      // Continuous mode without the wake word: ignore chatter.
      if (!wakeRef.current) send(clean)
    },
    [send, speak],
  )

  // ---- local Whisper transcription --------------------------------------
  const transcribe = useCallback(
    async (blob: Blob) => {
      try {
        const res = await fetch('/api/stt', {
          method: 'POST',
          headers: { 'Content-Type': blob.type || 'audio/webm' },
          body: blob,
        })
        if (!res.ok) {
          const err = await res.json().catch(() => ({}))
          setNotice(err.hint || err.error || 'speech engine unavailable')
          return
        }
        const data = await res.json()
        if (data.text) handleTranscript(data.text)
      } catch {
        setNotice('speech engine unreachable')
      }
    },
    [handleTranscript],
  )

  // ---- VAD recording loop ------------------------------------------------
  const startMic = useCallback(async () => {
    if (stream.current) return
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      })
      stream.current = media

      if (!audioCtx.current) audioCtx.current = new AudioContext()
      const micAnalyser = audioCtx.current.createAnalyser()
      micAnalyser.fftSize = 512
      audioCtx.current.createMediaStreamSource(media).connect(micAnalyser)

      const rec = new MediaRecorder(media, { mimeType: 'audio/webm' })
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.current.push(e.data)
      }
      rec.onstop = () => {
        const blob = new Blob(chunks.current, { type: 'audio/webm' })
        chunks.current = []
        if (blob.size > 3500) void transcribe(blob)
      }
      recorder.current = rec

      const buffer = new Uint8Array(micAnalyser.frequencyBinCount)
      vadTimer.current = window.setInterval(() => {
        if (!listeningRef.current) return
        // Never transcribe our own speech — otherwise the reply is captured
        // as a new command and the assistant talks to itself in a loop.
        if (ttsPlaying.current) {
          if (speaking.current) {
            speaking.current = false
            if (rec.state === 'recording') rec.stop()
          }
          return
        }
        micAnalyser.getByteTimeDomainData(buffer)
        let sum = 0
        for (let i = 0; i < buffer.length; i++) {
          const v = (buffer[i] - 128) / 128
          sum += v * v
        }
        const rms = Math.sqrt(sum / buffer.length)

        if (rms > VAD_THRESHOLD) {
          silence.current = 0
          // Barge-in: if the user starts talking while we speak, stop talking.
          if (ttsPlaying.current && currentAudio.current) {
            try { currentAudio.current.pause() } catch { /* ignore */ }
            ttsPlaying.current = false
          }
          if (!speaking.current) {
            speaking.current = true
            chunks.current = []
            if (rec.state === 'inactive') rec.start()
            setState('listening')
          }
        } else if (speaking.current) {
          silence.current += 120
          if (silence.current > SILENCE_MS) {
            speaking.current = false
            if (rec.state === 'recording') rec.stop()
            setState(wakeRef.current ? 'listening' : 'idle')
          }
        }
      }, 120)

      setListening(true)
      listeningRef.current = true
      setState('listening')
    } catch (err) {
      setNotice('Microphone unavailable — check Windows privacy settings.')
      console.warn(err)
    }
  }, [transcribe])

  const stopMic = useCallback(() => {
    listeningRef.current = false
    setListening(false)
    setState('idle')
    window.clearInterval(vadTimer.current)
    try {
      recorder.current?.stop()
    } catch {
      /* ignore */
    }
    stream.current?.getTracks().forEach((t) => t.stop())
    stream.current = null
    recorder.current = null
  }, [])

  const toggleMic = useCallback(() => {
    if (listeningRef.current) stopMic()
    else void startMic()
  }, [startMic, stopMic])

  const toggleWake = useCallback(() => {
    const next = !wakeRef.current
    wakeRef.current = next
    setWakeEnabled(next)
    if (next) {
      awakeUntil.current = 0
      if (!listeningRef.current) void startMic()
      void speak('Hello Ruhit.')
    }
  }, [speak, startMic])

  // ---- desktop bridge (Electron) ----------------------------------------
  useEffect(() => {
    const desktop = (window as any).ruhitDesktop
    if (!desktop) return

    desktop.listening?.onCommand?.((value: boolean) => {
      if (value) void startMic()
      else stopMic()
    })

    desktop.whatsapp?.onQr?.((qr: string) => setWhatsappQr(qr))
    desktop.whatsapp?.onStatus?.((status: string) => setWhatsappStatus(status))
    desktop.whatsapp?.status?.().then((s: string) => setWhatsappStatus(s)).catch(() => {})
  }, [startMic, stopMic])

  // Auto-start listening: the whole point of the desktop build.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      wakeRef.current = true
      setWakeEnabled(true)
      void startMic()
    }, 1200)
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return {
    messages, state, level, connected, activeModel, activeTier, notice,
    listening, wakeEnabled, voiceReplies, heard, whatsappStatus, whatsappQr,
    send, speak, toggleMic, toggleWake, setVoiceReplies, setWhatsappQr,
  }
}
