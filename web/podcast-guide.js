"use strict";
Object.assign(strings, {
  "Kapitel und Transkript":"Chapters and transcript",
  "Transkript durchsuchen":"Search transcript","Weitere Abschnitte":"More passages",
  "Episodendaten werden geladen …":"Loading episode details …","Erneut laden":"Try again",
  "Keine passenden Abschnitte.":"No matching passages."
});

let guideBook = null, guideData = null, guideRequest = 0;
const guidePanel = $("podcastGuide"), guideBody = guidePanel.querySelector(".episodeGuideBody");

function showPodcastGuide(book) {
  guidePanel.hidden = !book;
  if (guideBook === book) return;
  guideRequest++;
  guideBook = book;
  guideData = null;
  guidePanel.open = false;
  guidePanel.querySelector("summary").textContent = tr("Kapitel und Transkript");
  guideBody.replaceChildren();
}

async function seekEpisode(seconds, bookId=guideBook) {
  if (!publication || current?.id !== bookId || !Number.isFinite(seconds)) return;
  for (let index = 0; index < publication.sections.length; index++) {
    const duration = partDuration(publication.sections[index]);
    if (seconds < duration) {
      const playing=!media.paused;
      if (chapter !== index) {rememberJump();if(!await setChapter(index))return;}
      if (current?.id!==bookId) return;
      seekChapter(seconds);
      if(playing&&media.paused)await media.play();
      return;
    }
    seconds -= duration;
  }
}

function guideRow(row) {
  if (row.start == null) return el("p",row.text);
  const action = el("button",clock(row.start) + " · " + row.text);
  action.type = "button";
  action.onclick = () => seekEpisode(row.start).catch(hint);
  return action;
}

function renderPodcastGuide(data) {
  guideBody.replaceChildren();
  if (data.chapters.length) {
    const chapters = el("div",null,"episodeGuideRows");
    chapters.append(...data.chapters.map(guideRow));
    guideBody.append(el("h3",tr("Kapitel")),chapters);
  }
  if (!data.transcript.length) return;
  const label = el("label",tr("Transkript durchsuchen")), search = el("input");
  search.type = "search";
  label.append(search);
  const rows = el("div",null,"episodeGuideRows"), more = el("button",tr("Weitere Abschnitte"));
  rows.lang = data.language || "";
  let limit = 80;
  function filter() {
    const query = search.value.trim().toLocaleLowerCase();
    const matches = data.transcript.filter(row => row.text.toLocaleLowerCase().includes(query));
    rows.replaceChildren(...matches.slice(0,limit).map(guideRow));
    if (!matches.length) rows.append(el("p",tr("Keine passenden Abschnitte.")));
    more.hidden = limit >= matches.length;
  }
  search.oninput = () => {limit = 80;filter();};
  more.onclick = () => {limit += 80;filter();};
  guideBody.append(label,rows,more);
  filter();
}

async function loadPodcastGuide() {
  if (!guideBook || !guidePanel.open || guideData) return;
  const request = ++guideRequest;
  guideBody.replaceChildren(el("p",tr("Episodendaten werden geladen …")));
  try {
    const data = await api("api/v1/books/"+guideBook+"/podcast-guide");
    if (request !== guideRequest) return;
    guideData = data;
    renderPodcastGuide(data);
  } catch (error) {
    if (request !== guideRequest) return;
    const retry = el("button",tr("Erneut laden"));
    retry.onclick = loadPodcastGuide;
    guideBody.replaceChildren(el("p",error.message),retry);
  }
}
guidePanel.addEventListener("toggle",loadPodcastGuide);
