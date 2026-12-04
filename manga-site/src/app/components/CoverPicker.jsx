import { useEffect, useRef, useState } from "react"
import { Film, Upload } from "lucide-react"
import { toast } from "sonner"
import { useStyles } from "../hooks/useStyles"
import { api, imageUrl } from "../lib/api"
import { isVideoPage } from "./PageVideo"

const UPLOAD_TYPES = "image/png,image/jpeg,image/webp"

const formatTime = (seconds) => {
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}.${Math.floor((seconds % 1) * 10)}`
}

// Admins choose a series' cover: any page, a frame of a video page, or an uploaded image (API version 10)
export function CoverPicker({ manga, onClose, onSaved }) {
  const s = useStyles()
  const current = manga.cover ?? { kind: "default", video_frames: true }
  const [chapterNumber, setChapterNumber] = useState(
    current.kind === "page" ? current.chapter : (manga.chapters[0]?.number ?? 1),
  )
  const [pages, setPages] = useState(null)
  const [selected, setSelected] = useState(null) // a page from the chapter
  const [saving, setSaving] = useState(false)
  const videoRef = useRef(null)
  const fileRef = useRef(null)

  useEffect(() => {
    const controller = new AbortController()
    setPages(null)
    setSelected(null)
    api
      .chapter(manga.id, chapterNumber, controller.signal)
      .then((chapter) => {
        setPages(chapter.pages)
        if (current.kind === "page" && current.chapter === chapterNumber) {
          setSelected(chapter.pages.find((page) => page.number === current.page) ?? null)
        }
      })
      .catch((error) => error.name !== "AbortError" && toast.error(error.message))
    return () => controller.abort()
    // Only when the chapter changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [manga.id, chapterNumber])

  // A video starts at the frame chosen before, if it's the current cover
  const startTime =
    selected && current.kind === "page" && current.chapter === chapterNumber && current.page === selected.number
      ? (current.time ?? 0)
      : 0

  const save = async (action, message) => {
    setSaving(true)
    try {
      await action()
      toast.success(message)
      onSaved()
      onClose()
    } catch (error) {
      toast.error(error.message)
    } finally {
      setSaving(false)
    }
  }

  const useSelected = () => {
    if (!selected) return
    const time = isVideoPage(selected) ? (videoRef.current?.currentTime ?? 0) : undefined
    save(
      () => api.setCover(manga.id, { chapter: chapterNumber, page: selected.number, time }),
      isVideoPage(selected) ? `Cover set to the frame at ${formatTime(time)}` : `Cover set to page ${selected.number}`,
    )
  }

  const upload = (event) => {
    const file = event.target.files?.[0]
    event.target.value = ""
    if (file) save(() => api.uploadCover(manga.id, file), "Cover uploaded")
  }

  const describeCurrent =
    current.kind === "upload"
      ? "An uploaded image."
      : current.kind === "page"
        ? `Chapter ${current.chapter}, page ${current.page}${current.time != null ? ` at ${formatTime(current.time)}` : ""}.`
        : "The first page (or a frame of the first video)."

  return (
    <div className="fixed inset-0 z-[70] bg-black/60 flex items-end sm:items-center justify-center p-0 sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="cover-title"
        className={`w-full sm:max-w-2xl max-h-[92vh] flex flex-col rounded-t-lg sm:rounded-lg border pb-[env(safe-area-inset-bottom)] ${
          s.dark ? "bg-gray-900 border-gray-800" : "bg-white border-gray-200"
        }`}
      >
        <div className="p-5 pb-3 space-y-3">
          <div>
            <h2 id="cover-title" className={s.dark ? "text-white" : "text-gray-900"}>
              Choose a cover
            </h2>
            <p className={`text-sm mt-1 ${s.muted}`}>Now: {describeCurrent}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {manga.chapters.length > 1 && (
              <select
                className={`${s.input} min-w-0 flex-1`}
                value={chapterNumber}
                onChange={(event) => setChapterNumber(Number(event.target.value))}
                aria-label="Chapter"
              >
                {manga.chapters.map((chapter) => (
                  <option key={chapter.number} value={chapter.number}>
                    Chapter {chapter.number}
                    {chapter.title ? ` · ${chapter.title}` : ""}
                  </option>
                ))}
              </select>
            )}
            <button type="button" className={s.button} disabled={saving} onClick={() => fileRef.current?.click()}>
              <span className="inline-flex items-center gap-2">
                <Upload className="w-4 h-4" /> Upload an image
              </span>
            </button>
            <input ref={fileRef} type="file" accept={UPLOAD_TYPES} className="hidden" onChange={upload} />
          </div>
        </div>

        {selected && isVideoPage(selected) && (
          <div className="px-5 pb-3">
            <video
              ref={videoRef}
              key={selected.image_url}
              src={`${imageUrl(selected.image_url)}#t=${startTime}`}
              controls
              muted
              playsInline
              preload="auto"
              className="w-full max-h-[40vh] bg-black rounded-md"
            />
            <p className={`text-xs mt-1 ${s.muted}`}>
              Pause or scrub to the frame you want, then choose "Use this frame".
            </p>
          </div>
        )}

        <div className="px-5 overflow-y-auto min-h-[8rem]">
          {pages === null ? (
            <p className={s.muted}>Loading pages…</p>
          ) : (
            <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 pb-2">
              {pages.map((page) => {
                const video = isVideoPage(page)
                const unusable = video && !current.video_frames
                const active = selected?.number === page.number
                return (
                  <button
                    key={page.number}
                    type="button"
                    disabled={unusable}
                    onClick={() => setSelected(page)}
                    title={unusable ? "This server can't read video frames" : `Page ${page.number}`}
                    aria-pressed={active}
                    className={`relative aspect-[2/3] rounded-md overflow-hidden border-2 disabled:opacity-40 ${
                      active ? "border-brand-500" : "border-transparent hover:border-brand-500/50"
                    } ${s.dark ? "bg-gray-800" : "bg-gray-200"}`}
                  >
                    {video ? (
                      // The first frame, as a preview; the frame itself is picked in the player above
                      <video
                        src={`${imageUrl(page.image_url)}#t=0.1`}
                        muted
                        playsInline
                        preload="metadata"
                        className="w-full h-full object-cover pointer-events-none"
                      />
                    ) : (
                      <img
                        src={imageUrl(page.image_url)}
                        alt=""
                        loading="lazy"
                        decoding="async"
                        className="w-full h-full object-cover"
                      />
                    )}
                    <span className="absolute bottom-1 left-1 inline-flex items-center gap-1 rounded bg-black/70 px-1.5 text-xs text-white">
                      {video && <Film className="w-3 h-3" />}
                      {page.number}
                    </span>
                  </button>
                )
              })}
            </div>
          )}
        </div>

        <div className="p-5 pt-4 flex flex-wrap gap-3 justify-end">
          {current.kind !== "default" && (
            <button
              type="button"
              className={`${s.button} mr-auto`}
              disabled={saving}
              onClick={() => save(() => api.resetCover(manga.id), "Back to the default cover")}
            >
              Use the default
            </button>
          )}
          <button type="button" className={s.button} disabled={saving} onClick={onClose}>
            Cancel
          </button>
          <button type="button" className={s.primaryButton} disabled={saving || !selected} onClick={useSelected}>
            {saving ? "Saving…" : selected && isVideoPage(selected) ? "Use this frame" : "Use this page"}
          </button>
        </div>
      </div>
    </div>
  )
}
