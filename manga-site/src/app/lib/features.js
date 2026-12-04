import { useAuth } from "../context/AuthContext"

// What the connected server supports, from GET /server/info "api_version". An older server is
// missing newer routes, so the app hides those features instead of showing errors.
// While the version isn't known (offline, still loading) everything is assumed to work.
export const APP_API_VERSION = 10

export function useServerFeatures() {
  const { serverInfo } = useAuth()
  const version = serverInfo ? (serverInfo.api_version ?? 1) : null
  const known = version !== null
  const v2 = !known || version >= 2
  return {
    // Version 1 servers lack the reader features the "older server" notice lists
    serverOutdated: known && version < 2,
    ratings: v2,
    chapterMarks: v2,
    seriesDetails: v2,
    // 3: the owner installs server updates from Settings
    serverUpdates: !known || version >= 3,
    // 4: the owner moves library folders and series between them
    moveFiles: !known || version >= 4,
    // 5: the owner crunches every series at once
    crunchAll: !known || version >= 5,
    // 6: invite links and the owner's public address
    invites: !known || version >= 6,
    // 7: the search language (tag:a|b, nsfw:, language:, is:) and its suggestions
    searchSyntax: !known || version >= 7,
    // 8: sending feedback (bugs, ideas, content requests) and the inbox in Settings
    feedback: !known || version >= 8,
    // 9: scheduled scans (the library's interval and each series' own)
    scanSchedule: !known || version >= 9,
    // 10: the "reading" list (history without finished series) and choosing covers
    readingList: !known || version >= 10,
    coverPicker: !known || version >= 10,
  }
}
