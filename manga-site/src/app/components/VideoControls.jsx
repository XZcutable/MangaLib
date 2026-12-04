import { useEffect, useState } from "react"
import { Pause, Play, Volume2, VolumeX } from "lucide-react"

const clock = (seconds) => {
  if (!Number.isFinite(seconds)) return "0:00"
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`
}

// Play, seek and sound for the video page being read, kept on screen at the bottom of the reader. The video's
// own controls sit at its bottom edge, which is off screen when the video is taller than the screen.
// It's rendered outside the page area, so its taps and drags never turn the page.
export function VideoControls({ video, muted, onMutedChange, style }) {
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)

  useEffect(() => {
    if (!video) return
    const sync = () => {
      setPlaying(!video.paused)
      setTime(video.currentTime)
      setDuration(Number.isFinite(video.duration) ? video.duration : 0)
    }
    sync()
    const events = ["play", "pause", "timeupdate", "loadedmetadata", "durationchange", "seeked"]
    events.forEach((name) => video.addEventListener(name, sync))
    return () => events.forEach((name) => video.removeEventListener(name, sync))
  }, [video])

  if (!video) return null
  const button = "p-2 rounded-full hover:bg-white/15 shrink-0"
  return (
    <div
      className="absolute left-1/2 -translate-x-1/2 z-[5] w-[min(32rem,calc(100%-1.5rem))] flex items-center gap-2 rounded-full bg-black/75 px-2 py-1 text-white text-xs tabular-nums transition-[bottom] duration-200"
      style={style}
      onClick={(event) => event.stopPropagation()}
    >
      <button
        onClick={() => (video.paused ? video.play().catch(() => {}) : video.pause())}
        className={button}
        aria-label={playing ? "Pause video" : "Play video"}
        title={playing ? "Pause" : "Play"}
      >
        {playing ? <Pause className="w-5 h-5" /> : <Play className="w-5 h-5" />}
      </button>
      <span className="shrink-0">{clock(time)}</span>
      <input
        type="range"
        min={0}
        max={duration || 0}
        step={0.05}
        value={Math.min(time, duration || 0)}
        disabled={!duration}
        onChange={(event) => {
          video.currentTime = Number(event.target.value)
          setTime(video.currentTime)
        }}
        className="flex-1 min-w-0 accent-brand-500"
        aria-label="Video position"
      />
      <span className="shrink-0">{clock(duration)}</span>
      <button
        onClick={() => onMutedChange(!muted)}
        className={button}
        aria-label={muted ? "Turn sound on" : "Turn sound off"}
        title={muted ? "Sound on" : "Sound off"}
      >
        {muted ? <VolumeX className="w-5 h-5" /> : <Volume2 className="w-5 h-5" />}
      </button>
    </div>
  )
}
