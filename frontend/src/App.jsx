import { useEffect, useMemo, useRef, useState } from 'react'
import { Circle, MapContainer, TileLayer, useMap } from 'react-leaflet'

const GIR_CENTER = { lat: 21.124, lng: 70.824 }
const ALLOWED_EXTENSIONS = ['jpg', 'jpeg', 'tif', 'tiff', 'webp']

function MapController({ center }) {
  const map = useMap()

  useEffect(() => {
    if (!center) {
      return
    }
    map.setView([center.lat, center.lng], 10)
  }, [center, map])

  return null
}

function buildAlertLines(stakeholders) {
  return stakeholders.map(
    (stakeholder) =>
      `DISPATCHING EMERGENCY ALERT TO ${stakeholder.toUpperCase()}... SUCCESS.`
  )
}

function hasAllowedExtension(fileName) {
  if (!fileName || !fileName.includes('.')) {
    return false
  }
  const extension = fileName.split('.').pop()?.toLowerCase()
  return ALLOWED_EXTENSIONS.includes(extension)
}

function App() {
  const [selectedFile, setSelectedFile] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [isDragging, setIsDragging] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [hasAnalyzed, setHasAnalyzed] = useState(false)
  const [logLines, setLogLines] = useState([])
  const [analysisProfile, setAnalysisProfile] = useState('balanced')
  const [toast, setToast] = useState({ visible: false, tone: 'info', message: '' })
  const [statusFlash, setStatusFlash] = useState(false)
  const statusCardRef = useRef(null)
  const resultsPanelRef = useRef(null)
  const fireDashboardRef = useRef(null)

  useEffect(() => {
    if (!selectedFile) {
      setPreviewUrl('')
      return
    }

    const objectUrl = URL.createObjectURL(selectedFile)
    setPreviewUrl(objectUrl)
    return () => URL.revokeObjectURL(objectUrl)
  }, [selectedFile])

  useEffect(() => {
    if (!result?.fire_detected) {
      setLogLines([])
      return
    }

    const lines = buildAlertLines(result.alerts_sent_to || [])
    setLogLines([])
    lines.forEach((line, index) => {
      setTimeout(() => {
        setLogLines((prev) => [...prev, line])
      }, 450 * (index + 1))
    })
  }, [result])

  useEffect(() => {
    if (!result) {
      return
    }

    const tone = result.fire_detected ? 'danger' : 'secure'
    const message = result.fire_detected
      ? `Fire detected in ${result.location_name}. Confidence: ${result.confidence}.`
      : 'Analysis complete: no active fire incident detected.'

    setToast({ visible: true, tone, message })
    setStatusFlash(true)
    statusCardRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })

    const hideToastTimer = setTimeout(() => {
      setToast((prev) => ({ ...prev, visible: false }))
    }, 3800)
    const flashTimer = setTimeout(() => {
      setStatusFlash(false)
    }, 1700)

    return () => {
      clearTimeout(hideToastTimer)
      clearTimeout(flashTimer)
    }
  }, [result])

  const mapCenter = hasAnalyzed ? result?.gps || GIR_CENTER : GIR_CENTER
  const ngoContacts = hasAnalyzed ? result?.ngo_contacts || [] : []
  const gpsLat = hasAnalyzed ? result?.gps?.lat : null
  const gpsLng = hasAnalyzed ? result?.gps?.lng : null
  const mapLink = result?.map_link || ''
  const emailStatus = result?.email_status || null
  const gpsSource = result?.gps_source || 'not_available'
  const gpsSourceLabel =
    gpsSource === 'drone_metadata'
      ? 'Drone Image Metadata (EXIF)'
      : gpsSource === 'logistics_region_mapping'
        ? 'Region Logistics Mapping'
        : hasAnalyzed
          ? 'N/A'
          : 'Awaiting analysis'
  const overlayStyle = useMemo(() => {
    if (!result?.fire_detected || !Array.isArray(result.coordinates)) {
      return null
    }

    const [ymin, xmin, ymax, xmax] = result.coordinates
    const top = Math.max(0, Math.min(100, ymin * 100))
    const left = Math.max(0, Math.min(100, xmin * 100))
    const width = Math.max(0, Math.min(100, (xmax - xmin) * 100))
    const height = Math.max(0, Math.min(100, (ymax - ymin) * 100))

    return {
      top: `${top}%`,
      left: `${left}%`,
      width: `${width}%`,
      height: `${height}%`,
    }
  }, [result])

  const onDrop = (event) => {
    event.preventDefault()
    setIsDragging(false)

    const file = event.dataTransfer.files?.[0]
    if (file && file.type.startsWith('image/') && hasAllowedExtension(file.name)) {
      setSelectedFile(file)
      setResult(null)
      setHasAnalyzed(false)
      setError('')
    } else {
      setError('Use a valid image: .jpg, .jpeg, .tif, .tiff, or .webp.')
    }
  }

  const onFileInputChange = (event) => {
    const file = event.target.files?.[0]
    if (file && file.type.startsWith('image/') && hasAllowedExtension(file.name)) {
      setSelectedFile(file)
      setResult(null)
      setHasAnalyzed(false)
      setError('')
    } else {
      setError('Use a valid image: .jpg, .jpeg, .tif, .tiff, or .webp.')
    }
  }

  const analyzeImage = async () => {
    if (!selectedFile) {
      setError('Upload an image first.')
      return
    }

    setIsLoading(true)
    setError('')
    setResult(null)
    setHasAnalyzed(false)
    setToast({ visible: true, tone: 'info', message: 'Analyzing image. Please wait...' })
    try {
      const formData = new FormData()
      formData.append('image', selectedFile)
      formData.append('analysis_profile', analysisProfile)

      const response = await fetch('/api/analyze/', {
        method: 'POST',
        body: formData,
      })

      const data = await response.json()
      if (!response.ok) {
        throw new Error(data.error || 'Analysis failed.')
      }
      setResult(data)
      setHasAnalyzed(true)
    } catch (analysisError) {
      setResult(null)
      setHasAnalyzed(false)
      setError(analysisError.message)
      setToast({ visible: true, tone: 'danger', message: analysisError.message })
    } finally {
      setIsLoading(false)
    }
  }

  const scrollToResults = () => {
    const target = fireDashboardRef.current || statusCardRef.current || resultsPanelRef.current
    if (!target) {
      return
    }
    requestAnimationFrame(() => {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  }

  return (
    <main className="min-h-screen overflow-x-hidden bg-gradient-to-br from-stone-900 via-emerald-950 to-zinc-900 text-stone-100">
      {isLoading ? (
        <div className="fixed inset-0 z-[2500] flex items-center justify-center bg-black/65 backdrop-blur-sm">
          <div className="rounded-2xl border border-emerald-400/40 bg-stone-900/90 px-6 py-5 text-center shadow-2xl">
            <div className="mx-auto h-10 w-10 animate-spin rounded-full border-4 border-emerald-400 border-t-transparent" />
            <p className="mt-3 text-sm font-semibold uppercase tracking-wider text-emerald-300">Running Incident Analysis</p>
            <p className="mt-1 text-xs text-stone-300">Processing image, model inference, and logistics mapping...</p>
          </div>
        </div>
      ) : null}

      {toast.visible ? (
        <div className="fixed right-4 top-4 z-[2600] max-w-sm animate-pulse">
          <div
            className={`rounded-xl border px-4 py-3 text-sm shadow-xl ${
              toast.tone === 'danger'
                ? 'border-red-300/50 bg-red-500/90 text-red-50'
                : toast.tone === 'secure'
                  ? 'border-emerald-300/50 bg-emerald-500/90 text-emerald-50'
                  : 'border-cyan-300/50 bg-cyan-500/90 text-cyan-50'
            }`}
          >
            {toast.message}
          </div>
        </div>
      ) : null}

      <div className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
        <header className="mb-6 rounded-2xl border border-emerald-500/30 bg-stone-900/70 p-5 backdrop-blur">
          <p className="text-xs font-semibold uppercase tracking-[0.24em] text-emerald-300">Wildfire Early Alert System</p>
          <h1 className="mt-2 text-2xl font-bold text-emerald-100 sm:text-3xl">Integrated Command Center</h1>
          <p className="mt-2 text-sm text-emerald-200/80">Flow: Input image - AI analysis - logistics alert output.</p>
          <div className="mt-4 grid gap-2 sm:grid-cols-3">
            <div className="rounded-lg border border-stone-700 bg-stone-950/70 px-3 py-2 text-xs text-stone-200">
              <p className="font-semibold text-emerald-300">Step 1</p>
              <p>Upload wildfire image</p>
            </div>
            <div className="rounded-lg border border-stone-700 bg-stone-950/70 px-3 py-2 text-xs text-stone-200">
              <p className="font-semibold text-emerald-300">Step 2</p>
              <p>Run AI incident analysis</p>
            </div>
            <div className="rounded-lg border border-stone-700 bg-stone-950/70 px-3 py-2 text-xs text-stone-200">
              <p className="font-semibold text-emerald-300">Step 3</p>
              <p>Review results below image and map</p>
            </div>
          </div>
        </header>

        <section className="space-y-5">
          <article className="min-w-0 rounded-2xl border border-stone-700 bg-stone-900/70 p-4">
            <div
              onDragOver={(event) => {
                event.preventDefault()
                setIsDragging(true)
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={onDrop}
              className={`rounded-xl border-2 border-dashed p-5 text-center transition ${
                isDragging ? 'border-emerald-300 bg-emerald-400/10' : 'border-stone-600 bg-stone-950/70'
              }`}
            >
              <p className="text-sm text-stone-200">Drag and drop a wildfire image here</p>
              <p className="mt-1 text-xs text-stone-400">or</p>
              <p className="mt-1 text-xs text-amber-300">
                Supported: .jpg, .jpeg, .tif, .tiff, .webp
              </p>
              <label className="mt-3 inline-block cursor-pointer rounded bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500">
                Select Image
                <input type="file" accept=".jpg,.jpeg,.tif,.tiff,.webp,image/jpeg,image/tiff,image/webp" className="hidden" onChange={onFileInputChange} />
              </label>
            </div>

            <div className="mt-4">
              <div className="mb-3 grid gap-3 sm:grid-cols-1">
                <label className="text-left text-xs uppercase tracking-wider text-stone-400">
                  Model Profile
                  <select
                    value={analysisProfile}
                    onChange={(event) => setAnalysisProfile(event.target.value)}
                    className="mt-1 w-full rounded border border-stone-700 bg-stone-950 px-3 py-2 text-sm text-stone-100"
                  >
                    <option value="fast">Fast</option>
                    <option value="balanced">Balanced</option>
                    <option value="deep">Deep</option>
                  </select>
                </label>
              </div>
              <button
                type="button"
                onClick={analyzeImage}
                disabled={isLoading || !selectedFile}
                className="rounded bg-rose-600 px-4 py-2 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:bg-rose-900"
              >
                {isLoading ? 'Analyzing Incident...' : 'Run AI Incident Analysis'}
              </button>
              <button
                type="button"
                onClick={scrollToResults}
                className="ml-3 rounded border border-cyan-400/50 px-4 py-2 text-sm font-semibold text-cyan-200 hover:bg-cyan-500/10"
              >
                Jump To Results
              </button>
              {error ? <p className="mt-2 text-sm text-rose-300">{error}</p> : null}
              <p className="mt-2 text-xs text-stone-400">Tip: use "Jump To Results" to move directly to the incident dashboard section.</p>
            </div>
          </article>

          <article className="grid gap-5 lg:grid-cols-2">
            <div className="min-w-0 rounded-2xl border border-stone-700 bg-stone-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-stone-300">Image Intel Feed</h2>
              {previewUrl ? (
                <div className="relative overflow-hidden rounded-lg border border-stone-700 bg-black/30">
                  <img src={previewUrl} alt="Incident preview" className="h-[28rem] w-full object-contain" />
                  {isLoading ? (
                    <div className="absolute inset-0 flex items-center justify-center bg-black/45">
                      <div className="rounded bg-stone-900/90 px-3 py-2 text-xs uppercase tracking-wider text-emerald-300">
                        Analyzing...
                      </div>
                    </div>
                  ) : null}
                  {overlayStyle ? (
                    <div
                      className="absolute border-2 border-red-500 bg-red-500/25 shadow-[0_0_0_200vmax_rgba(0,0,0,0.08)] animate-pulse"
                      style={overlayStyle}
                    />
                  ) : null}
                </div>
              ) : (
                <div className="flex h-[28rem] items-center justify-center rounded-lg border border-stone-800 bg-stone-950 text-stone-500">
                  No image loaded
                </div>
              )}
            </div>

            <div className="min-w-0 rounded-2xl border border-stone-700 bg-stone-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-stone-300">Geo Situation Map</h2>
              <div className="h-[28rem] overflow-hidden rounded-lg border border-stone-700">
                <MapContainer center={[mapCenter.lat, mapCenter.lng]} zoom={8} className="h-full w-full">
                  <TileLayer
                    attribution='&copy; OpenStreetMap contributors'
                    url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                  />
                  <MapController center={mapCenter} />
                  {result?.fire_detected ? (
                    <Circle
                      center={[mapCenter.lat, mapCenter.lng]}
                      radius={12000}
                      pathOptions={{ color: '#ef4444', fillColor: '#ef4444', fillOpacity: 0.2 }}
                    />
                  ) : null}
                </MapContainer>
              </div>
            </div>
          </article>

          <article ref={resultsPanelRef} className="min-w-0 space-y-5">
            <div className="rounded-2xl border border-cyan-500/40 bg-cyan-500/10 p-3">
              <p className="text-xs font-semibold uppercase tracking-[0.22em] text-cyan-200">Results Panel</p>
              <p className="mt-1 text-sm text-cyan-100">All detection status, dispatch details, and PDFs appear below.</p>
            </div>
            <div
              ref={statusCardRef}
              className={`rounded-2xl border bg-stone-900/70 p-4 transition-all duration-300 ${
                statusFlash
                  ? hasAnalyzed && result?.fire_detected
                    ? 'border-red-300 shadow-[0_0_0_3px_rgba(248,113,113,0.35)]'
                    : hasAnalyzed
                      ? 'border-emerald-300 shadow-[0_0_0_3px_rgba(16,185,129,0.35)]'
                      : 'border-stone-600 shadow-[0_0_0_3px_rgba(120,113,108,0.25)]'
                  : 'border-stone-700'
              }`}
            >
              <h2 className="text-sm font-semibold uppercase tracking-wider text-stone-300">Status</h2>
              {!hasAnalyzed ? (
                <div className="mt-3 rounded-lg border border-stone-600/40 bg-stone-800/30 p-3 text-stone-300">
                  <p className="text-lg font-bold">AWAITING ANALYSIS</p>
                  <p className="text-sm">Upload image and run analysis to see incident status.</p>
                </div>
              ) : result?.fire_detected ? (
                <div className="mt-3 rounded-lg border border-red-400/40 bg-red-500/10 p-3 text-red-200 animate-pulse">
                  <p className="text-lg font-bold">FIRE DETECTED</p>
                  <p className="text-sm">Confidence: {result.confidence}</p>
                  <p className="text-sm">Region: {result.location_name}</p>
                </div>
              ) : (
                <div className="mt-3 rounded-lg border border-emerald-400/40 bg-emerald-500/10 p-3 text-emerald-200 animate-pulse">
                  <p className="text-lg font-bold">SYSTEM STATUS: SECURE</p>
                  <p className="text-sm">No active fire incident detected.</p>
                </div>
              )}
            </div>

            {result?.fire_detected ? (
              <div ref={fireDashboardRef} className="rounded-2xl border border-cyan-400/30 bg-stone-900/80 p-4">
                <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-cyan-300">Fire Response Dashboard</h2>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="min-w-0 rounded-lg border border-stone-700 bg-stone-950/80 p-3 text-sm text-stone-200">
                    <p className="text-xs uppercase tracking-wider text-stone-400">Exact Coordinates</p>
                    <p className="mt-1">{gpsLat}, {gpsLng}</p>
                  </div>
                  <div className="min-w-0 rounded-lg border border-stone-700 bg-stone-950/80 p-3 text-sm text-stone-200">
                    <p className="text-xs uppercase tracking-wider text-stone-400">Map URL</p>
                    {mapLink ? (
                      <a href={mapLink} target="_blank" rel="noreferrer" className="mt-1 inline-block break-all text-cyan-300 underline">
                        {mapLink}
                      </a>
                    ) : (
                      <p className="mt-1 text-stone-400">Not available</p>
                    )}
                  </div>
                  <div className="min-w-0 rounded-lg border border-stone-700 bg-stone-950/80 p-3 text-sm text-stone-200">
                    <p className="text-xs uppercase tracking-wider text-stone-400">Email Alert Status</p>
                    <p className="mt-1">{emailStatus?.message || 'Pending'}</p>
                    <p className="break-all text-stone-400">Recipients: {emailStatus?.recipients?.join(', ') || 'N/A'}</p>
                    {emailStatus?.failed_recipients?.length ? (
                      <p className="break-all text-rose-300">Failed: {emailStatus.failed_recipients.join(', ')}</p>
                    ) : null}
                  </div>
                  <div className="min-w-0 rounded-lg border border-stone-700 bg-stone-950/80 p-3 text-sm text-stone-200">
                    <p className="text-xs uppercase tracking-wider text-stone-400">PDF Attachment</p>
                    {emailStatus?.pdf_filenames?.length ? (
                      <ul className="mt-1 space-y-1">
                        {emailStatus.pdf_filenames.map((fileName) => (
                          <li key={fileName} className="break-all text-stone-200">
                            {fileName}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-1">Not generated</p>
                    )}
                  </div>
                </div>

                <div className="mt-3 rounded-lg border border-stone-700 bg-stone-950/80 p-3">
                  <p className="text-xs uppercase tracking-wider text-stone-400">NGO Contact Directory</p>
                  {ngoContacts.length ? (
                    <div className="mt-2 overflow-auto">
                      <table className="min-w-full text-left text-sm text-stone-200">
                        <thead>
                          <tr className="text-xs uppercase tracking-wider text-stone-400">
                            <th className="pr-4">Name</th>
                            <th className="pr-4">Email</th>
                            <th>Phone</th>
                          </tr>
                        </thead>
                        <tbody>
                          {ngoContacts.map((contact) => (
                            <tr key={contact.name} className="border-t border-stone-800">
                              <td className="py-2 pr-4">{contact.name}</td>
                              <td className="py-2 pr-4 break-all">{contact.email || 'N/A'}</td>
                              <td className="py-2">{contact.phone_number || 'N/A'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="mt-2 text-sm text-stone-400">No NGO contacts linked for this location.</p>
                  )}
                </div>
              </div>
            ) : null}

            <div className="rounded-2xl border border-stone-700 bg-stone-900/70 p-4">
              <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-stone-300">Incident Details</h2>
              {!hasAnalyzed ? (
                <div className="rounded-lg border border-stone-700 bg-stone-950/80 p-3 text-sm text-stone-300">
                  Analysis has not been run yet. Incident details will appear here after processing.
                </div>
              ) : (
              <div className="grid gap-2 text-sm sm:grid-cols-2">
                <div className="rounded-lg border border-stone-700 bg-stone-950/80 p-3">
                  <p className="text-xs uppercase tracking-wider text-stone-400">Input</p>
                  <p className="mt-1 text-stone-200">{selectedFile ? selectedFile.name : 'No image selected'}</p>
                </div>
                <div className="rounded-lg border border-stone-700 bg-stone-950/80 p-3">
                  <p className="text-xs uppercase tracking-wider text-stone-400">AI Engine</p>
                  <p className="mt-1 text-stone-200">Profile: {analysisProfile}</p>
                  <p className="text-stone-300">Mode: {result?.analysis_mode || 'ai'}</p>
                </div>
                <div className="rounded-lg border border-stone-700 bg-stone-950/80 p-3">
                  <p className="text-xs uppercase tracking-wider text-stone-400">Output</p>
                  <p className="mt-1 text-stone-200">{result?.fire_detected ? 'Fire detected' : 'No active fire'}</p>
                  <p className="text-stone-300">Confidence: {result?.confidence || 'N/A'}</p>
                </div>
                <div className="rounded-lg border border-stone-700 bg-stone-950/80 p-3">
                  <p className="text-xs uppercase tracking-wider text-stone-400">Location</p>
                  <p className="mt-1 text-stone-200">{result?.location_name || 'Awaiting analysis'}</p>
                  <p className="mt-2 text-xs text-stone-400">GPS Source</p>
                  <p
                    className={`inline-block rounded-full px-2 py-1 text-xs font-semibold ${
                      gpsSource === 'drone_metadata'
                        ? 'bg-emerald-500/20 text-emerald-200'
                        : 'bg-amber-500/20 text-amber-200'
                    }`}
                  >
                    {gpsSourceLabel}
                  </p>
                </div>
              </div>
              )}
            </div>

            {result?.fire_detected ? (
              <div className="rounded-2xl border border-amber-400/30 bg-black p-4 font-mono text-sm text-amber-200">
                <h2 className="mb-3 text-sm font-semibold uppercase tracking-wider text-amber-300">Logistics Alert Console</h2>
                {logLines.length ? (
                  logLines.map((line, index) => (
                    <p key={`${line}-${index}`} className="mb-2 leading-6">
                      &gt; {line}
                    </p>
                  ))
                ) : (
                  <p>&gt; Preparing dispatch queue...</p>
                )}
              </div>
            ) : null}
          </article>
        </section>
      </div>
    </main>
  )
}

export default App
