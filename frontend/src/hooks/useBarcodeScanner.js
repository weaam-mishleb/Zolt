import { useCallback, useEffect, useRef, useState } from 'react'

// Camera lifecycle + decode loop for the barcode scanner, kept out of the modal
// so the modal stays presentational and this stays testable on its own.
//
// The engine is zxing-wasm (a WASM build of zxing-cpp). The two libraries that
// usually come up for this — html5-qrcode and react-qr-reader — are both
// effectively abandoned (last publishes 2023-04 and a 2022-02 beta), and both
// are QR-first, while a supermarket aisle is EAN-13/UPC-A: one-dimensional
// retail symbologies that need a very different decoder.

/**
 * Status values the UI renders differently. Everything except `scanning` and
 * `paused` is a dead end that needs its own explanation on screen.
 */
export const ScannerStatus = {
  IDLE: 'idle',
  STARTING: 'starting',
  SCANNING: 'scanning',
  PAUSED: 'paused',
  DENIED: 'denied',
  NO_CAMERA: 'no_camera',
  INSECURE: 'insecure',
  ERROR: 'error',
}

// Retail symbologies only. Restricting the format list is a real speed win —
// the decoder stops hunting for QR/DataMatrix/PDF417 finder patterns on every
// frame — and it stops a QR code on a nearby shelf-talker from being read as a
// product. DataBar covers loose produce, ITF-14 covers outer cartons.
const FORMATS = ['EAN13', 'EAN8', 'UPCA', 'UPCE', 'DataBar', 'ITF14', 'Code128']

// ~12 decode attempts a second. Every frame is wasted work: the WASM decode of
// a 640px frame costs more than the 16ms a rAF loop would give it, so an
// unthrottled loop just queues up behind itself and makes the video stutter.
const DECODE_INTERVAL_MS = 80

// The frame handed to the decoder is downscaled to this width. 640px is enough
// for a 13-digit EAN held at arm's length and roughly quarters the decode cost
// versus a full 1080p frame.
const DECODE_WIDTH = 640

// How long the same barcode is ignored after it has been handled.
//
// Load-bearing for continuous scanning: the session stays open and resumes
// after a hit, and the product the shopper just scanned is still sitting in
// front of the lens. Without this the very next frame reads it again and the
// basket climbs 1 → 2 → 3 while they are still reaching for the next item.
// 2.5s is long enough to move a hand between products and short enough that
// deliberately rescanning the same item to add a second one still works.
const SAME_CODE_COOLDOWN_MS = 2500

// Resolved once per page load and reused. `readBarcodes` is ~1MB of WASM behind
// a dynamic import, so it must not be pulled into the main bundle — it loads
// the first time someone actually opens the scanner.
let enginePromise = null

/**
 * Load the decoder, pointing zxing-wasm at the .wasm we ship rather than the
 * jsDelivr CDN it defaults to. Serving it ourselves keeps the scanner working
 * behind a strict CSP and on a flaky in-store connection, and stops a third
 * party observing that our users are scanning. Vite fingerprints the asset and
 * serves it from our own origin.
 */
function prepareEngine() {
  enginePromise ??= (async () => {
    const [reader, { default: wasmUrl }] = await Promise.all([
      import('zxing-wasm/reader'),
      import('zxing-wasm/reader/zxing_reader.wasm?url'),
    ])
    reader.prepareZXingModule({ overrides: { locateFile: () => wasmUrl } })
    return reader.readBarcodes
  })()
  return enginePromise
}

/**
 * Drives the camera and reports decoded barcodes.
 *
 * @param {object}   opts
 * @param {boolean}  opts.active  Mount the camera. Flipping this false releases it.
 * @param {Function} opts.onDetect Called with the decoded string. The loop is
 *   already paused by the time it runs, so the caller can await a lookup
 *   without racing a second detection of the same barcode.
 */
