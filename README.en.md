# Audilege Server 0.4.46

## Metadata and podcast episodes

In a title's details, open **Options → Edit metadata**. Choose catalogues and run a search. Combine fields from several results, compare current and proposed values, and preview audiobook and book covers separately. Select **Edit manually** to protect individual fields. Up to ten manual changes per title can be undone in reverse order while the saved state still matches.

**Administration → Metadata & review** shows progress, pending suggestions, applied changes and manual history. Matching accounts for editions, nearby volumes, folder names and previous corrections to names, series and tags. Image checks consider dimensions and shape. FFmpeg adds decoding and contrast checks when available. Ambiguous changes stay pending. Selected catalogues receive queries. When AI is enabled, individual searches also share comparison data about books, catalogue matches and relevant corrections with the configured provider.

**About this episode** shows the feed's paragraphs, links and timestamps. Subscriptions update on feed refresh. Existing standalone imports are checked once per feed after the update. Use **Refresh feed** in the editor for an immediate check. Missing entries retain their existing notes. Protected notes stay in place until you choose **Original feed** to resume automatic updates. Audio stays unchanged.

**Generate AI summary** sends filtered notes to your configured provider on request. Audilege filters typical advertising lines, web links and email addresses. Review the summary before saving. It stays separate and is hidden when the source changes. Android 0.4.78 or later also refreshes notes for existing downloads during library sync.

Continue listening opens the player at your saved position. Press Play to resume. Chapters advance automatically within a book. Playback stops at the end of the last chapter, leaving the other titles in Up Next for you to choose.

The open library checks progress every 15 seconds and when you return to its tab. The in-progress filter checks each edition separately. Search within the selected category or switch to Everywhere. Returning to a list preserves expanded books and episodes.

The web reader loads the table of contents and the section you open separately. The server prepares compressed index data during import for new titles and on the first request after the update for existing titles.

Swipe through up to twelve more titles in progress on Home. Up Next remembers your preferred view and shows covers in both the list and the grid.

Home resumes books, audiobooks, podcasts and read-alongs in the last used mode. It shows your queue, ongoing series and new podcast episodes. Up Next is a separate page that also accepts ebooks. Your profile shares the order between Android and the web. The featured title and listening player use the artwork colors of the current edition.

Select text in the web reader to look up a word, highlight a passage or add a note. The included German and bilingual German/English dictionaries work without external queries. Reader tools let you edit and export notes. Signing in to the same profile shares text annotations with Android 0.4.55 or later.

Listening history keeps positions from jumps and sleep timers in the current browser. Playback speed is saved per book or podcast show. Podcasts can skip a show's intro and display publisher-supplied chapters and searchable transcripts, with seeking when timestamps are available.

On update, books marked as finished in previous Audiobookshelf imports are matched to your library for the corresponding profile. Open **Statistics → Imported completions** to review unresolved books, choose an edition or change an existing match.

Alignment jobs show measured progress for the current stage. On Linux, run `sh worker/install.sh` in the updated server folder to install the worker that reports progress.

The one-time Audiobookshelf import is under Settings → Audiobookshelf statistics.

Audilege Server is the only officially supported server for the Audilege app. It stores ebooks, audiobooks, synchronized read-along editions and subscribed podcasts on your own computer. Sign in with the same server account to share reading and listening positions between the web reader and Audilege for Android.

## Upgrade to 0.4.8

Home shows your last title, mode and progress, followed by other titles in progress, recent additions and podcast subscriptions.

## Upgrade to 0.4.7

Audiobooks and podcasts continue playing while browsing the library, title details, statistics and settings. A compact player offers artwork, title and playback control. Single-section podcasts omit redundant chapter and filename information.

Library reviews can fill missing fields from title folders and selected catalogues. Matching titles and authors identify series and volumes. Edition-specific details such as year and publisher require a matching ISBN. Uncertain changes remain available for review, and applied changes can be undone. An administrator can enable automatic review of new book imports in “AI provider & model”. Selected catalogues receive search queries, and an enabled model receives comparison data.

