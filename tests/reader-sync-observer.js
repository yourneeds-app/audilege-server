"use strict";

// Render the fixture in the production reader and drive its media clock explicitly.
function observeReaderMarks({cues: fixtureCues, checks, sentences, delayMs=0}, xhtml) {
    const path = "fixture.xhtml";
    const mode = $("mode");
    const root = $("text");
    const wordIds = new Set(sentences.flatMap(sentence => sentence.words.map(word => word.id)));
    const fragment = anchor => anchor.slice(anchor.lastIndexOf("#") + 1);
    let seconds = 0;
    Object.defineProperties(media, {
        currentTime: {configurable: true, get: () => seconds, set: value => { seconds = value; }},
        paused: {configurable: true, value: false}
    });

    current = {id: 1, title: "Test", category: "audilege", authors: []};
    readerMode = "along";
    $("loginView").hidden = true;
    $("shell").hidden = false;
    $("shelf").hidden = true;
    $("reader").hidden = false;
    $("reader").dataset.mode = readerMode;
    $("detailHero").hidden = true;
    $("activeBook").hidden = false;
    document.documentElement.dataset.emphasis = "line";
    followPassage = false;
    chapter = 0;
    cues = fixtureCues.map(cue => ({
        path: cue.track, anchor: path + "#" + cue.id,
        begin: cue.begin / 1000, end: cue.end / 1000
    }));
    activeSection = {path, name: "Test", cues, cueCount: cues.length, finalAudioCues: []};
    publication = {fileId: 1, language: "de", sections: [activeSection]};
    currentPassage = chapterModel(xhtml, path);
    markDelayPref.value = String(delayMs);
    if (markDelayPref.value !== String(delayMs)) throw Error("Offset unavailable: " + delayMs);
    markDelayPref.dispatchEvent(new Event("change"));
    cueIndex = 0;
    mode.value = "word";
    renderPassage(root, currentPassage, false);

    function markedAnchor() {
        const cue = cues[highlightedCueIndex];
        return cue ? fragment(cue.anchor) : null;
    }

    function underlinedRuns() {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        const runs = [];
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            for (let span = node.parentElement; span !== root; span = span.parentElement) {
                if (getComputedStyle(span).textDecorationLine.includes("underline")) {
                    runs.push(node);
                    break;
                }
            }
        }
        return runs;
    }

    function replay(unit, observe) {
        seconds = 0;
        cueIndex = 0;
        pendingSeek = null;
        mode.value = unit;
        highlight();
        return checks.map(({at, from}) => {
            seconds = at / 1000;
            cueIndex = from;
            // Run one real follow frame per sample; the next sample drives the next frame.
            follow();
            cancelAnimationFrame(frame);
            return observe();
        });
    }

    function observeWord() {
        if (root.querySelector(".phraseCurrent") || CSS.highlights?.get("audilege-phrase")?.size)
            throw Error("A phrase remains marked in word mode");
        const ids = underlinedRuns().map(node =>
            node.parentElement.closest("[data-anchor]")?.dataset.anchor
        ).filter(Boolean).map(fragment).filter(id => wordIds.has(id));
        return {word: markedAnchor(), words: [...new Set(ids)]};
    }
    function observePhrase() {
        const text = underlinedRuns().map(node => node.textContent).join("");
        return {phrase: markedAnchor(), text: text.trim()};
    }
    function observeModes() {
        const words = replay("word", observeWord);
        const phrases = replay("phrase", observePhrase);
        return words.map((word, i) => ({...word, ...phrases[i]}));
    }
    const observed = observeModes();
    const original = currentPassage;
    activeSection.tokens = original.runs.map(run => [run.text, run.anchor, run.sentence]);
    currentPassage = null;
    renderText();
    if (JSON.stringify(observeModes()) !== JSON.stringify(observed))
        throw Error("Indexed plain text yields different highlights from the EPUB chapter");
    currentPassage = original;
    renderPassage(root, original, false);
    const marks = ".current, .phraseCurrent";
    readerMode = "listen";
    syncMode(0);
    if (root.querySelector(marks)) throw Error("A read-along mark remains after switching to Listen");
    readerMode = "along";
    syncMode(0);
    const previous = [...root.querySelectorAll(marks)];
    currentPassage = chapterModel(xhtml, path);
    renderPassage(root, currentPassage, false);
    if (previous.some(span => span.matches(marks))) throw Error("Previous chapter retains a read-along mark");
    return observed;
}
