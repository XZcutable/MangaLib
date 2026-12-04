import { forwardRef, useEffect, useImperativeHandle, useRef } from "react"

export const isVideoPage = (page) => page?.kind === "video"

// A video page (.mp4). It plays while at least half of it is on screen and loops like an animated page.
// Browsers only start videos on their own when they're muted, so `muted` starts true; if playing with sound
// is refused, it falls back to muted and reports that with onMutedChange.
export const PageVideo = forwardRef(function PageVideo(
  { src, muted, onMutedChange, onSize, onPlayingChange, className, style, controls = false, ...rest },
  ref,
) {
  const videoRef = useRef(null)
  useImperativeHandle(ref, () => videoRef.current, [])

  useEffect(() => {
    const video = videoRef.current
    if (video) video.muted = muted
  }, [muted])

  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    const play = () =>
      video.play().catch(() => {
        if (video.muted) return
        video.muted = true
        onMutedChange?.(true)
        video.play().catch(() => {})
      })
    const observer = new IntersectionObserver(
      ([entry]) => (entry.intersectionRatio >= 0.5 ? play() : video.pause()),
      { threshold: [0, 0.5] },
    )
    observer.observe(video)
    return () => observer.disconnect()
    // onMutedChange only matters when play() is refused
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src])

  return (
    <video
      ref={videoRef}
      src={src}
      muted={muted}
      loop
      playsInline
      preload="metadata"
      controls={controls}
      disablePictureInPicture
      onLoadedMetadata={(event) => {
        const { videoWidth, videoHeight } = event.currentTarget
        if (videoWidth) onSize?.({ width: videoWidth, height: videoHeight })
      }}
      onPlay={() => onPlayingChange?.(true)}
      onPause={() => onPlayingChange?.(false)}
      onVolumeChange={(event) => onMutedChange?.(event.currentTarget.muted)}
      className={className}
      style={style}
      {...rest}
    />
  )
})
