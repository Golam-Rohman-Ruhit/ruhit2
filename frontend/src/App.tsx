import { useEffect, useMemo, useRef, useState } from 'react'
import { Orb, type OrbState } from './components/Orb'
import { useRuhit } from './lib/useRuhit'
import { BengaliKeyboard } from './components/BengaliKeyboard'

function ModelBadge({ model, tier }: { model?: string; tier?: string }) {
  if (!model && !tier) return null
  return (
    <div className="badge">
      {tier && <span className="badge-tier">{tier}</span>}
      {model && <span className="badge-model">{model}</span>}
    </div>
  )
}

/** Vertical telemetry rail — reads like a ship's status board. */
function Rail({ rows }: { rows: Array<[string, string, boolean?]> }) {
  return (
    <div className="rail">
      {rows.map(([label, value, live]) => (
        <div className="rail-row" key={label}>
          <span className={`rail-dot ${live ? 'on' : ''}`} />
          <span className="rail-label">{label}</span>
          <span className="rail-value">{value}</span>
        </div>
      ))}
    </div>
  )
}

function Waveform({ level, active }: { level: number; active: boolean }) {
  const bars = 28
  return (
    <div className={`wave ${active ? 'live' : ''}`} aria-hidden>
      {Array.from({ length: bars }).map((_, i) => {
        const shape = Math.sin((i / bars) * Math.PI)
        const h = 3 + Math.max(0, level) * 34 * shape
        return <span key={i} style={{ height: `${Math.max(3, h)}px` }} />
      })}
    </div>
  )
}

