"use strict";
// Browser preferences and checkpoints are private to this server mount and signed-in profile.
function listeningKey(kind) {
  const show = current.podcast?.subscriptionId ?? current.podcast?.key ?? current.podcast?.show;
  const id = kind === "preferences" && current.category === "podcast" && show
    ? "show-" + show : "edition-" + publication.fileId;
  return "audilege-listening:" + JSON.stringify([new URL(".", document.baseURI).pathname, account.name, kind, id]);
}
function readListening(kind, fallback) {
  try { return JSON.parse(localStorage.getItem(listeningKey(kind))) ?? fallback; }
  catch { return fallback; }
}
function saveListening(kind, value) {
  try { localStorage.setItem(listeningKey(kind), JSON.stringify(value)); }
  catch { message(tr("Die Wiedergabeeinstellungen konnten nicht gespeichert werden.")); }
}
function setListeningOption(key, value) {
  saveListening("preferences", {...readListening("preferences", {}), [key]:value});
}
function activateListeningOptions() {
  const rate = Number(readListening("preferences", {}).rate) || 1;
  const select = $("audioSpeed");
  select.title = tr(current.category === "podcast" ? "Tempo für diese Sendung" : "Tempo für dieses Buch");
  select.setAttribute("aria-label", select.title);
  select.value = String(rate);
  if (!select.value) select.value = "1";
  media.defaultPlaybackRate = media.playbackRate = Number(select.value);
}
let freshEpisode=null;
function prepareEpisodeIntro(row) {
  freshEpisode = current.category === "podcast" && chapter === 0 && !row.narration.updatedAt &&
    !row.text.updatedAt && !row.percentage ? publication : null;
}
media.addEventListener("play", () => {
  if(!freshEpisode || freshEpisode!==publication || isPaged())return;
  freshEpisode=null;
  if(chapter!==0 || cueIndex!==0 || !cues.length || within()>.2)return;
  const seconds = Number(readListening("preferences", {}).intro);
  if (seconds > 0 && seconds < partDuration(section())) {
    let remaining = seconds;
    for (const [index, cue] of cues.entries()) {
      if (remaining < cue.end - cue.begin) { setCue(index, remaining, true); break; }
      remaining -= cue.end - cue.begin;
    }
  }
});
function episodeIntroSheet() {
  const box = sheet(tr("Intro dieser Sendung überspringen"));
  const select = choices(Array.from({length:37}, (_, i) => [String(i * 5), i ? i * 5 + " s" : tr("Aus")]),
    String(readListening("preferences", {}).intro || 0));
  select.onchange = () => setListeningOption("intro", Number(select.value));
  box.append(labelControl(current.podcast?.show || tr("Sendung"), select));
}
function recordAudioCheckpoint(reason) {
  if (!publication || !current || isPaged() || loading || !cues[cueIndex]) return;
  const previous = readListening("history", []), last = previous[0];
  const point = {chapter, cue:cueIndex, time:within(), at:Date.now(), reason};
  point.elapsed=offsetOf(cueIndex)+point.time;
  if (last && last.chapter === chapter && last.cue === cueIndex && last.reason === reason && Math.abs(last.time-point.time) < 1) return;
  saveListening("history", [point, ...previous.slice(0,39)]);
}
function listeningHistorySheet() {
  const box = sheet(tr("Hörverlauf"));
  const pub=publication,book=current;
  const points = readListening("history", []).filter(p => p.cue>=0 && p.cue<pub.sections[p.chapter]?.cueCount);
  if (!points.length) box.append(el("p", tr("Hier erscheinen frühere Sprünge und Schlaftimerpositionen.")));
  const date = new Intl.DateTimeFormat(uiLanguage, {dateStyle:"short", timeStyle:"short"});
  for (const p of points) {
    const section = pub.sections[p.chapter];
    const reason = {jump:"Vor dem Sprung", timer:"Sleep-Timer", output:"Wiedergabegerät"}[p.reason];
    const button = tool(p.elapsed==null?section.name:section.name + " · " + clock(p.elapsed), async () => {
      studio.close();
      await locate(p.chapter, 0, p.cue, true, p.time, !media.paused);
    });
    box.append(line(button, el("small", tr(reason) + " · " + date.format(p.at))));
    if(p.elapsed==null)chapterData(pub,p.chapter,book).then(data=>{
      if(button.isConnected)button.textContent=section.name+" · "+clock(cueTimes(data.cues)[p.cue]+p.time);
    }).catch(()=>{});
  }
}
const sentenceGroupsBySection = new WeakMap();
function keepAudioTail(cue,next) {
  const tail = media.duration - cue.end;
  if (next?.path === cue.path || !(tail >= .25 && tail <= 15) || media.ended) return false;
  return section().finalAudioCues.includes(cueIndex);
}
function resumeSentenceCue(part, index) {
  let groups = sentenceGroupsBySection.get(part);
  if (!groups) {
    groups = new Map();
    let offset=0;
    const anchors=[],text=[];
    for (const [value,anchor,sentence] of part.tokens || []) {
      if (sentence) {
        if (anchor) groups.set(anchor, sentence);
        groups.set(sentence, sentence);
      } else if (anchor && value.trim()) anchors.push([anchor,offset + value.search(/\S/)]);
      text.push(value);
      offset+=value.length;
    }
    if (anchors.length && globalThis.Intl?.Segmenter) {
      const locale = publication.language || document.documentElement.lang;
      let segmenter;
      try { segmenter=new Intl.Segmenter(locale || undefined,{granularity:"sentence"}); }
      catch { segmenter=new Intl.Segmenter(undefined,{granularity:"sentence"}); }
      let i=0;
      for (const segment of segmenter.segment(text.join(""))) {
        const end=segment.index+segment.segment.length;
        while(i<anchors.length && anchors[i][1]<end) {
          const [anchor]=anchors[i++];
          if(!groups.has(anchor))groups.set(anchor,"text:" + segment.index);
        }
      }
    }
    sentenceGroupsBySection.set(part, groups);
  }
  const group = groups.get(part.cues[index]?.anchor);
  if (!group) return null;
  while (index > 0 && groups.get(part.cues[index-1].anchor) === group) index--;
  return index;
}

