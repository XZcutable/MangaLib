# Changelog

What changed in each release of myMangaLib (the server and the app share a version).

New entries go under **Unreleased**, written for the people using the app. `pnpm release X.Y.Z` turns that
section into the release notes on GitHub and starts a new empty one. Use `###` for headings inside a version.

## Unreleased

## 1.12.2 (2026-12-03)

### Reading

- The video control bar fades out after 3 seconds without moving the mouse (or tapping) and comes back as soon as you do. It stays while the video is paused or the pointer is over it.

## 1.12.1 (2026-12-03)

### Fixes

- Video pages now have a control bar that stays at the bottom of the screen, with play/pause, a seek bar with the time, and sound, in both single-page and vertical scroll. Before, the controls sat at the bottom of the video and were off screen when it was taller than the screen.

## 1.12.0 (2026-12-03)

### Home page

- New order: **Your next read** first, then **Discover**, **Jump back in** (only when you have series in progress) and **Top rated** last.
- **Jump back in** only shows series you haven't finished, in up to two rows. Finished series are still in your reading history.
- **Top rated** shows one row.

### Video pages

- Chapters made only of videos now open; before, the reader stayed on "Loading…".
- Video pages fit the height of the screen by default. Pick another size from the reader's size menu while a video is showing; image pages keep their own size.
- A series made only of videos now gets a frame of its first video as its cover, instead of a blank one.

### Covers

- **Choose a series' cover.** Admins can pick any page, pick a frame of a video page, or upload an image (PNG, JPEG or WebP): open the series, then Manage → Cover → Change cover. "Use the default" goes back to the first page.

## 1.11.0 (2026-12-03)

### Reading

- **Video pages.** `.mp4` files in a chapter folder now show up as pages and play in the reader, looping and muted at first. Buttons under the video play, pause and turn the sound on; in vertical scroll they have their own controls. They also work in downloaded chapters and in the classic reader.
- **One reading direction for everything.** Right-to-left is now a setting on your account, so it follows you to every device. The direction button in the reader changes it for every series (it used to change one series only). If you'd turned on right-to-left on this device before, it's kept.

### Library

- **Scan on a schedule.** Owners can have the server look for new series and chapters automatically, from every 15 minutes to once a day (Settings → Library → Scan automatically). An ongoing series can be checked more often from its Manage panel.
- Series with video pages can't be crunched, since videos have to stay as files to play. Their Manage panel says why, and "Crunch all series" lists them as skipped.
- A series whose first page is a video uses its first image as the cover.

## 1.10.1 (2026-11-18)

### Fixes

- Android: the on-screen keyboard no longer covers the server address and login fields; the screen moves up so you can see what you type.
- Offline reading picks up where you left off, even if you last read online without going back to the series page.
- Progress made offline no longer moves you back when it syncs: if you've read further since (online or on another device), the server keeps the newer spot. Chapters you finished offline are still marked read.
- Offline, when the chapter you stopped in isn't downloaded, the series page says so and offers the next downloaded chapter, instead of quietly starting over.

## 1.10.0 (2026-11-09)

### Feedback

- **Send feedback from the app.** Report a bug, suggest an idea for the app or server, request a series, or report a problem with one, from the new Feedback page (Settings → Feedback), a series page or the reader.
- **Bug reports can include screenshots** (up to 3) and the app's recent log, so problems are easier to track down. The server's recent errors are attached too.
- **Feedback inbox for owners.** Settings → Feedback lists everything people sent, and the navbar badge counts items waiting for a reply. Admins see series requests and problems.

### Fixes

- New series found in the same scan are added in name order.

## 1.9.0 (2026-11-06)

Smarter search.

- Filters with suggestions as you type: `tag:fantasy|action` (either), `tag:fantasy&action` (both), `tag:"slice of life"`.
- `nsfw:` searches NSFW tags; `-nsfw` hides everything NSFW.
- `language:english|japanese` (English, Japanese, Korean, Chinese, Spanish, AI Translated, Mixed).
- `is:unread`, `is:read`, `is:progress`, `is:tagged`, `is:untagged`.
- A leading `-` excludes (`-tag:romance`, `-word`); `"double quotes"` match a phrase. Title search ignores case, accents included.
- A series' language is now picked from a list; existing values are converted when the server starts.
- The old `!tag:` and comma syntax is replaced by the above.

## 1.8.0 (2026-11-06)

### Sharing

- **Share your server with a QR code.** Open the account menu → Share. People scan it with their phone's camera, or with the app, to log in or join.
- **Invite links.** While sign-ups are open, anyone can invite people. Admins can invite people even when sign-ups are closed, and those accounts are approved straight away. Invites expire after 1 to 30 days, work for a set number of people, and can be cancelled.
- **Public address.** Owners can set the address people use from outside (Settings → Users → Public address), so invite links and QR codes work away from your home network.

### Android app

- **Scan a QR code** on the connect screen to add a server or accept an invite. Invite links opened in a phone's browser can open straight in the app.
- **Share the app without internet.** Settings → Share the app sends it to a nearby phone with Quick Share, Bluetooth or any other app.
- **Install from a file.** Checks an app file someone sent you before installing it. Official updates install as usual. Builds that aren't official show a warning first.
- **Back up and restore** your settings and saved servers (Download/myMangaLib). Logins aren't included, so you sign in again after restoring.

## 1.7.0 (2026-11-06)

App lock: Settings → App lock can hide the app behind your face, fingerprint or screen lock when it opens or comes back from the background (right away, or after 1, 5 or 15 minutes). "Hide in recent apps" blanks the app's preview in the app switcher. Android app only.

## 1.6.1 (2026-11-06)

### Fixes

- **Installing the web app behind a login proxy.** On servers behind a login such as Cloudflare Access, browsers couldn't install the web app. They can now.
- **Download menu on small screens.** On a series page, the Download menu no longer runs off the edge of the screen.

On iPhone, browsers never show an install prompt: use Share → Add to Home Screen.