export default function App() {
  const {
    messages, state, level, connected, activeModel, activeTier, notice,
    listening, wakeEnabled, voiceReplies, heard, whatsappStatus, whatsappQr,
    send, toggleMic, toggleWake, setVoiceReplies,
  } = useRuhit()

  const [draft, setDraft] = useState('')
  const [waOpen, setWaOpen] = useState(false)
  const [booting, setBooting] = useState(true)
  const [bnKeys, setBnKeys] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const [clock, setClock] = useState('')
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const t = window.setTimeout(() => setBooting(false), 1600)
    const tick = window.setInterval(
      () => setClock(new Date().toLocaleTimeString('en-GB', { hour12: false })),
      1000,
    )
    setClock(new Date().toLocaleTimeString('en-GB', { hour12: false }))
    return () => {
      window.clearTimeout(t)
      window.clearInterval(tick)
    }
  }, [])

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  useEffect(() => {
    const desktop = (window as any).ruhitDesktop
    desktop?.onShowWhatsApp?.(() => setWaOpen(true))
  }, [])

  const submit = () => {
    if (!draft.trim()) return
    send(draft)
    setDraft('')
  }

  const orbState: OrbState =
    state === 'speaking' ? 'speaking'
    : state === 'thinking' ? 'thinking'
    : state === 'listening' ? 'listening'
    : 'idle'

  const statusLabel =
    state === 'speaking' ? 'TRANSMITTING'
    : state === 'thinking' ? 'PROCESSING'
    : listening ? (wakeEnabled ? 'AWAITING COMMAND' : 'LISTENING')
    : 'STANDBY'

  const transcript = useMemo(() => {
    if (!heard) return '—'
    const short = heard.length > 90 ? `${heard.slice(0, 90)}…` : heard
    return `“${short}”`
  }, [heard])

  return (
    <div className={`app ${booting ? 'booting' : ''}`}>
      {booting && (
        <div className="boot">
          <div className="boot-mark">RUHIT<span>2</span></div>
          <div className="boot-line">INITIALISING NEURAL CORE…</div>
          <div className="boot-bar"><i /></div>
        </div>
      )}

      <section className="stage">
        <div className="hud-corners" aria-hidden>
          <i /><i /><i /><i />
        </div>

        <div className="scan-ring" data-state={orbState} aria-hidden />

        <div
          className="orb-wrap"
          onClick={() => { if (!listening) toggleMic() }}
          title={listening ? 'Listening' : 'Click to talk'}
        >
          <Orb state={orbState} level={level} />
          <div className="orb-halo" data-state={orbState} />
        </div>

        <Waveform level={level} active={state === 'speaking' || listening} />

        <div className="stage-info">
          <h1>RUHIT<span>2</span></h1>
          <p className="sub">{statusLabel}</p>
          <p className="heard">{transcript}</p>
          <ModelBadge model={activeModel} tier={activeTier} />
        </div>

        <Rail
          rows={[
            ['CORE', connected ? 'ONLINE' : 'LINK LOST', connected],
            ['VOICE', listening ? 'ACTIVE' : 'IDLE', listening],
            ['WAKE', wakeEnabled ? 'ARMED' : 'OFF', wakeEnabled],
            ['MODEL', activeTier || '—'],
            ['CLOCK', clock],
          ]}
        />

        <div className="ticker">
          <span className="ticker-tag">SYS</span>
          <span className="ticker-text">
            {notice || (whatsappStatus ? `WHATSAPP ${whatsappStatus.toUpperCase()}` : 'ALL SYSTEMS NOMINAL')}
          </span>
        </div>
      </section>

      <aside className="panel">
        <header className="panel-head">
          <div className="title">RUHIT 2 <span className="alias">· JARVIS</span></div>
          <div className="controls">
            <button className={`chip ${wakeEnabled ? 'on' : ''}`} onClick={toggleWake}>wake</button>
            <button className={`chip ${voiceReplies ? 'on' : ''}`} onClick={() => setVoiceReplies(!voiceReplies)}>voice</button>
            <button className={`chip ${bnKeys ? 'on' : ''}`} onClick={() => setBnKeys(!bnKeys)} title="Bengali keyboard">বাং</button>
            <button className={`chip ${whatsappStatus === 'connected' ? 'on' : ''}`} onClick={() => setWaOpen(true)}>wa</button>
          </div>
        </header>

        <div className="chat" ref={scroller}>
          {messages.length === 0 && (
            <div className="empty">
              <p>Say <strong>“Ruhit”</strong> — or type below.</p>
              <p className="dim">Bengali or English. It answers in the same language.</p>
            </div>
          )}
          {messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              <div className="bubble">
                {m.text || (m.pending ? <span className="dots">▊</span> : '')}
                {m.tools && m.tools.length > 0 && (
                  <div className="tool-tags">
                    {m.tools.map((t, i) => <span key={i} className="tool-tag">⚙ {t}</span>)}
                  </div>
                )}
              </div>
              {m.role === 'assistant' && (m.model || m.tier) && (
                <ModelBadge model={m.model} tier={m.tier} />
              )}
            </div>
          ))}
        </div>

        {notice && <div className="notice">{notice}</div>}

        {bnKeys && (
          <BengaliKeyboard
            onClose={() => setBnKeys(false)}
            onKey={(ch) => {
              if (ch === '') setDraft((d) => d.slice(0, -1))
              else setDraft((d) => d + ch)
              inputRef.current?.focus()
            }}
          />
        )}

        <footer className="composer">
          <button className={`mic ${listening ? 'rec' : ''}`} onClick={toggleMic} title="Microphone">
            {listening ? '■' : '◉'}
          </button>
          <input
            ref={inputRef}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                submit()
              }
            }}
            placeholder="Command Ruhit 2…"
          />
          <button className="send" onClick={submit} disabled={!draft.trim()}>➤</button>
        </footer>
      </aside>

      {waOpen && (
        <div className="modal" onClick={() => setWaOpen(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <h3>WHATSAPP LINK</h3>
            <p className="dim">Status: <b>{whatsappStatus || 'starting'}</b></p>
            {whatsappQr ? (
              <>
                <img src={whatsappQr} alt="WhatsApp pairing QR" className="qr" />
                <p className="dim">Scan once · WhatsApp → Linked devices</p>
              </>
            ) : whatsappStatus === 'connected' ? (
              <p>Linked. Ask: “send a WhatsApp to …”.</p>
            ) : (
              <p className="dim">Waiting for pairing code…</p>
            )}
            <button className="chip" onClick={() => setWaOpen(false)}>close</button>
          </div>
        </div>
      )}
    </div>
  )
}