let systemMetadataKey = "", systemPositionKey = "";
function systemTransport() {
  if (!("mediaSession" in navigator)) return;
  const session = navigator.mediaSession;
  const active = !isPaged() && current && publication && cues.length;
  const identity = active ? JSON.stringify([current.id,current.title,current.coverRevision,chapter,section().name]) : "";
  if (identity !== systemMetadataKey) {
    systemMetadataKey = identity;
    systemPositionKey = "";
    if (active && typeof MediaMetadata === "function") {
      const art = listeningArtworkUrl(current, "audio");
      session.metadata = new MediaMetadata({title:current.title, album:section().name,
        artist:current.podcast?.show || creditedAuthors(current).join(", "),
        artwork:art ? [{src:new URL(art, document.baseURI).href}] : []});
    } else session.metadata = null;
  }
  session.playbackState = active ? (media.paused?"paused":"playing") : "none";
  if (!session.setPositionState) return;
  if (!active) {
    if (systemPositionKey !== "idle") { session.setPositionState(); systemPositionKey = "idle"; }
    return;
  }
  const duration = partDuration(section()), rate = media.playbackRate;
  const position = Math.min(duration, offsetOf(cueIndex) + within());
  const stamp = [duration,Math.floor(position),rate,media.paused].join("/");
  if (Number.isFinite(duration) && duration > 0 && Number.isFinite(position) && systemPositionKey !== stamp) {
    session.setPositionState({duration, position:Math.max(0,position), playbackRate:rate});
    systemPositionKey = stamp;
  }
}
function systemChapter(step) {
  for (let i=chapter+step; i>=0 && i<publication.sections.length; i+=step) {
    if (publication.sections[i].cueCount) { $("chapter").value=String(i); $("chapter").onchange(); return; }
  }
}
if ("mediaSession" in navigator) {
  const handlers = {play:()=>media.play().catch(hint), pause:()=>media.pause(),
    seekbackward:e=>skipAudio(-(e.seekOffset || Number(prefs.back) || 15)),
    seekforward:e=>skipAudio(e.seekOffset || Number(prefs.forward) || 15),
    seekto:e=>seekChapter(e.seekTime), previoustrack:()=>systemChapter(-1), nexttrack:()=>systemChapter(1)};
  for (const [name,fn] of Object.entries(handlers)) {
    try { navigator.mediaSession.setActionHandler(name, e=>{if(publication && !isPaged() && !loading) fn(e);}); }
    catch { /* Optional action on this browser. */ }
  }
  for (const event of ["play","pause","seeked","timeupdate","loadedmetadata","ratechange","emptied"]) media.addEventListener(event,systemTransport);
}
media.remote?.addEventListener("connect",()=>recordAudioCheckpoint("output"));
media.remote?.addEventListener("disconnect",()=>recordAudioCheckpoint("output"));

const speedOptions=[.75,.9,1,1.1,1.2,1.25,1.3,1.4,1.5,1.75,2];
$("audioSpeed").replaceChildren(...speedOptions.map(rate=>
  new Option(rate.toLocaleString(uiLanguage)+"×",String(rate),rate===1,rate===1)));
