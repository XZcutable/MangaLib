import { useCallback, useState } from "react"
import { useAuth } from "../context/AuthContext"
import { canSyncDirection, chooseDirection, savedDirection } from "../lib/readingDirection"

// The user's reading direction ("ltr" or "rtl") for every series, and a function to change it everywhere.
// The account's choice wins; offline or on an older server, the copy on this device is used.
export function useReadingDirection() {
  const { user, setUser, status, serverInfo } = useAuth()
  const [saved, setSaved] = useState(savedDirection)
  const direction = (user?.reading_direction ?? saved) === "rtl" ? "rtl" : "ltr"

  const setDirection = useCallback(
    (value) => {
      setSaved(value)
      // Shown straight away; the server's answer replaces it
      setUser((current) => current && { ...current, reading_direction: value })
      chooseDirection(value, { online: status === "ready" && canSyncDirection(serverInfo) }).then(
        (updated) => updated && setUser(updated),
      )
    },
    [setUser, status, serverInfo],
  )

  return [direction, setDirection]
}
