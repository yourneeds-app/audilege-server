"use strict";
function openReaderDictionary(word, onClose) {
  const en = uiLanguage === "en";
  const dialog = el("dialog");
  const heading = el("h2", word);
  heading.id = "dictionary-word";
  dialog.setAttribute("aria-labelledby", heading.id);
  const label = el("label", en ? "Dictionary" : "Wörterbuch");
  const language = el("select");
  for (const [id, title] of [["de-de", en ? "German definitions" : "Deutsche Bedeutungen"], ["en-de", "English → Deutsch"], ["de-en", "Deutsch → English"]]) {
    const option = el("option", title);
    option.value = id;
    language.append(option);
  }
  language.value = localStorage.getItem("reader.dictionary") || "de-de";
  if (!language.value) language.value = "de-de";
  label.append(language);
  const result = el("section");
  result.setAttribute("aria-live","polite");
  const credit = el("a", "Wiktionary · Kaikki · wty · CC BY-SA 4.0");
  credit.href = "dictionary-notices.txt";
  credit.target = "_blank";
  credit.rel = "noopener";
  const close = el("button", en ? "Back to book" : "Zurück zum Buch");
  close.onclick = () => dialog.close();
  dialog.append(heading, label, result, credit, el("p"), close);
  document.body.append(dialog);
  dialog.addEventListener("close", () => { dialog.remove(); onClose?.(); }, {once:true});
  dialog.showModal();
  let request = 0;
  async function search() {
    const revision = ++request;
    localStorage.setItem("reader.dictionary", language.value);
    result.textContent = en ? "Looking up…" : "Wird nachgeschlagen …";
    try {
      const {entries} = await api("web/dictionary?" + new URLSearchParams({language: language.value, word}));
      if (revision !== request || !dialog.open) return;
      result.replaceChildren();
      for (const entry of entries) {
        result.append(el("h3",entry.head));
        const list = el("ol");
        entry.senses.forEach(sense => list.append(el("li",sense)));
        result.append(list);
      }
      if (!entries.length) result.textContent = en ? "No entry in this dictionary." : "Kein Eintrag in diesem Wörterbuch.";
    } catch {
      if (revision === request) result.textContent = en ? "Dictionary unavailable." : "Wörterbuch nicht verfügbar.";
    }
  }
  language.onchange = search;
  search();
}
