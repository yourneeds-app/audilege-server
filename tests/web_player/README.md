# Web player checks

Run `python -B tests/web_player/run.py` from the server checkout. The tests need FFmpeg with FFprobe, Node.js, Playwright and a Chromium browser with WAV support. Set `QA_PLAYWRIGHT` to a local Playwright module path and `QA_BROWSER` to a Chromium executable if they are installed separately.

The runner creates a temporary library with fictional audio and a test EPUB, binds only to localhost and closes the browser and server after the tests. It checks playback clocks, intentional restarts, connection failures, recovery, chapter transitions, sleep timers and completion with a populated queue.