The web reader fits centered pages to the window height. Wide windows show two columns and smaller windows one. Page controls stay visible. When creating a read-along edition, a unique scanned companion in the same title folder is preselected. Multiple candidates are offered for manual selection.

Sort the web library by series or storage location in either direction. Volumes within each series stay in reading order. Select “Show series” to display series names and available volume numbers on book cards. Sorting by location shows scanned titles’ relative source paths. For a folder layout such as `Author/Series/Vol 02 - Title`, the web library fills missing series and volume information from the path. Existing metadata takes priority.

Numbered CD, Disc or Disk folders inside one book folder are scanned as one audiobook in disc and track order. An existing collection is regrouped automatically during scanning.

Stop the existing server, back up its data folder, and replace the program files in the existing program directory. Restart the same task or service with its previous arguments. Dedicated data paths, ports, worker settings and reverse proxy configuration are site-specific. The web UI supports the root or a nested public mount; redirect the bare mount to its trailing slash, strip the prefix upstream and preserve the public Host header.

**Administration → Media inbox → Link existing library** monitors an existing collection read-only. Keep the originals accessible. Streaming uses the source tracks and EPUBs. Offline audiobook downloads use temporary space for one generated EPUB. The copy-based inbox remains available in a separate folder. Audiobookshelf imports and Android/web sessions share one profile history with current and longest activity streaks.

## Install

On Windows x64, extract the complete release ZIP and open **Start-Audilege.cmd**. Create an administrator account in the console. The optional CPU alignment worker uses WSL 2, Node.js, FFmpeg and a language model. First-time setup needs internet access, several GB of free disk space and may require a restart. For library playback without worker setup, run `AudilegeServer.exe --ohne-worker --bind 0.0.0.0`.

On Linux, extract the release archive and run `sh start.sh` with Python 3.10 or later. Install Node.js 24, FFmpeg and FFprobe 7 or later and run `sh worker/install.sh` to set up alignment. Pillow is optional for generating smaller shelf thumbnails.

Open the server’s LAN address on port 8472 in a browser. In the Android app, add a profile using the full Audilege Server address and the same username and password as in the web reader. After an update, continue using your existing profile to access your downloads and saved positions. For internet access, serve Audilege through an HTTPS reverse proxy. Choose the interface language at sign-in or in Settings.

## Use the library

A synchronized book appears in **Audilege**, **E-Books** and **Audiobooks** and has a single entry under **All**. In the audiobook shelf its audio cover and listening action take priority. In the e-book shelf its book cover and reading action come first.

Select the server media folder from Administration. The server monitors Ebooks, Audiobooks, Readaloud and Podcasts. Subscribe with a podcast RSS URL to automatically keep the five newest episodes on this server. To create a synchronized edition, open a title and select its companion ebook or audio. After conversion, pick whether to keep the original managed files or move them into the recoverable trash. External source files remain under your control.

Search for titles, authors, series or genres from the main navigation. Open a book to read, listen or follow the real narration, depending on the available media. **Aa** controls the reading layout. Tools provide in-book search, bookmarks, a sleep timer and browser text-to-speech where available.

## Administration

Library checks can use Ollama, OpenAI, Anthropic, Gemini or a compatible endpoint. An administrator selects the provider, model, scope and catalogues. Running a check with AI enabled sends catalogue metadata from the selected titles and nearby matches to that model. A saved API key belongs to its configured endpoint. For a compatible provider using environment variables, set both `AUDILEGE_AI_KEY` and `AUDILEGE_AI_ENDPOINT`.

For account recovery, configure SMTP with STARTTLS and the public HTTPS address. Supply the SMTP password through `AUDILEGE_SMTP_PASSWORD`. Users must verify their email address. A reset link expires after 20 minutes.

With the server stopped, use `--backup NEW_FOLDER` or `--restore BACKUP` with the executable or Python entry point. Restore verifies checksums and keeps the previous data separately. Back up any external media folder and private service credentials separately. Use `--reset-password USERNAME` for local account recovery.

The Windows and Linux packages, release notes and SHA-256 checksums are available from [GitHub Releases](https://github.com/yourneeds-app/audilege-server/releases). Component information is in [THIRD_PARTY.md](THIRD_PARTY.md).
