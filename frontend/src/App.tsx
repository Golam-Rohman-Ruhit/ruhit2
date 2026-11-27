import { useEffect, useRef, useState } from 'react'
import { Orb, type OrbState } from './components/Orb'
import { useRuhit } from './lib/useRuhit'

function ModelBadge({ model, tier }: { model?: string; tier?: string }) {
  if (!model && !tier) return null
  return (
    <div className="badge">
      {tier && <span className="badge-tier">{tier}</span>}
      {model && <span className="badge-model">{model}</span>}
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
  const scroller = useRef<HTMLDivElement>(null)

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
    state === 'speaking' ? 'speaking' : state === 'thinking' ? 'thinking' : state === 'listening' ? 'listening' : 'idle'

  const statusLabel =
    state === 'speaking' ? 'speaking…'
    : state === 'thinking' ? 'thinking…'
    : listening ? (wakeEnabled ? 'listening for “Ruhit 2”…' : 'listening…')
    : 'ready'

  return (
    <div className="app">
      <section className="stage">
        <div
          className="orb-wrap"
          onClick={() => { if (!listening) toggleMic() }}
          title={listening ? 'Listening' : 'Click to talk'}
        >
          <Orb state={orbState} level={level} />
          <div className="orb-halo" data-state={orbState} />
        </div>

        <div className="stage-info">
          <h1>RUHIT<span>2</span></h1>
          <p className="sub">{statusLabel}</p>
          {heard && listening && <p className="heard">“{heard}”</p>}
          <ModelBadge model={activeModel} tier={activeTier} />
          <div className="conn" data-on={connected}>
            {connected ? '● core online' : '○ reconnecting'}
          </div>
        </div>
      </section>

      <aside className="panel">
        <header className="panel-head">
          <div className="title">Ruhit 2 <span className="alias">· Jarvis</span></div>
          <div className="controls">
            <button
              className={`chip ${wakeEnabled ? 'on' : ''}`}
              onClick={toggleWake}
              title='Listen for "Ruhit 2"'
            >
              wake
            </button>
            <button
              className={`chip ${voiceReplies ? 'on' : ''}`}
              onClick={() => setVoiceReplies(!voiceReplies)}
              title="Speak replies aloud"
            >
              voice
            </button>
            <button
              className={`chip ${whatsappStatus === 'connected' ? 'on' : ''}`}
              onClick={() => setWaOpen(true)}
              title="WhatsApp pairing"
            >
              wa
            </button>
          </div>
        </header>

        <div className="chat" ref={scroller}>
          {messages.length === 0 && (
            <div className="empty">
              <p>Say <strong>“Ruhit 2”</strong> or type below.</p>
              <p className="dim">Bengali or English — it answers in the same language.</p>
            </div>
          )}
          {messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              <div className="bubble">
                {m.text || (m.pending ? <span className="dots">…</span> : '')}
                {m.tools && m.tools.length > 0 && (
                  <div className="tool-tags">
                    {m.tools.map((t, i) => (
                      <span key={i} className="tool-tag">⚙ {t}</span>
                    ))}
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

        <footer className="composer">
          <button
            className={`mic ${listening ? 'rec' : ''}`}
            onClick={toggleMic}
            title="Microphone"
          >
            {listening ? '■' : '🎙'}
          </button>
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                submit()
              }
            }}
            placeholder="Ask Ruhit 2…"
          />
          <button className="send" onClick={submit} disabled={!draft.trim()}>
            ↑
          </button>
        </footer>
      </aside>

      {waOpen && (
        <div className="modal" onClick={() => setWaOpen(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <h3>WhatsApp</h3>
            <p className="dim">
              Status: <b>{whatsappStatus || 'starting'}</b>
            </p>
            {whatsappQr ? (
              <>
                <img src={whatsappQr} alt="WhatsApp pairing QR" className="qr" />
                <p className="dim">Scan once with WhatsApp → Linked devices.</p>
              </>
            ) : whatsappStatus === 'connected' ? (
              <p>Paired. Ask Ruhit 2 to “send a WhatsApp to …”.</p>
            ) : (
              <p className="dim">Waiting for the pairing code…</p>
            )}
            <button className="chip" onClick={() => setWaOpen(false)}>close</button>
          </div>
        </div>
      )}
    </div>
  )
}
