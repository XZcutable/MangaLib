import { formatDistanceToNow } from "date-fns"
import { parseServerDate } from "./api"

// Choices for how often to scan, in minutes (the server takes any 5 to 10080, or 0 for off)
export const SCAN_INTERVALS = [
  { value: 15, label: "Every 15 minutes" },
  { value: 60, label: "Every hour" },
  { value: 360, label: "Every 6 hours" },
  { value: 720, label: "Every 12 hours" },
  { value: 1440, label: "Once a day" },
]

// The choices, plus the current value when it was set some other way (e.g. SCAN_INTERVAL in config.toml)
export function intervalOptions(current) {
  if (!current || SCAN_INTERVALS.some((option) => option.value === current)) return SCAN_INTERVALS
  return [...SCAN_INTERVALS, { value: current, label: `Every ${current} minutes` }].sort((a, b) => a.value - b.value)
}

const ago = (value) => formatDistanceToNow(parseServerDate(value), { addSuffix: true })

// "Last checked 3 hours ago, next in about 1 hour", from a scan_schedule in an API response
export function scheduleSummary({ interval, last_scan, next_scan }) {
  const parts = [last_scan ? `Last checked ${ago(last_scan)}` : "Not checked yet"]
  if (interval && next_scan) {
    parts.push(parseServerDate(next_scan) <= new Date() ? "next check within a minute" : `next ${ago(next_scan)}`)
  }
  return parts.join(", ")
}

export const NOT_RUNNING_NOTE =
  "Scheduled scans only run when the server is started with mymangalib serve (as the Docker image is)."
