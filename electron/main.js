/**
 * Ruhit 2 — Electron desktop shell.
 *
 * Owns the lifecycle of the Python backend, runs in the system tray, keeps
 * listening in the background after the window is hidden, and bridges
 * WhatsApp through the local Baileys session.
 */

const {
  app, BrowserWindow, Tray, Menu, ipcMain, session, shell, dialog, nativeImage,
  globalShortcut,
} = require('electron')
const { spawn } = require('child_process')
const path = require('path')
const fs = require('fs')
const http = require('http')
const os = require('os')

// In a packaged build __dirname lives inside app.asar, so the project (the
// Python backend + .venv + data) is resolved from a real folder instead:
// RUHIT2_ROOT if set, else the source checkout location.
const LOG_FILE = path.join(os.tmpdir(), 'ruhit2-main.log')
const dlog = (msg) => {
  try {
    fs.appendFileSync(LOG_FILE, `${new Date().toISOString()} ${msg}
`)
  } catch {
    /* ignore */
  }
}

const ROOT = app.isPackaged
  ? (process.env.RUHIT2_ROOT || 'C:/Users/Asus/Desktop/deepseek/ruhit2')
  : path.resolve(__dirname, '..')
const isDev = process.argv.includes('--dev')
const BACKEND_URL = 'http://127.0.0.1:8000'
const WHATSAPP_PORT = 8010

let mainWindow = null
let tray = null
let backend = null
let quitting = false
let backendRestarts = 0
let listening = true

// ---------------------------------------------------------------------------
// Python backend lifecycle
// ---------------------------------------------------------------------------

function pythonExe() {
  const venv = path.join(ROOT, '.venv', 'Scripts', 'python.exe')
  return fs.existsSync(venv) ? venv : 'python'
}

function startBackend() {
  if (backend) return
  dlog(`startBackend root=${ROOT} packaged=${app.isPackaged} python=${pythonExe()}`)
  const env = {
    ...process.env,
    HTTP_PROXY: process.env.HTTP_PROXY || 'http://127.0.0.1:7897',
    HTTPS_PROXY: process.env.HTTPS_PROXY || 'http://127.0.0.1:7897',
    NO_PROXY: 'localhost,127.0.0.1,::1',
    RUHIT2_ELECTRON: '1',
    WHATSAPP_BRIDGE: `http://127.0.0.1:${WHATSAPP_PORT}`,
    PYTHONUNBUFFERED: '1',
  }
  const backendDir = path.join(ROOT, 'backend')
  if (!fs.existsSync(path.join(backendDir, 'app.py'))) {
    dialog.showErrorBox(
      'Ruhit 2',
      `Backend not found at:
${backendDir}

Set RUHIT2_ROOT or run install.bat.`,
    )
    return
  }
  backend = spawn(
    pythonExe(),
    [
      '-m', 'uvicorn', 'app:app',
      '--app-dir', backendDir,
      '--host', '127.0.0.1', '--port', '8000',
    ],
    { cwd: ROOT, env, windowsHide: true },
  )

  backend.stdout?.on('data', (d) => process.stdout.write(`[backend] ${d}`))
  backend.stderr?.on('data', (d) => {
    process.stderr.write(`[backend] ${d}`)
    dlog(`[backend:err] ${String(d).slice(0, 500)}`)
  })
  backend.on('error', (err) => dlog(`[backend] spawn error: ${err.message}`))
  backend.on('exit', (code) => {
    backend = null
    if (quitting) return
    // An always-on assistant must recover by itself. Restart with backoff and
    // cap the attempts so a genuinely broken install does not spin forever.
    backendRestarts += 1
    mainWindow?.webContents.send('backend-down', { code, attempt: backendRestarts })
    if (backendRestarts <= 5) {
      const delay = Math.min(30000, 1500 * backendRestarts)
      console.warn(`[backend] exited (${code}); restarting in ${delay}ms`)
      setTimeout(() => {
        if (!quitting && !backend) {
          startBackend()
          waitForBackend().then(() => mainWindow?.reload()).catch(() => {})
        }
      }, delay)
    }
  })
}

function markHealthy() {
  backendRestarts = 0
}

function stopBackend() {
  if (!backend) return
  try {
    if (process.platform === 'win32') {
      spawn('taskkill', ['/pid', String(backend.pid), '/f', '/t'], { windowsHide: true })
    } else {
      backend.kill('SIGTERM')
    }
  } catch {
    /* ignore */
  }
  backend = null
}

function waitForBackend(timeoutMs = 60000) {
  const started = Date.now()
  return new Promise((resolve, reject) => {
    const probe = () => {
      http
        .get(`${BACKEND_URL}/api/health`, (res) => {
          res.resume()
          if (res.statusCode === 200) resolve(true)
          else retry()
        })
        .on('error', retry)
    }
    const retry = () => {
      if (Date.now() - started > timeoutMs) return reject(new Error('backend timeout'))
      setTimeout(probe, 700)
    }
    probe()
  })
}

// ---------------------------------------------------------------------------
// Window + tray
// ---------------------------------------------------------------------------

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 880,
    minWidth: 980,
    minHeight: 620,
    backgroundColor: '#070605',
    title: 'Ruhit 2 — Jarvis',
    icon: path.join(__dirname, 'assets', 'icon.png'),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      // Critical for an always-awake assistant: Chromium throttles timers in
      // hidden windows, which stalls the mic VAD loop and the wake word.
      backgroundThrottling: false,
    },
  })

  mainWindow.loadURL(BACKEND_URL)

  // Closing the window keeps Ruhit 2 alive in the tray (still listening).
  mainWindow.on('close', (event) => {
    if (!quitting) {
      event.preventDefault()
      mainWindow.hide()
    }
  })

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url)
    return { action: 'deny' }
  })
}

