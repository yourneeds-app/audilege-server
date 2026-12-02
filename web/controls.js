"use strict";
let followPassage=true,stopAtChapter=false,sleepTimer=null,speechEpoch=0;
let jumpBack=null;
function rememberJump(){recordAudioCheckpoint("jump");jumpBack={pub:publication,index:chapter,cue:cueIndex,time:within(),offset:pageOffset};}
function resetReadingTools(){
  jumpBack=null;followPassage=true;stopAtChapter=false;clearTimeout(sleepTimer);speechEpoch++;
  if("speechSynthesis" in window)speechSynthesis.cancel();
  window.CSS?.highlights?.delete("voice");
}
const toolsRow=el("div",null,"readerExtras");$("activeBook").prepend(toolsRow);
const paperHeading=el("h2",null,"paperHeading");$("chapterWrap").parentElement.after(paperHeading);
const paperToggle=action(tr("Steuerung"),togglePaper,"paperToggle");paperToggle.hidden=true;toolsRow.before(paperToggle);
function togglePaper(){
  if(publication&&readerMode!=="listen"){
    const quiet=$("reader").classList.toggle("focusPaper");
    paperToggle.hidden=!quiet;paperToggle.setAttribute("aria-expanded",String(!quiet));
  }
}
for(const id of ["pageWindow","text"])$(id).addEventListener("click",e=>{
  if(!getSelection()?.toString()&&Math.abs(e.clientX-innerWidth/2)<innerWidth*.17)togglePaper();
});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("reader").classList.contains("focusPaper")&&!document.querySelector("dialog[open]"))togglePaper();});
const aa=action("Aa",()=>{
  const box=sheet(tr("Leseeinstellungen"));
  for(const label of readingPrefs.querySelectorAll("label")){
    const original=label.querySelector("select"),copy=original.cloneNode(true);copy.value=original.value;
    copy.onchange=()=>{original.value=copy.value;original.dispatchEvent(new Event("change"));};
    box.append(labelControl(label.firstChild.textContent,copy));
  }
});aa.setAttribute("aria-label",tr("Leseeinstellungen"));
preference(readingPrefs,"emphasis",tr("Hervorhebung"),[["fill",tr("Hinterlegen")],["line",tr("Unterstreichen")]],"fill",v=>document.documentElement.dataset.emphasis=v);
preference(readingPrefs,"paper",uiLanguage==="de"?"Papierfarbe":"Page colour",[["auto","System"],["ivory","Sepia"],["white",uiLanguage==="de"?"Weiß":"White"],["night",uiLanguage==="de"?"Nacht":"Night"]],"auto",v=>document.documentElement.dataset.paper=v);
const returnToAudio=action(tr("Zur Hörstelle"),()=>{followPassage=true;activeSpans[0]?.scrollIntoView({block:"center"});returnToAudio.hidden=true;});returnToAudio.hidden=true;
const returnToReading=action(tr("Zur Lesestelle zurück"),()=>undoReaderJump().catch(hint));returnToReading.hidden=true;
const readerMenu=el("details");readerMenu.append(el("summary",tr("Werkzeuge")));
toolsRow.append(aa,returnToAudio,returnToReading,readerMenu);
const players=(data)=>api("web/player?media=all",data?"POST":"GET",data);
function readerControls(){
  paperToggle.hidden=true;
  returnToReading.hidden=!isPaged()||jumpBack?.pub!==publication;
  const textual=current&&["ebook","audilege"].includes(current.category);
  aa.hidden=!textual||readerMode==="listen";returnToAudio.hidden=readerMode!=="along"||followPassage;
  readerMenu.open=false;
  readerMenu.replaceChildren(el("summary",tr("Werkzeuge")));
  if(textual)readerMenu.append(action(tr("Im Buch suchen"),findInBook),action(tr("Markierungen und Notizen"),readerNotesSheet));
  readerMenu.append(action(tr("Lesezeichen"),bookmarkSheet));
  const undo=action(tr(isPaged()?"Zur Lesestelle zurück":"Rückgängig"),undoReaderJump);
  readerMenu.ontoggle=()=>{undo.hidden=jumpBack?.pub!==publication;};
  undo.hidden=!jumpBack;readerMenu.append(undo);
  if(!isPaged())readerMenu.append(action(tr("Sleep-Timer"),timerSheet));
  if(!isPaged())readerMenu.append(action(tr("Hörverlauf"),listeningHistorySheet));
  if(!isPaged()&&current.category==="podcast")readerMenu.append(action(tr("Intro dieser Sendung überspringen"),episodeIntroSheet));
  if(!isPaged()&&(navigator.mediaDevices?.selectAudioOutput||media.webkitShowPlaybackTargetPicker||media.remote))readerMenu.append(action(tr("Wiedergabegerät"),async()=>{
    if(navigator.mediaDevices?.selectAudioOutput&&media.setSinkId){const output=await navigator.mediaDevices.selectAudioOutput();await media.setSinkId(output.deviceId);recordAudioCheckpoint("output");}
    else if(media.webkitShowPlaybackTargetPicker)media.webkitShowPlaybackTargetPicker();else await media.remote.prompt();
  }));
  if(textual&&isPaged()&&"speechSynthesis" in window)readerMenu.append(action(tr("Text vorlesen"),speakPassage));
}
async function undoReaderJump(){
  if(jumpBack?.pub!==publication)return;
  const j=jumpBack,playing=!media.paused;
  jumpBack=null;
  await locate(j.index,j.offset,j.cue,false,j.time,playing);
  if(!isPaged()&&j.pub===publication)updateTransport();
}
$("undoAudioJump").onclick=()=>undoReaderJump().catch(hint);
function pauseFollowing(){if(readerMode==="along"&&publication){followPassage=false;returnToAudio.hidden=false;}}
$("text").addEventListener("wheel",pauseFollowing,{passive:true});$("text").addEventListener("touchmove",pauseFollowing,{passive:true});
document.addEventListener("keydown",e=>{if(["PageUp","PageDown","ArrowUp","ArrowDown"].includes(e.key)&&!document.querySelector("dialog[open]"))pauseFollowing();});
function timerSheet(){
  const box=sheet(tr("Sleep-Timer"));
  for(const [v,label] of [[0,tr("Aus")],[-1,tr("Kapitelende")],[10,"10 min"],[20,"20 min"],[30,"30 min"],[60,"60 min"]]){
    box.append(tool(label,()=>{clearTimeout(sleepTimer);stopAtChapter=v===-1;if(v>0)sleepTimer=setTimeout(()=>{recordAudioCheckpoint("timer");media.pause();},v*60000);studio.close();}));
  }
}
async function locate(index,offset,cue=-1,remember=true,time=0,play=false){
  if(remember)rememberJump();
  const pub=publication,b=current;setChapter(index);const model=await getPassage(pub,index,b);if(pub!==publication||index!==chapter)return;
  currentPassage=model;
  if(isPaged()){syncMode(offset);positionPage(offset);}
  else if(cues.length){setCue(cue>=0?Math.min(cue,cues.length-1):cueAtOffset(offset),time,play);}
  dirty=true;await queueProgress();
}
function findInBook(){
  const box=sheet(tr("Im Buch suchen")),q=input("search"),list=el("div",null,"studioRows");box.append(labelControl(tr("Suchbegriff"),q),tool(tr("Suchen"),async()=>{
    const term=q.value.trim().toLocaleLowerCase();list.replaceChildren();if(!term)return;
    const pub=publication,b=current;let count=0;
    for(let i=0;i<pub.sections.length&&count<100;i++){
      const m=await getPassage(pub,i,b);if(!studio.open||!list.isConnected||pub!==publication)return;
      const original=m?.content||"",text=original.toLocaleLowerCase();
      for(let off=text.indexOf(term);off!==-1&&count<100;off=text.indexOf(term,off+term.length)){
        const dest=off;count++;list.append(tool(pub.sections[i].name+" · "+original.slice(Math.max(0,off-25),off+term.length+48),async()=>{studio.close();await locate(i,dest);}));
      }
    }
    studioNote.textContent=count+" "+tr("Treffer");
  }),list);q.focus();
}
async function bookmarkSheet(){
  const state=await players(),box=sheet(tr("Lesezeichen")),file=publication.fileId;
  box.append(tool(tr("Stelle merken"),async()=>{
    const offset=isPaged()?pageOffset:(currentPassage?.anchors.get(cues[cueIndex]?.anchor)||0);
    const audio=!isPaged()&&cues.length>0;
    await players({kind:"bookmark",book:current.id,edition:file,chapter,offset,cue:audio?cueIndex:-1,
      cfi:cfiAt(offset),anchor:audio?cues[cueIndex]?.anchor:null,audio_ms:audio?Math.round((offsetOf(cueIndex)+within())*1000):null,
      label:currentPassage?.content.slice(offset,offset+90)||section().name});await bookmarkSheet();
  }));
  for(const m of state.marks.filter(m=>m.book===current.id&&!m.end_cfi)){
    const pick=tool(m.label,async()=>{
      studio.close();
      const pub=publication,b=current,model=await getPassage(pub,m.chapter,b);
      if(pub!==publication)return;
      const offset=(m.anchor?model?.anchors.get(m.anchor):null)??(m.cfi?fromCfi(model,m.cfi):null)??m.offset;
      const clips=pub.sections[m.chapter].cues;
      let cue=m.cue,time=0;
      if(m.audio_ms!=null&&clips.length){
        const position=m.audio_ms/1000,times=cueTimes(clips);
        cue=Math.max(0,times.slice(0,-1).findLastIndex(start=>start<=position));
        time=position-times[cue];
      }
      await locate(m.chapter,offset,cue,true,time);
    });pick.disabled=m.edition!==file;
    box.append(line(pick,tool(tr("Entfernen"),async()=>{await players({book:current.id,kind:"bookmark",remove:m.id});await bookmarkSheet();})));
  }
}
let queueRequest=0;
async function queuePage(change){
  const request=++queueRequest;
  await leaveReader();
  if(request!==queueRequest)return;
  show("queueView");
  const box=$("queueRows"),toggle=$("queueLayout");
  function queueLayout(grid){
    box.classList.toggle("queueGrid",grid);
    toggle.textContent=tr(grid?"Listenansicht":"Coveransicht");
  }
  queueLayout(localStorage.getItem("queue-layout")==="grid");
  toggle.onclick=()=>{
    const grid=!box.classList.contains("queueGrid");
    localStorage.setItem("queue-layout",grid?"grid":"list");queueLayout(grid);
  };
  box.setAttribute("aria-busy","true");
  try{
    const state=await players(change);
    if(request!==queueRequest||$("queueView").hidden)return;
    const rows=state.items.filter(i=>i.kind==="queue");
    queuePreview=rows.slice(0,4).map(i=>({id:i.book,title:i.title}));
    box.replaceChildren();
    for(const [index,item] of rows.entries()){
      const b=books.find(book=>book.id===item.book);
      const row=el("div",null,"upNextRow");
      const open=action(item.title,async()=>{if(!b)await refresh();const book=b||books.find(v=>v.id===item.book);if(book)await openReader(book,true);});
      if(b)open.prepend(cover(b));row.append(open);
      for(const [kind,label,disabled] of [["up","Nach oben",index===0],["down","Nach unten",index===rows.length-1],["last","Ans Ende",index===rows.length-1],["queue","Entfernen",false]]){
        const button=action(tr(label),()=>queuePage({kind,book:item.book,remove:kind==="queue"}));button.disabled=disabled;row.append(button);
      }
      row.draggable=true;
      row.ondragstart=e=>e.dataTransfer.setData("text/plain",String(item.book));
      row.ondragover=e=>e.preventDefault();
      row.ondrop=e=>{e.preventDefault();const book=Number(e.dataTransfer.getData("text/plain"));
        if(book!==item.book&&rows.some(r=>r.book===book))queuePage({book,kind:e.clientY<row.getBoundingClientRect().top+row.offsetHeight/2?"before":"after",relative:item.book}).catch(hint);};
      box.append(row);
    }
    if(!rows.length)box.append(el("p",tr("Die Warteschlange ist leer.")));
  }finally{if(request===queueRequest)box.removeAttribute("aria-busy");}
}
async function finishTitle(playNext){
  if(!publication||loading)return;
  const book=current,wasVisible=playerVisible(),wasAudio=!isPaged(),request=++readerRequest;
  dirty=true;
  queueProgress(true);
  // Release the player synchronously before queued pause/ended events can save another position.
  const saved=closeReader();
  await saved;
  if(request!==readerRequest||current)return;
  let next;
  if(wasAudio){
    try{
      const state=await players({kind:"queue",book:book.id,remove:true});
      const nextId=state.items.find(item=>item.kind==="queue")?.book;
      if(playNext)next=books.find(item=>item.id===nextId);
    }catch(error){hint(error);}
  }
  if(request!==readerRequest||current)return;
  const atPlayer=wasVisible&&playerVisible()&&detailBook?.id===book.id;
  if(next&&next.category!=="ebook"){
    await openReader(next,true,"listen",!atPlayer);
    if(current?.id===next.id)await media.play();
    return;
  }
  if(atPlayer){
    resetShelf();shelfPage="start";
    show("shelf",false);rememberRoute("shelf",null,null,true);
  }
  await refresh();
}
const queueNav=action(tr("Als Nächstes"),()=>queuePage());queueNav.id="upNextNav";$("miniQueue").onclick=()=>queuePage().catch(hint);queueNav.dataset.symbol="☷";queueNav.setAttribute("aria-label",tr("Als Nächstes"));queueNav.title=tr("Als Nächstes");$("statsNav").before(queueNav);
const options=$("reader").querySelector(".more div");
const enqueueButton=action(tr("Zu „Als Nächstes“ hinzufügen"),()=>queuePage({book:detailBook.id,kind:"queue"}));
const playedButton=action("",async()=>{
  const book=detailBook;
  playedButton.disabled=true;
  try{
    if(current?.id===book.id&&!book.played){
      await closeReader();
      if(detailBook===book&&!$("reader").hidden)displayBook(book,false);
    }
    await players({book:book.id,kind:"played",remove:Boolean(book.played)});
    await refresh();
    if(detailBook===book&&!$("reader").hidden){
      const updated=books.find(item=>item.id===book.id);
      if(updated)displayBook(updated,playerVisible(),false);
    }
  }catch(error){
    if(detailBook===book)configureBook(book);
    throw error;
  }
});
options.append(enqueueButton,playedButton);
function speakPassage(){
  const box=sheet(tr("Text vorlesen"));
  if(!currentPassage){box.append(el("p",tr("Kein lesbarer Abschnitt verfügbar.")));return;}
  const start=tool(tr("Ab dieser Stelle vorlesen"),()=>{studio.close();speechEpoch++;speechSynthesis.cancel();const epoch=speechEpoch,model=currentPassage;
    const lang=publication.language||document.documentElement.lang;
    const remaining=model.content.slice(pageOffset),base=pageOffset;
    const sentences=globalThis.Intl?.Segmenter?[...new Intl.Segmenter(lang,{granularity:"sentence"}).segment(remaining)].map(s=>[s.index,s.segment]):[[0,remaining]];
    function utter(i){
      if(epoch!==speechEpoch||model!==currentPassage||!sentences[i])return;
      const [at,text]=sentences[i],u=new SpeechSynthesisUtterance(text);u.lang=lang;
      let marked=null;
      function mark(pos,len){
        const end=Math.min(model.content.length,pos+len);
        if(marked?.[0]===pos&&marked?.[1]===end)return;
        marked=[pos,end];
        positionPage(pos);
        if(!window.CSS?.highlights)return;
        const range=makePassageRange(pageRuns,pos,end);
        if(range)CSS.highlights.set("voice",new Highlight(range));
      }
      u.onstart=()=>{finishReadSession();startReadSession("tts");mark(base+at,text.length);};
      u.onboundary=e=>{
        if(epoch!==speechEpoch||e.name!=="word")return;
        const unit=$("mode").value;
        if(unit==="word")mark(base+at+e.charIndex,e.charLength||text.slice(e.charIndex).match(/^\S+/)?.[0].length||1);
        if(unit==="phrase"){
          const [from,to]=audilegePhraseBounds(text,0,text.length,e.charIndex);
          mark(base+at+from,to-from);
        }
      };
      u.onend=()=>{if(epoch!==speechEpoch)return;dirty=true;queueProgress();if(i+1<sentences.length)utter(i+1);else{window.CSS?.highlights?.delete("voice");finishReadSession();startReadSession("read");}};
      speechSynthesis.speak(u);
    }utter(0);
  });
  box.append(line(start,tool(tr("Stoppen"),()=>{speechEpoch++;speechSynthesis.cancel();window.CSS?.highlights?.delete("voice");finishReadSession();startReadSession("read");studio.close();})));
}