export function useBarcodeScanner({ active, onDetect }) {
  const [status, setStatus] = useState(ScannerStatus.IDLE)
  const [torchOn, setTorchOn] = useState(false)
  const [torchAvailable, setTorchAvailable] = useState(false)

  const videoRef = useRef(null)
  const streamRef = useRef(null)
  const canvasRef = useRef(null)
  const timerRef = useRef(null)
  const pausedRef = useRef(false)
  // The last barcode handed up, and when. See SAME_CODE_COOLDOWN_MS.
  const lastHitRef = useRef({ code: null, at: 0 })
  // onDetect is usually an inline arrow, so a new identity every render. Held
  // in a ref, the decode loop can call the latest one without being torn down
  // and rebuilt — which would restart the camera on every parent render.
  const onDetectRef = useRef(onDetect)
  useEffect(() => {
    onDetectRef.current = onDetect
  }, [onDetect])

  const stopLoop = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current)
      timerRef.current = null
    }
  }, [])

  const releaseCamera = useCallback(() => {
    stopLoop()
    streamRef.current?.getTracks().forEach((t) => t.stop())
    streamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
    setTorchOn(false)
    setTorchAvailable(false)
  }, [stopLoop])

  /** Stop decoding but keep the stream warm, so resuming has no camera re-init flash. */
  const pause = useCallback(() => {
    pausedRef.current = true
    setStatus((s) => (s === ScannerStatus.SCANNING ? ScannerStatus.PAUSED : s))
  }, [])

  const resume = useCallback(() => {
    pausedRef.current = false
    setStatus((s) => (s === ScannerStatus.PAUSED ? ScannerStatus.SCANNING : s))
  }, [])

  const toggleTorch = useCallback(async () => {
    const track = streamRef.current?.getVideoTracks?.()[0]
    if (!track) return
    const next = !torchOn
    try {
      await track.applyConstraints({ advanced: [{ torch: next }] })
      setTorchOn(next)
    } catch {
      // Some Android devices advertise torch and then refuse it. Losing the
      // toggle is not worth surfacing an error over.
      setTorchAvailable(false)
    }
  }, [torchOn])

  useEffect(() => {
    if (!active) {
      releaseCamera()
      setStatus(ScannerStatus.IDLE)
      return
    }

    let cancelled = false
    pausedRef.current = false
    setStatus(ScannerStatus.STARTING)

    async function start() {
      // getUserMedia is gated on a secure context. localhost counts, a bare LAN
      // IP does not — which is exactly how you end up testing this on a phone
      // over http://10.0.0.x and seeing "no camera" with nothing in the console.
      if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
        setStatus(ScannerStatus.INSECURE)
        return
      }

      try {
        // Warm the decoder while the permission prompt is on screen, so the
        // first frame after "Allow" is already decodable.
        const decode = await prepareEngine()
        if (cancelled) return

        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            // The rear camera, and a resolution high enough that the thin bars
            // of an EAN-13 survive. `ideal`, never `exact`: an unsatisfiable
            // exact constraint throws OverconstrainedError instead of degrading.
            facingMode: { ideal: 'environment' },
            width: { ideal: 1280 },
            height: { ideal: 720 },
          },
          audio: false,
        })
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop())
          return
        }

        streamRef.current = stream
        const video = videoRef.current
        if (!video) return
        video.srcObject = stream
        // iOS Safari refuses to play an inline video without both of these and
        // will otherwise take the whole page fullscreen mid-scan.
        video.playsInline = true
        video.muted = true
        await video.play().catch(() => {})

        const track = stream.getVideoTracks()[0]
        setTorchAvailable(Boolean(track?.getCapabilities?.().torch))

        if (cancelled) return
        setStatus(ScannerStatus.SCANNING)
        startLoop(decode)
      } catch (err) {
        if (cancelled) return
        const name = err?.name
        if (name === 'NotAllowedError' || name === 'SecurityError') {
          setStatus(ScannerStatus.DENIED)
        } else if (name === 'NotFoundError' || name === 'OverconstrainedError') {
          setStatus(ScannerStatus.NO_CAMERA)
        } else {
          setStatus(ScannerStatus.ERROR)
        }
      }
    }

    function startLoop(decode) {
      let decoding = false

      timerRef.current = setInterval(async () => {
        // `decoding` is the backpressure guard: setInterval keeps firing while
        // an await is outstanding, and without this the queue grows unbounded.
        if (decoding || pausedRef.current) return
        const video = videoRef.current
        if (!video || video.readyState < 2 /* HAVE_CURRENT_DATA */) return

        decoding = true
        try {
          const imageData = grabFrame(video)
          if (!imageData) return

          const results = await decode(imageData, {
            formats: FORMATS,
            // tryHarder trades latency for reads on blurry / angled frames. At
            // 12fps we can afford it, and a shopper holding a phone one-handed
            // over a shelf is exactly the blurry-and-angled case.
            tryHarder: true,
            tryRotate: true,
            tryInvert: false, // retail barcodes are never inverted; skip the pass
            maxNumberOfSymbols: 1,
          })

          const hit = results?.find((r) => r.isValid && r.text)
          if (hit && !pausedRef.current) {
            // The barcode just handled is still in front of the lens. Skip it
            // silently — not even a pause, or the viewfinder would freeze on
            // every frame of an item the shopper has already added.
            const { code, at } = lastHitRef.current
            if (hit.text === code && Date.now() - at < SAME_CODE_COOLDOWN_MS) return

            lastHitRef.current = { code: hit.text, at: Date.now() }
            // Pause BEFORE handing the value up, so a caller that awaits a
            // network lookup cannot be re-entered by the next frame.
            pausedRef.current = true
            setStatus(ScannerStatus.PAUSED)
            onDetectRef.current?.(hit.text, hit.format)
          }
        } catch {
          // A single bad frame is not worth tearing the session down for.
        } finally {
          decoding = false
        }
      }, DECODE_INTERVAL_MS)
    }

    start()
    return () => {
      cancelled = true
      releaseCamera()
    }
  }, [active, releaseCamera])

  /** Draw the current video frame into a reused canvas, downscaled, as ImageData. */
  function grabFrame(video) {
    const vw = video.videoWidth
    const vh = video.videoHeight
    if (!vw || !vh) return null

    const scale = Math.min(1, DECODE_WIDTH / vw)
    const w = Math.round(vw * scale)
    const h = Math.round(vh * scale)

    let canvas = canvasRef.current
    if (!canvas) {
      canvas = document.createElement('canvas')
      canvasRef.current = canvas
    }
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w
      canvas.height = h
    }
    // willReadFrequently: without it Chrome keeps the canvas GPU-backed and
    // every getImageData stalls on a readback.
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, 0, 0, w, h)
    return ctx.getImageData(0, 0, w, h)
  }

  return { videoRef, status, pause, resume, torchOn, torchAvailable, toggleTorch }
}