function trayIcon() {
  const png = path.join(__dirname, 'assets', 'icon.png')
  let image = nativeImage.createFromPath(png)
  if (image.isEmpty()) {
    // 1x1 fallback so the tray entry always exists.
    image = nativeImage.createFromDataURL(
      'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
    )
  }
  return image.resize({ width: 20, height: 20 })
}

function buildTray() {
  tray = new Tray(trayIcon())
  tray.setToolTip('Ruhit 2 — listening')

  const refresh = () => {
    const menu = Menu.buildFromTemplate([
      { label: 'Open Ruhit 2', click: () => showWindow() },
      { type: 'separator' },
      {
        label: listening ? 'Stop listening' : 'Start listening',
        click: () => {
          listening = !listening
          mainWindow?.webContents.send('set-listening', listening)
          tray.setToolTip(listening ? 'Ruhit 2 — listening' : 'Ruhit 2 — paused')
          refresh()
        },
      },
      {
        label: 'WhatsApp',
        submenu: [
          { label: 'Show pairing QR', click: () => mainWindow?.webContents.send('show-whatsapp') },
        ],
      },
      { type: 'separator' },
      { label: 'Restart backend', click: restartBackend },
      { label: 'Open logs folder', click: () => shell.openPath(ROOT) },
      { type: 'separator' },
      {
        label: 'Quit Ruhit 2',
        click: () => {
          quitting = true
          app.quit()
        },
      },
    ])
    tray.setContextMenu(menu)
  }
  refresh()
  tray.on('double-click', () => showWindow())
}

function showWindow() {
  if (!mainWindow) createWindow()
  mainWindow.show()
  mainWindow.focus()
}

async function restartBackend() {
  stopBackend()
  await new Promise((r) => setTimeout(r, 800))
  startBackend()
  try {
    await waitForBackend()
    mainWindow?.reload()
  } catch {
    dialog.showErrorBox('Ruhit 2', 'The Python backend did not start. Check that .venv exists (run install.bat).')
  }
}

// ---------------------------------------------------------------------------
// App lifecycle
// ---------------------------------------------------------------------------

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
} else {
  app.on('second-instance', () => showWindow())

  app.whenReady().then(async () => {
    // Persistently allow the microphone — this is what removes the browser
    // limitation: the grant survives restarts and needs no tab in focus.
    session.defaultSession.setPermissionRequestHandler((_wc, permission, callback) => {
      callback(permission === 'media' || permission === 'audioCapture' || permission === 'notifications')
    })
    session.defaultSession.setPermissionCheckHandler((_wc, permission) => permission === 'media')

    app.commandLine.appendSwitch('enable-features', 'WebRTCPipeWireCapturer')

    startBackend()
    try {
      await waitForBackend()
      markHealthy()
    } catch {
      dialog.showErrorBox('Ruhit 2', 'Backend failed to start. Run install.bat, then try again.')
    }

    createWindow()
    buildTray()
    startWhatsApp()

    // Reliable wake when the mic misses the name: Ctrl+Alt+R brings the window
    // up and starts listening; Ctrl+Alt+Space just shows it.
    globalShortcut.register('Control+Alt+R', () => {
      showWindow()
      mainWindow?.webContents.send('set-listening', true)
    })
    globalShortcut.register('Control+Alt+Space', () => showWindow())

    app.setLoginItemSettings({ openAtLogin: true, name: 'Ruhit 2' })
  })

  // Keep running in the tray when every window is closed.
  app.on('window-all-closed', () => {})
  app.on('before-quit', () => {
    quitting = true
    globalShortcut.unregisterAll()
    stopBackend()
  })
}

// ---------------------------------------------------------------------------
// WhatsApp bridge (Baileys) — started lazily, QR shown in the app window
// ---------------------------------------------------------------------------

let whatsapp = null

function startWhatsApp() {
  try {
    whatsapp = require('./whatsapp')({
      port: WHATSAPP_PORT,
      onQr: (dataUrl) => mainWindow?.webContents.send('whatsapp-qr', dataUrl),
      onStatus: (status) => mainWindow?.webContents.send('whatsapp-status', status),
      onMessage: (msg) => mainWindow?.webContents.send('whatsapp-message', msg),
    })
    whatsapp.start()
  } catch (err) {
    console.warn('[whatsapp] bridge unavailable:', err.message)
  }
}

ipcMain.handle('whatsapp-status', () => whatsapp?.status() || 'unavailable')
ipcMain.handle('whatsapp-qr', () => whatsapp?.lastQr() || null)
ipcMain.handle('whatsapp-send', (_e, to, text) => whatsapp?.send(to, text) || false)
ipcMain.handle('set-listening', (_e, value) => {
  listening = Boolean(value)
  tray?.setToolTip(listening ? 'Ruhit 2 — listening' : 'Ruhit 2 — paused')
  return listening
})
ipcMain.handle('show-window', () => {
  // "Ruhit" was spoken — bring the interface up.
  showWindow()
  return true
})
ipcMain.handle('app-info', () => ({
  version: app.getVersion(),
  platform: process.platform,
  listening,
  backend: Boolean(backend),
}))

if (isDev) {
  // Dev helper: expose the electron log to the terminal.
  app.on('ready', () => console.log('[ruhit2] dev mode'))
}

module.exports = { ROOT, BACKEND_URL, os }
