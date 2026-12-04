import { useEffect } from "react"
import { api } from "./api"
import { getLocal, setLocal } from "./storage"

// One reading direction per user, for every series. Servers with API version 9 keep it on the account, so it
// follows the user to every device; this device keeps a copy for reading offline and for older servers.
// The reader's direction button and Settings → Reading both change it (hooks/useReadingDirection.js).
export const DIRECTION_KEY = "readerDirection"
// "1" while a change hasn't reached the server (made offline, or the request failed); sent when it can be
const UNSENT_KEY = "readerDirectionUnsent"
const SYNC_API_VERSION = 9

export const canSyncDirection = (serverInfo) => (serverInfo?.api_version ?? 0) >= SYNC_API_VERSION

export const savedDirection = () => (getLocal(DIRECTION_KEY, "ltr") === "rtl" ? "rtl" : "ltr")

// Saves the choice on this device and sends it to the server when it can. Resolves to the updated account,
// or null when it was only saved here.
export async function chooseDirection(value, { online }) {
  setLocal(DIRECTION_KEY, value)
  if (!online) {
    setLocal(UNSENT_KEY, "1")
    return null
  }
  try {
    const { user } = await api.setPreferences({ reading_direction: value })
    setLocal(UNSENT_KEY, "")
    return user
  } catch {
    setLocal(UNSENT_KEY, "1")
    return null
  }
}

// Keeps this device's copy and the account's in step. Used once, by AuthProvider.
// - A change that hasn't reached the server, or a choice made here before the server kept one, is sent.
// - Otherwise the account's choice (perhaps made on another device) replaces the copy here.
export function useDirectionSync({ status, user, serverInfo, setUser }) {
  const accountDirection = user?.reading_direction
  const userId = user?.id
  const supported = canSyncDirection(serverInfo)
  useEffect(() => {
    if (status !== "ready" || userId === undefined || !supported) return
    const saved = getLocal(DIRECTION_KEY, null)
    const unsent = getLocal(UNSENT_KEY, "") === "1"
    if (saved && saved !== accountDirection && (unsent || accountDirection == null)) {
      chooseDirection(saved, { online: true }).then((updated) => updated && setUser(updated))
    } else if (accountDirection) {
      setLocal(DIRECTION_KEY, accountDirection)
      if (unsent) setLocal(UNSENT_KEY, "")
    }
  }, [status, userId, accountDirection, supported, setUser])
}
