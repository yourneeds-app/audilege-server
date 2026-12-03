// Resolve a visual mark independently of the transport. Its clock restarts on a new audio file.
function readAlongCueAt(cues, index, targetMs, gapLimitMs) {
    if (!cues[index]) return -1;
    const start = i => Math.round(cues[i].begin * 1000);
    const continues = i => i + 1 < cues.length && cues[i + 1].path === cues[i].path && start(i + 1) >= start(i);
    while (index > 0 && targetMs < start(index) && continues(index - 1)) index--;
    while (continues(index) && targetMs >= start(index + 1)) index++;
    const end = Math.round(cues[index].end * 1000);
    if (targetMs < start(index)) return -1;
    if (targetMs < end || (continues(index) && start(index + 1) - end <= gapLimitMs)) return index;
    return -1;
}

// Offsets refer to the original text. Audio timing can add boundaries inside a sentence.
function audilegePhraseBounds(text, start, end, offset, pauses = []) {
    const cuts = pauses.filter(at => at > start && at < end);
    const punctuation = /(?:[,;:]|[–—])(?:[»”"’)]*)\s+(?=\S)/gu;
    for (const match of text.slice(start, end).matchAll(punctuation)) {
        cuts.push(start + match.index + match[0].length);
    }
    let from = start, to = end;
    for (const cut of cuts) {
        if (cut <= offset) from = Math.max(from, cut);
        else to = Math.min(to, cut);
    }
    while (from < offset && /\s/u.test(text[from])) from++;
    while (to > offset + 1 && /\s/u.test(text[to - 1])) to--;
    return [from, to];
}
