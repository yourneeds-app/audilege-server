// Shared by the Android and web readers. All times are integer milliseconds.
// Each chapter row is [text anchor, audio track, start, end] in playback order.
(() => {
    "use strict";

    function createTimeline(rows) {
        const timedAnchors = new Set();
        const pauseAnchors = new Set();
        const runOf = new Uint32Array(rows.length);
        const starts = [];
        for (let i = 0; i < rows.length; i++) {
            const [anchor, track, start] = rows[i];
            const previous = rows[i - 1];
            if (!previous || track !== previous[1] || start < previous[2]) starts.push(i);
            runOf[i] = starts.length - 1;
            if (anchor != null) {
                timedAnchors.add(anchor);
                if (previous && track === previous[1] && start - previous[3] >= 200) {
                    pauseAnchors.add(anchor);
                }
            }
        }
        starts.push(rows.length);

        // A track may occur more than once, with a restarted clock. A search stays
        // inside the contiguous run containing the player's current cue.
        function atOrBefore(from, time, first, limit) {
            if (time < rows[first][2]) return -1;
            if (time >= rows[from][2] && (from + 1 === limit || time < rows[from + 1][2])) {
                return from;
            }
            let low = first, high = limit;
            while (low < high) {
                const mid = low + Math.floor((high - low) / 2);
                if (rows[mid][2] <= time) low = mid + 1;
                else high = mid;
            }
            return low - 1;
        }

        function cueAt(from, positionMs, delayMs, unit) {
            const time = positionMs - delayMs;
            if (!rows[from] || !Number.isFinite(time)) return -1;
            const run = runOf[from], limit = starts[run + 1];
            const at = atOrBefore(from, time, starts[run], limit);
            if (at < 0) return -1;
            const end = rows[at][3];
            if (time < end) return at;
            const maxGap = unit === "phrase" ? 1500 : 150;
            return at + 1 < limit && rows[at + 1][2] - end <= maxGap ? at : -1;
        }

        // The native player can skip calls into its visible WebView until this
        // position. An explicit seek or change of track/offset invalidates the hint.
        function nextBoundary(from, positionMs, delayMs) {
            const time = positionMs - delayMs;
            if (!rows[from] || !Number.isFinite(time)) return null;
            const run = runOf[from], first = starts[run], limit = starts[run + 1];
            const at = atOrBefore(from, time, first, limit);
            if (at < 0) return rows[first][2] + delayMs;
            const nextStart = at + 1 < limit ? rows[at + 1][2] : Infinity;
            const end = rows[at][3];
            const boundary = end > time ? Math.min(end, nextStart) : nextStart;
            return Number.isFinite(boundary) ? boundary + delayMs : null;
        }
        return {cueAt, nextBoundary, timedAnchors, pauseAnchors};
    }

    // Work on a single sentence. Its leading untimed words accompany the first
    // timed word. All other untimed words accompany the preceding timed word.
    function wordOwners(ids, timedAnchors) {
        let owner = ids.find(id => timedAnchors.has(id));
        return ids.map(id => {
            if (timedAnchors.has(id)) owner = id;
            return owner == null ? null : owner;
        });
    }

    // Offsets are UTF-16 indices in the original text, also used by DOM Range.
    // Both adapters supply a sorted list of offsets after spoken pauses.
    function phraseBounds(text, start, end, offset, pauses = []) {
        let from = start, to = end;
        let low = 0, high = pauses.length;
        while (low < high) {
            const mid = low + Math.floor((high - low) / 2);
            if (pauses[mid] <= offset) low = mid + 1;
            else high = mid;
        }
        if (low > 0) from = Math.max(start, pauses[low - 1]);
        if (low < pauses.length) to = Math.min(end, pauses[low]);

        const punctuation = /(?:[,;:]|[–—])(?:[»”"’)]*)\s+(?=\S)/gu;
        const sentence = text.slice(start, end);
        let match;
        while ((match = punctuation.exec(sentence)) !== null) {
            const cut = start + match.index + match[0].length;
            if (cut <= offset) from = Math.max(from, cut);
            else { to = Math.min(to, cut); break; }
        }
        while (from < offset && /\s/u.test(text[from])) from++;
        while (to > offset + 1 && /\s/u.test(text[to - 1])) to--;
        return [from, to];
    }

    const host = typeof window === "undefined" ? globalThis : window;
    host.AudilegeReadAlong = Object.freeze({createTimeline, wordOwners, phraseBounds});
})();
