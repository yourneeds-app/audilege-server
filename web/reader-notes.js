"use strict";
const readerNotes = new WeakMap();
const noteRequests = new WeakMap();
function notesUrl(book,pub) { return "api/v1/books/"+book.id+"/bookmarks?fileId="+pub.fileId; }
async function loadReaderNotes(book,pub,changes) {
  const request=api(notesUrl(book,pub),changes?"POST":"GET",changes);
  noteRequests.set(pub,request);
  try {
    const result=await request;
    if(noteRequests.get(pub)===request)readerNotes.set(pub,result.marks.filter(m=>m.end_cfi&&m.quote));
    if(publication===pub)paintReaderNotes();
    return readerNotes.get(pub)||[];
  } finally { if(noteRequests.get(pub)===request)noteRequests.delete(pub); }
}
function paintReaderNotes() {
  if(!globalThis.CSS?.highlights||!globalThis.Highlight||!publication||!currentPassage)return;
  const marks=readerNotes.get(publication);
  if(!marks){
    CSS.highlights.delete("audilege-note");
    if(!noteRequests.has(publication))loadReaderNotes(current,publication).catch(hint);
    return;
  }
  const group=new Highlight(),runs=isPaged()?pageRuns:spokenPassage?.runs;
  if(runs?.length)for(const m of marks){
    if(m.chapter!==chapter)continue;
    const from=fromCfi(currentPassage,m.cfi),to=fromCfi(currentPassage,m.end_cfi);
    if(from==null||to==null||to<=from)continue;
    const range=makePassageRange(runs,from,to);
    if(range && range.toString()===m.quote)group.add(range);
  }
  CSS.highlights.set("audilege-note",group);
}
function selectedReaderPassage() {
  if(!publication||!currentPassage||readerMode==="listen"||!playerVisible())return null;
  const selection=getSelection();
  if(!selection?.rangeCount||selection.isCollapsed)return null;
  const range=selection.getRangeAt(0),runs=isPaged()?pageRuns:spokenPassage?.runs;
  const start=runs?.find(r=>r.node===range.startContainer),end=runs?.find(r=>r.node===range.endContainer);
  if(!start||!end)return null;
  const quote=range.toString();
  if(!quote.trim()||quote.length>4000)return null;
  const from=start.start+range.startOffset,to=end.start+range.endOffset;
  const cue=cues.length?cueAtOffset(from):-1;
  return {chapter,offset:from,cfi:cfiAt(from),end_cfi:cfiAt(to),quote,label:quote.slice(0,200),note:"",
    anchor:cue>=0?cues[cue].anchor:null,audio_ms:cue>=0?Math.round(offsetOf(cue)*1000):null,cue};
}
function noteKey() {
  // randomUUID is unavailable on an ordinary HTTP LAN address.
  const bytes=crypto.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
  const h=Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
  return [h.slice(0,8),h.slice(8,12),h.slice(12,16),h.slice(16,20),h.slice(20)].join("-");
}
const textActions=action(tr("Textauswahl"),()=>{if(currentSelection)showPassageActions(currentSelection);});
let currentSelection=null;
textActions.className="selectionActions";textActions.hidden=true;
textActions.onpointerdown=e=>e.preventDefault();
document.body.append(textActions);
document.addEventListener("selectionchange",()=>{
  if(document.querySelector("dialog[open]"))return;
  currentSelection=selectedReaderPassage();
  textActions.hidden=!currentSelection;
});
function showPassageActions(mark){
  const pub=publication,book=current,mode=readerMode;
  if(!pub||!mark)return;
  const wasPlaying=!media.paused;
  if(wasPlaying)media.pause();
  let resume=wasPlaying;
  function resumeHere(){if(resume&&pub===publication&&mode===readerMode){resume=false;media.play().catch(hint);}}
  const box=sheet(tr("Textauswahl"));
  getSelection()?.removeAllRanges();currentSelection=null;textActions.hidden=true;
  const close=()=>{if(!studio.open)resumeHere();};
  studio.addEventListener("close",close,{once:true});
  box.append(el("blockquote",mark.quote));
  if(!/\s/u.test(mark.quote.trim()))box.append(tool(tr("Nachschlagen"),()=>{
    studio.removeEventListener("close",close);studio.close();
    openReaderDictionary(mark.quote.trim(),resumeHere);
  }));
  async function save(note){
    await loadReaderNotes(book,pub,{add:[{...mark,key:noteKey(),note}],remove:[]});studio.close();
  }
  box.append(tool(tr("Markieren"),()=>save("")));
  const note=el("textarea");note.maxLength=4000;
  const edit=el("details");edit.append(el("summary",tr("Notiz")),labelControl(tr("Notiz"),note),tool(tr("Speichern"),()=>save(note.value.trim())));
  box.append(edit);
  if(mark.anchor)box.append(tool(tr("Ab hier hören"),async()=>{
    resume=false;studio.close();
    if(readerMode==="read")await changeMode("along");
    if(publication===pub)await locate(mark.chapter,mark.offset,mark.cue,true,0,true);
  }));
}
async function readerNotesSheet(){
  const pub=publication,book=current,box=sheet(tr("Markierungen und Notizen"));
  const marks=await loadReaderNotes(book,pub);
  if(pub!==publication||!studio.open||studioTitle.textContent!==tr("Markierungen und Notizen"))return;
  box.replaceChildren();
  if(!marks.length){box.append(el("p",tr("Hier erscheinen deine markierten Textstellen.")));return;}
  box.append(tool(tr("Notizen exportieren"),()=>{
    const ordered=marks.slice().sort((a,b)=>a.chapter-b.chapter||a.offset-b.offset);
    const plain=[book.title,...ordered.map(m=>[pub.sections[m.chapter]?.name,m.quote,m.note].filter(Boolean).join("\n"))].join("\n\n");
    const url=URL.createObjectURL(new Blob([plain],{type:"text/plain;charset=utf-8"}));
    const link=el("a");link.href=url;link.download=book.title+".txt";link.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
  }));
  for(const m of marks){
    const row=el("section");box.append(row);
    row.append(el("strong",pub.sections[m.chapter]?.name),el("blockquote",m.quote));
    if(m.note)row.append(el("p",m.note));
    async function jump(hear){
      studio.close();
      const target=await getPassage(pub,m.chapter,book);
      if(pub!==publication||!target)return;
      if(readerMode!==(hear?"along":"read"))await changeMode(hear?"along":"read");
      if(pub!==publication)return;
      const offset=fromCfi(target,m.cfi)??m.offset,clips=pub.sections[m.chapter].cues;
      const fragment=m.anchor?.split("#").at(-1);
      const cue=fragment?clips.findIndex(c=>c.anchor?.split("#").at(-1)===fragment):-1;
      await locate(m.chapter,offset,cue,true,0,hear);
    }
    row.append(tool(tr("Hier lesen"),()=>jump(false)));
    if(m.anchor&&pub.sections[m.chapter]?.cues.length)row.append(tool(tr("Ab hier hören"),()=>jump(true)));
    const edit=el("details"),note=el("textarea");note.maxLength=4000;note.value=m.note||"";
    edit.append(el("summary",tr("Notiz bearbeiten")),labelControl(tr("Notiz"),note),tool(tr("Speichern"),async()=>{
      await loadReaderNotes(book,pub,{add:[{...m,note:note.value.trim()}],remove:[]});await readerNotesSheet();
    }));
    row.append(edit,tool(tr("Entfernen"),async()=>{
      await loadReaderNotes(book,pub,{add:[],remove:[m.key]});await readerNotesSheet();
    }));
  }
}
