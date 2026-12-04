import { MangaSection } from "../components/MangaSection"
import { useMangaList } from "../hooks/useMangaList"
import { useServerFeatures } from "../lib/features"

// Enough for two rows of the widest grid (5 columns); MangaSection trims to the rows that fit
const TWO_ROWS = 10
const ONE_ROW = 5

export function Home() {
  const { ratings, readingList } = useServerFeatures()
  const queued = useMangaList("queued", { limit: 10 })
  const discover = useMangaList("random", { limit: 15 })
  // Series in progress. An older server has no "reading" list, so its history is filtered here instead
  // (a little more is asked for, since finished series are dropped).
  const history = useMangaList(readingList ? "reading" : "history", { limit: readingList ? TWO_ROWS : 30 })
  const inProgress = readingList ? history : { ...history, items: history.items.filter((item) => !item.user?.is_read) }
  // An older server has no "rated" list; asking for it would show an error
  const rated = useMangaList(ratings ? "rated" : "favorites", { limit: ONE_ROW })
  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <MangaSection title="Your next read" list={queued} seeAllPath="/bookmarks" hideWhenEmpty />
      <MangaSection
        title="Discover"
        list={discover}
        seeAllPath="/random"
        emptyMessage="Your library is empty. Add a manga folder in the server settings and scan it."
      />
      <MangaSection
        title="Jump back in"
        list={inProgress}
        showProgress
        seeAllPath="/history"
        hideWhenEmpty
        maxRows={2}
      />
      {ratings && (
        <MangaSection title="Top rated" list={rated} seeAllPath="/top-rated" hideWhenEmpty maxRows={1} />
      )}
    </div>
  )
}
