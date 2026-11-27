/**
 * WhatsApp bridge for Ruhit 2.
 *
 * Uses Baileys (pure-JS WhatsApp Web protocol — no bundled browser) so the
 * session lives inside the desktop app. Pair once by scanning the QR shown in
 * the Ruhit 2 window; the session is then persisted on disk.
 *
 * Also exposes a tiny loopback HTTP API so the Python backend tool
 * (whatsapp_send / whatsapp_read) can reach it:
 *   GET  /status
 *   GET  /qr
 *   POST /send    {"to": "+8801...", "text": "..."}
 */

const fs = require('fs')
const path = require('path')
const http = require('http')

module.exports = function createWhatsAppBridge({ port, onQr, onStatus, onMessage }) {
  const authDir = path.join(__dirname, '..', 'data', 'whatsapp-auth')
  let sock = null
  let currentStatus = 'starting'
  let qrDataUrl = null
  let messages = []

  const setStatus = (s) => {
    currentStatus = s
    onStatus?.(s)
  }

  async function start() {
    let baileys, qrcode

    // WhatsApp Web is unreachable on this network without the local proxy, and
    // `ws` ignores HTTP_PROXY. Build the agent BEFORE any network call so both
    // the version lookup and the socket itself go through it.
    const proxyUrl =
      process.env.WHATSAPP_PROXY || process.env.HTTPS_PROXY || 'http://127.0.0.1:7897'
    let agent
    try {
      // v7 of https-proxy-agent is ESM-only — import it dynamically.
      const { HttpsProxyAgent } = await import('https-proxy-agent')
      agent = new HttpsProxyAgent(proxyUrl)
      console.log('[whatsapp] proxy agent:', proxyUrl)
    } catch (err) {
      console.warn('[whatsapp] proxy agent unavailable:', err.message)
    }
    try {
      const { setGlobalDispatcher, ProxyAgent } = require('undici')
      setGlobalDispatcher(new ProxyAgent(proxyUrl))
    } catch {
      /* undici optional */
    }

    try {
      // Baileys ships as an ES module — require() cannot load it, so import
      // dynamically (start() is already async).
      const baileysMod = await import('@whiskeysockets/baileys')
      // ESM interop: makeWASocket lives on `.default`, the helpers are named
      // exports. Merge both so `useMultiFileAuthState` is not lost.
      const defaultExport = baileysMod.default || {}
      baileys = Object.assign({}, defaultExport, baileysMod)
      if (!baileys.makeWASocket && defaultExport.default) {
        baileys.makeWASocket = defaultExport.default
      }
      qrcode = require('qrcode')
    } catch (err) {
      setStatus('unavailable')
      console.warn('[whatsapp] missing dependencies:', err.message)
      return
    }

    const makeWASocket = baileys.default || baileys.makeWASocket
    const { useMultiFileAuthState, DisconnectReason, fetchLatestBaileysVersion } = baileys

    fs.mkdirSync(authDir, { recursive: true })
    const { state, saveCreds } = await useMultiFileAuthState(authDir)
    let version
    try {
      ;({ version } = await fetchLatestBaileysVersion())
    } catch {
      version = undefined
    }

    sock = makeWASocket({
      auth: state,
      version,
      printQRInTerminal: false,
      browser: ['Ruhit 2', 'Chrome', '1.0.0'],
      syncFullHistory: false,
      ...(agent ? { agent } : {}),
      fetchAgent: agent,
    })

    sock.ev.on('creds.update', saveCreds)

    sock.ev.on('connection.update', async (update) => {
      const { connection, lastDisconnect, qr } = update
      if (qr) {
        try {
          qrDataUrl = await qrcode.toDataURL(qr, { margin: 1, width: 320 })
          onQr?.(qrDataUrl)
          setStatus('pairing')
        } catch {
          /* ignore render errors */
        }
      }
      if (connection === 'open') {
        qrDataUrl = null
        setStatus('connected')
      }
      if (connection === 'close') {
        const code = lastDisconnect?.error?.output?.statusCode
        if (code === DisconnectReason.loggedOut) {
          setStatus('logged_out')
          try { fs.rmSync(authDir, { recursive: true, force: true }) } catch { /* ignore */ }
        } else {
          setStatus('reconnecting')
          setTimeout(() => start().catch(() => setStatus('error')), 3000)
        }
      }
    })

    sock.ev.on('messages.upsert', (event) => {
      for (const msg of event.messages || []) {
        if (!msg.message || msg.key.fromMe) continue
        const text =
          msg.message.conversation ||
          msg.message.extendedTextMessage?.text ||
          ''
        if (!text) continue
        const item = { from: msg.key.remoteJid, text, ts: Date.now() }
        messages.push(item)
        if (messages.length > 200) messages = messages.slice(-200)
        onMessage?.(item)
      }
    })
  }

  function normaliseJid(to) {
    if (to.includes('@')) return to
    const digits = String(to).replace(/[^\d]/g, '')
    return `${digits}@s.whatsapp.net`
  }

  async function send(to, text) {
    if (!sock) return false
    try {
      await sock.sendMessage(normaliseJid(to), { text })
      return true
    } catch (err) {
      console.warn('[whatsapp] send failed:', err.message)
      return false
    }
  }

  // ---- loopback API for the Python tools --------------------------------
  const server = http.createServer((req, res) => {
    const reply = (code, body) => {
      const payload = JSON.stringify(body)
      res.writeHead(code, { 'Content-Type': 'application/json' })
      res.end(payload)
    }

    if (req.method === 'GET' && req.url.startsWith('/status')) {
      return reply(200, { status: currentStatus, messages: messages.slice(-20) })
    }
    if (req.method === 'GET' && req.url.startsWith('/qr')) {
      return reply(200, { qr: qrDataUrl })
    }
    if (req.method === 'POST' && req.url.startsWith('/send')) {
      let body = ''
      req.on('data', (c) => { body += c })
      req.on('end', async () => {
        try {
          const { to, text } = JSON.parse(body || '{}')
          const ok = await send(to, text)
          reply(ok ? 200 : 502, { ok })
        } catch (err) {
          reply(400, { ok: false, error: err.message })
        }
      })
      return
    }
    reply(404, { error: 'not found' })
  })

  server.on('error', () => { /* port busy — another instance owns the bridge */ })
  server.listen(port, '127.0.0.1')

  return {
    start: () => start().catch((err) => {
      console.warn('[whatsapp] start failed:', err.message)
      setStatus('error')
    }),
    send,
    status: () => currentStatus,
    lastQr: () => qrDataUrl,
    messages: () => messages.slice(-20),
  }
}
