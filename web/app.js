"use strict";
const $ = id => document.getElementById(id);
const categories = {audilege:"Audilege",ebook:"E-Books",audio:tr("Hörbücher"),podcast:"Podcasts"};
const media = $("audio");
let books=[], subscriptions=[], queuePreview=[], category="", current=null, detailBook=null, publication=null, position=null, chapter=0, cues=[], cueIndex=-1;
let convertBook=null, absData=null, timer=null, saveQueue=Promise.resolve(), activeSpans=[];
let loadedAudio="",loadedChapter=-1, loading=false, generation=0, dirty=false, pendingSeek=null, segmentStart=null;
let lastAudioTime=0,audioTimeout=null,reloadAudio=false,chapterStopped=false,segmentMoved=false;
let anchorNodes=new Map(),sentenceNodes=new Map(),frame=0;
let account=null, sources={}, readerMode="read",shelfRevision="",readerRequest=0;
const audioTypes=".mp3,.m4b,.m4a,.ogg,.wav,.flac";
function el(tag,text,cls){const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;}
function message(s){$("message").textContent=s;}
function hint(e){message(e.message);}
async function api(path,method="GET",data){
  const options={method};
  if(path==="web/login"||path==="web/logout"){
    data={...data,cookiePath:new URL(".",document.baseURI).pathname};
  }
  if(data!==undefined){options.headers={"Content-Type":"application/json"};options.body=JSON.stringify(data);}
  const r=await fetch(path,options);
  const v=await r.json();
  if(!r.ok)throw new Error(tr(v.error)||tr("Anfrage fehlgeschlagen."));
  return v;
}
function show(id, remember=true){for(const k of ["shelf","reader","statistics","users","profileView","settingsView","queueView"])$(k).hidden=k!==id;
  updateSearchVisibility();
  if(!$("backdrop").hidden){
    setDrawer(false);
    $("mainPage").focus({preventScroll:true});
  }
  for(const [k,v] of [["libraryNav",id==="shelf"||id==="reader"],["upNextNav",id==="queueView"],["statsNav",id==="statistics"],["usersNav",id==="users"]]){
    if(v)$(k).setAttribute("aria-current","page");else $(k).removeAttribute("aria-current");
  }
  message("");updateMiniPlayer();
  if(remember&&id!=="reader") rememberRoute(id);
}
async function home(reuse=false){
  await leaveReader();show("shelf");
  if(reuse)renderShelf();else await refresh();
}
let refreshSequence=0, lastShelfData="", personalRevision=0, checkingShelf=false;
async function refresh(initial=false,background=false){
  const sequence=++refreshSequence;
  const preview=initial&&shelfPage==="start";
  const result=await api("web/library"+(preview?"?view=start":""));
  if(sequence!==refreshSequence)return;
  personalRevision=result.personal||0;
  books=result.books;subscriptions=result.subscriptions;queuePreview=result.queuePreview||[];shelfRevision=JSON.stringify(result.revision);
  account=result.account;sources=result.sources||{};$("accountName").textContent=account.name;$("usersNav").hidden=!account.is_admin;
  libraryLinks=result.links||[];$("versionNav").textContent="Audilege Server "+result.version;
  const shelfData=JSON.stringify([books,subscriptions,libraryLinks,queuePreview]);
  if(!background||lastShelfData!==shelfData){renderShelf();updateMiniPlayer();}
  lastShelfData=shelfData;
  const jobs=$("jobs");jobs.replaceChildren();
  const pending=result.jobs.filter(j=>j.state!=="done");
  if(pending.length)jobs.append(el("h2",tr("Aufträge")));
  for(const j of pending){
    const row=el("div",null,"panel jobRow");
    row.append(el("span",j.title+" · "+({waiting:tr("In Warteschlange"),running:j.note||tr("Abgleich wird gestartet"),failed:j.note}[j.state])));
    appendJobProgress(row,j);
    const times=jobTimes(j);if(times)row.append(el("small",times));
    if(j.state==="failed"){
      const retry=el("button",tr("Erneut versuchen"));
      retry.onclick=async()=>{retry.disabled=true;try{await api("web/jobs/"+j.id+"/retry","POST",{});await refresh();}catch(e){hint(e);retry.disabled=false;}};
      row.append(retry);
    }
    jobs.append(row);
  }
  clearTimeout(timer);if(pending.some(j=>["running","waiting"].includes(j.state)))timer=setTimeout(()=>{if(!$("shelf").hidden)refresh(false,true).catch(hint);},3500);
  if(preview)requestAnimationFrame(()=>{if(sequence===refreshSequence)refresh().catch(hint);});
}
function filteredEditions(list,group=true){
  const matching=list.filter(matchesShelfStatus);
  return group?groupEditions(matching):matching;
}
function groupEditions(list){
  const byId=new Map(list.map(b=>[b.id,b]));
  return list.flatMap(book=>{
    const other=byId.get(book.companionId);
    if(book.category==="audio"&&other?.category==="ebook")return [];
    if(book.category==="ebook"&&other?.category==="audio"){
        const active=[book,other].filter(unfinishedActivityOrPosition).sort((a,b)=>(b.updatedAt||"").localeCompare(a.updatedAt||""))[0];
        return [{...book,primaryEdition:active||book,shelfArtwork:active?.cover?active:!book.cover&&other.cover?other:book,
          editionLabel:active&&editionFinished(other===active?book:other)?
            tr(active===other?"Gelesen · Hören":"Gehört · Lesen"):"",
          shelfFinished:!active&&(editionFinished(book)||editionFinished(other)),
          shelfProgress:active?.readingProgress??Math.max(book.readingProgress||0,other.readingProgress||0)}];
    }
    return [book];
  });
}
function inLibraryCategory(book,key){
  return book.category===key || (book.category==="audilege" && (key==="ebook" || key==="audio"));
}
function availableShelfCategories(){
  return Object.keys(categories).filter(key=>books.some(book=>inLibraryCategory(book,key)) || (key==="podcast" && subscriptions.length));
}
function audilegeShelfMode(book){
  if(book.category!=="audilege"||shelfPage!=="library"||discovering||$("bookSearch").value.trim())return null;
  return {audio:"listen",ebook:"read",audilege:"along"}[category]||null;
}
function editionFinished(book){return book.played||book.readingProgress>=100;}
function unfinishedActivityOrPosition(book){return !editionFinished(book)&&book.readingProgress>0;}
function unfinishedActivity(book){
  return Boolean(book.updatedAt) && !book.played && book.readingProgress>0 && book.readingProgress<100;
}
function matchesShelfStatus(book){
  const status=$("shelfStatus").value;
  const finished=book.shelfFinished??editionFinished(book);
  return status==="finished"?finished:status==="started"?!finished&&(book.shelfProgress??book.readingProgress)>0:true;
}
function renderShelf(){
  if(renderCollection())return;
  const term=$("bookSearch").value.trim().toLocaleLowerCase();
  const groups=availableShelfCategories();
  if(category&&!groups.includes(category))category="";
  const matching=books.filter(b=>[b.title,...b.authors.map(a=>a.name),b.metadata?.tags,b.metadata?.series,b.podcast?.show,b.podcast?.creator].join(" ").toLocaleLowerCase().includes(term));
  const visible=filteredEditions(category?matching.filter(b=>inLibraryCategory(b,category)):matching,!category);
  visible.sort(compareBooks);
  renderSidebarCategories(groups);
  renderResume(!term&&!category&&!discovering&&!$("shelfStatus").value);
  $("shelfTitle").textContent=categories[category]||(discovering?tr("Entdecken"):tr("Bibliothek"));
  $("folderBack").hidden=!category&&!discovering;
  const filters=$("categories");filters.replaceChildren();
  if(groups.length>1)for(const k of ["",...groups]){
    const button=el("button",categories[k]||tr("Alle"));button.setAttribute("aria-pressed",String(k===category));
    button.onclick=()=>{category=k;podcastFilter="";allEpisodes=false;renderShelf();rememberRoute("shelf");};filters.append(button);
  }
  const shelf=$("books");shelf.replaceChildren();
  if(!groups.length){
    shelf.append(el("p",tr("Deine Bibliothek ist leer. Füge ein EPUB, ein Hörbuch oder eine Podcastfolge hinzu."),"empty"));
    return;
  }
  const status=$("shelfStatus");
  if(status.value&&!visible.length){
    const empty=el("div",null,"empty");
    empty.append(el("p",tr("Keine passenden Titel gefunden.")),action(tr("Statusfilter zurücksetzen"),()=>{
      status.value="";renderShelf();rememberRoute("shelf",null,null,true);status.focus({preventScroll:true});
    }));
    shelf.append(empty);return;
  }
  if(category==="podcast"){podcastShelf(shelf,visible,term);return;}
  if(discovering&&!category){
    const grid=el("div",null,"grid");
    for(const b of visible.filter(b=>b.category!=="podcast"))grid.append(bookTile(b));
    if(grid.childElementCount)shelf.append(grid);
    if(groups.includes("podcast"))podcastOverview(shelf,term);
    if(!shelf.children.length)shelf.append(el("p",tr("Keine passenden Titel gefunden."),"empty"));
    return;
  }
  for(const k of groups.filter(k=>!category||k===category)){
    if(k==="podcast"){podcastOverview(shelf,term);continue;}
    const titles=category?visible:visible.filter(b=>b.category===k);
    if(!titles.length)continue;
    if(!category)shelf.append(el("h2",categories[k]));
    const grid=el("div",null,"grid");shelf.append(grid);
    appendBookPage(grid,titles);
  }
  if(!shelf.children.length)shelf.append(el("p",tr("Keine passenden Titel gefunden."),"empty"));
}
function completedArtwork(book){
  const artwork=el("span",null,"shelfArtwork");
  artwork.append(cover(book.shelfArtwork||book,audilegeShelfMode(book)==="listen"?"audio":""));
  if(book.shelfFinished??editionFinished(book)){
    const check=el("span","✓","shelfCompleted");
    check.setAttribute("role","img");check.setAttribute("aria-label",tr(book.category==="podcast"?"Gehört":"Abgeschlossen"));
    artwork.append(check);
  }
  return artwork;
}
function bookTile(book){
  const tile=el("article",null,"book");
  const button=action("",()=>openReader(book.primaryEdition||book),"bookOpen");
  button.dataset.shelfId=book.id;
  button.append(completedArtwork(book),el("strong",book.title));
  tile.append(button);
  appendAuthorLinks(tile,book);
  if($("showSeries").checked&&book.metadata?.series){
    const volume=String(book.metadata.volume??"").trim();
    const label=[book.metadata.series,volume&&tr("Band")+" "+volume].filter(Boolean).join(" · ");
    tile.append(facetLink("series",book.metadata.series,label));
  }
  if(!$("shelfSort").hidden&&["location","locationDesc"].includes($("shelfSort").value)){
    const location=el("small",storageLabel(book),"shelfLocation");
    location.title=location.textContent;tile.append(location);
  }
  const progress=book.shelfProgress??book.readingProgress;
  if(progress>0&&!(book.shelfFinished??editionFinished(book)))tile.append(el("small",(book.editionLabel?book.editionLabel+" · ":"")+Math.round(progress)+" %"));
  return tile;
}
$("bookSearch").oninput=renderShelf;
async function checkShelf(){
  if(!account||document.hidden||$("shelf").hidden||document.querySelector("dialog[open]")||checkingShelf)return;
  checkingShelf=true;
  const sequence=refreshSequence;
  try{
    const delta=await api("web/library/revision?after="+personalRevision);
    if(sequence!==refreshSequence||$("shelf").hidden||!account)return;
    if(delta.reload||JSON.stringify(delta.revision)!==shelfRevision)return await refresh(false,true);
    if(delta.personal===personalRevision)return;
    const changes=new Map(delta.changes.map(b=>[b.id,b]));
    const position=captureShelfPosition();
    for(const book of books){
      const update=changes.get(book.id);
      if(update)Object.assign(book,update);
    }
    queuePreview=delta.queuePreview;personalRevision=delta.personal;
    lastShelfData=JSON.stringify([books,subscriptions,libraryLinks,queuePreview]);
    renderShelf();restoreShelfPosition(position);
  }catch(e){hint(e);}finally{checkingShelf=false;}
}
setInterval(checkShelf,15000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)checkShelf();});
function captureShelfPosition(){
  const anchor=[...$("books").querySelectorAll("[data-shelf-id]")].find(b=>b.getBoundingClientRect().bottom>0);
  return {y:scrollY,id:anchor?.dataset.shelfId,top:anchor?.getBoundingClientRect().top};
}
function restoreShelfPosition(position){
  if(!position)return;
  const anchor=position.id&&$("books").querySelector('[data-shelf-id="'+CSS.escape(position.id)+'"]');
  scrollTo({top:anchor?scrollY+anchor.getBoundingClientRect().top-position.top:position.y,behavior:"instant"});
}
document.addEventListener("click",()=>{
  if(!$("shelf").hidden && history.state?.audilege?.view==="shelf")
    history.replaceState({...history.state,shelfPosition:captureShelfPosition()},"");
},true);
function resumeBook(book){return openReader(book,true);}
function imports(b=null,editions={choices:[],suggested:null}){
  convertBook=b;$("importForm").reset();$("importStatus").textContent="";$("importGo").disabled=false;
  $("rssOption").hidden=!account?.is_admin;resetFeed();
  $("importTitle").textContent=b?tr("Audilege-Fassung erstellen"):tr("Titel hinzufügen");
  $("typeLabel").hidden=!!b;$("langLabel").hidden=!b;configure();$("importDialog").showModal();
  const matches=editions.choices,select=$("companion");
  select.replaceChildren(new Option(tr("Datei hochladen"),""));
  for(const sameFolder of [true,false]){
    const group=document.createElement("optgroup");
    group.label=tr(sameFolder?"Im selben Ordner":"Weitere Ausgaben");
    for(const item of matches.filter(item=>item.sameFolder===sameFolder)){
      group.append(new Option([item.title,item.author].filter(Boolean).join(" · "),item.id));
    }
    if(group.children.length)select.append(group);
  }
  $("companionLabel").hidden=!matches.length;
  const chosen=editions.suggested;
  if(!chosen&&matches.some(x=>x.sameFolder))select.prepend(new Option(tr("Ausgabe auswählen"),"choose",true,true));
  else select.value=chosen?String(chosen):"";
  sourceChoice();
}
function sourceChoice(){const file=!$("companion").value;$("importGo").disabled=$("companion").value==="choose";$("files").required=file;$("files").parentElement.hidden=!file;
  $("fileOrder").hidden=!file;if(!file)$("files").value="";}
$("companion").onchange=sourceChoice;
function configure(){
  const audio=convertBook?convertBook.category==="ebook":$("type").value!=="ebook";
  const rss=!convertBook&&$("type").value==="rss";
  $("rssControls").hidden=!rss;$("feedUrl").required=rss;
  $("files").accept=audio?audioTypes:".epub";$("files").multiple=audio;
  $("titleLabel").hidden=$("authorLabel").hidden=!audio||!!convertBook;
  $("filesLabel").textContent=audio?tr("Hördateien"):tr("EPUB-Datei");
  $("fileOrder").textContent=audio?tr("Mehrere Dateien werden nach Dateinamen abgespielt."):"";
  $("importGo").textContent=convertBook?tr("Abgleich starten"):tr("Hinzufügen");
  $("files").parentElement.hidden=rss;$("files").required=!rss;$("fileOrder").hidden=rss;
  if(rss){$("titleLabel").hidden=$("authorLabel").hidden=true;feedModeUI();knownFeeds().catch(hint);}
}
$("type").onchange=()=>{$("files").value="";configure();};
$("add").onclick=()=>imports();
$("convert").onclick=async()=>{
  const book=detailBook,button=$("convert");button.disabled=true;
  try{
    const editions=await api("web/books/"+book.id+"/companions");
    if(detailBook===book&&!$("reader").hidden)imports(book,editions);
  }catch(error){hint(error);}finally{button.disabled=false;}
};
$("importForm").onsubmit=async e=>{
  if(!convertBook&&$("type").value==="rss"){e.preventDefault();await importFeed();return;}
  e.preventDefault();$("importGo").disabled=true;
  try{
    const files=[...$("files").files].sort((a,b)=>a.name.localeCompare(b.name,"de",{numeric:true}));const ids=[];
    for(const [i,f] of files.entries()){
      $("importStatus").textContent=tr("Übertrage ")+(i+1)+tr(" von ")+files.length+" · "+f.name;
      const r=await fetch("web/uploads?name="+encodeURIComponent(f.name),{method:"POST",body:f});const v=await r.json();if(!r.ok)throw new Error(v.error);ids.push(v.upload);
    }
    $("importStatus").textContent=tr("Dateien prüfen …");
    if(convertBook)await api("web/align","POST",{book:convertBook.id,files:ids,language:$("lang").value,companion:Number($("companion").value)||null});
    else await api("web/books","POST",{files:ids,category:$("type").value,title:$("newTitle").value,author:$("newAuthor").value});
    $("importDialog").close();await home();
  }catch(error){$("importStatus").textContent=error.message;}finally{$("importGo").disabled=false;}
};
function duration(sec){
  sec=Number(sec)||0;const m=Math.floor(sec/60);return m>=60?Math.floor(m/60)+" h "+m%60+" min":m?m+" min":Math.round(sec)+" s";
}
function progressText(p){return p==null?"":Math.round(100*p)+" %";}
async function statistics(){
  await leaveReader();show("statistics");
  const s=await api("web/statistics"),body=$("statsBody");body.replaceChildren();
  if($("statistics").hidden)return;
  listeningDashboard(body,s);
  if(s.positions.length)body.append(importHistory(s.positions));
}

function importHistory(positions){
  const panel=el("details",null,"panel importHistory"),summary=el("summary");
  const finished=positions.filter(r=>r.finished&&!r.episode);
  const matched=finished.filter(r=>r.matchedBookId);
  const unresolved=finished.filter(r=>!r.matchedBookId);
  summary.textContent=tr("Importierte Abschlüsse")+" · "+matched.length+" / "+finished.length+" "+tr("zugeordnet");
  panel.append(summary);
  let catalog;
  const loadBooks=async()=>{
    if(!catalog)catalog=api("web/library").then(r=>r.books.filter(b=>b.category!=="podcast")).catch(err=>{catalog=null;throw err;});
    return catalog;
  };
  function matchButton(item,row,label){
    const choose=action(tr(label),async()=>{
      choose.disabled=true;
      try{
        const picker=importTitlePicker(row,await loadBooks(),()=>{picker.remove();choose.disabled=false;choose.focus();});
        item.append(picker);picker.querySelector("input").focus();
      }catch(err){choose.disabled=false;throw err;}
    });
    return choose;
  }
  panel.addEventListener("toggle",()=>{
    if(!panel.open||panel.childElementCount>1)return;
    if(unresolved.length){
      panel.append(el("h3",tr("Offene Zuordnungen")));
      for(const row of unresolved){
        const item=el("div",null,"importMatch");
        const reason=row.matchStatus==="ambiguous"?tr("Mehrere passende Ausgaben"):tr("Kein eindeutiger Titel");
        const info=el("div");info.append(el("strong",row.title),el("small",reason));
        item.append(info,matchButton(item,row,"Titel zuordnen"));panel.append(item);
      }
    }
    const all=el("details"),list=el("div");
    all.append(el("summary",tr("Alle importierten Fortschrittswerte")+" ("+positions.length+")"),list);
    all.addEventListener("toggle",()=>{
      if(!all.open||list.childElementCount)return;
      for(const r of positions){
        const state=[r.finished?tr("Abgeschlossen"):"",r.matchedBookId?tr("Zugeordnet")+(r.matchedTitle?" · "+r.matchedTitle:""):"",
          r.ebook!=null?tr("Lesen ")+progressText(r.ebook):"",r.audio!=null?tr("Hören ")+progressText(r.audio):""];
        const item=el("div",null,"importMatch"),info=el("div");
        info.append(el("strong",r.title),el("small",state.filter(Boolean).join(" · ")));item.append(info);
        if(r.matchedBookId)item.append(matchButton(item,r,"Zuordnung ändern"));
        list.append(item);
      }
    });
    panel.append(all);
  });
  return panel;
}

function importTitlePicker(row,items,cancel){
  const form=el("form",null,"importPicker"),query=el("input"),select=el("select"),status=el("small");
  query.type="search";query.placeholder=tr("Titel oder Autor suchen");query.setAttribute("aria-label",query.placeholder);
  select.required=true;select.setAttribute("aria-label",tr("Ausgabe wählen"));status.setAttribute("role","status");
  const options=items.map(b=>({id:b.id,label:[b.title,creditedAuthors(b).join(", "),categories[b.category]].filter(Boolean).join(" · ")}));
  function update(){
    const terms=fold(query.value).trim().split(/\s+/),matches=options.filter(b=>terms.every(t=>fold(b.label).includes(t)));
    select.replaceChildren(new Option(tr("Ausgabe wählen"),""),...matches.slice(0,80).map(b=>new Option(b.label,b.id)));
    status.textContent=matches.length>80?tr("Bitte die Suche eingrenzen."):matches.length?"":tr("Keine passenden Titel gefunden.");
  }
  query.value=row.title;query.oninput=update;update();
  const save=el("button",tr("Als abgeschlossen zuordnen"),"primary");save.type="submit";
  form.append(query,select,save,action(tr("Abbrechen"),cancel),status);
  form.onsubmit=async e=>{
    e.preventDefault();if(!select.value||save.disabled)return;
    save.disabled=true;
    try{
      await api("web/abs/match","POST",{source:row.source,book:row.book,target:Number(select.value)});
      if(!form.isConnected||$("statistics").hidden)return;
      await statistics();
      const panel=$("statsBody").querySelector(".importHistory");if(panel){panel.open=true;panel.querySelector("summary").focus();}
    }catch(err){status.textContent=err.message;save.disabled=false;}
  };
  return form;
}
$("absOpen").onclick=()=>{absData=null;$("absFile").value="";$("absGo").disabled=true;$("preview").textContent="";$("absDialog").showModal();};
let previewId=0;
$("absFile").onchange=async()=>{
  const seq=++previewId;$("absGo").disabled=true;absData=null;
  try{const file=$("absFile").files[0];if(!file)return;
    if(file.size>32*1024*1024)throw new Error(tr("Die Datei ist größer als 32 MB."));
    const data=JSON.parse(await file.text()),r=await api("web/abs/preview","POST",data);
    if(seq!==previewId)return;absData=data;$("preview").textContent=r.source+"\n"+r.newSessions+tr(" neue Hörsitzungen · ")+duration(r.addedSeconds)+" zusätzliche Hörzeit\n"+r.progressRecords+tr(" Fortschrittseinträge");
    $("absGo").disabled=false;
  }catch(e){if(seq===previewId)$("preview").textContent=e.message;}
};
$("absGo").onclick=async()=>{if(!absData)return;$("absGo").disabled=true;
  try{await api("web/abs/import","POST",absData);$("absDialog").close();await statistics();message(tr("Statistik importiert."));}
  catch(e){$("preview").textContent=e.message;$("absGo").disabled=false;}
};
let activeSection=null, chapterRequest=0, changingChapter=false;
const chapterCaches=new WeakMap();
function section(){return activeSection;}
function chapterData(pub,index,book){
  let cache=chapterCaches.get(pub);
  if(!cache){cache=new Map();chapterCaches.set(pub,cache);}
  if(cache.has(index)){
    const task=cache.get(index);cache.delete(index);cache.set(index,task);return task;
  }
  const query=new URLSearchParams({fileId:pub.fileId,rev:pub.revision});
  const task=api("web/editions/"+book.id+"/chapters/"+index+"?"+query)
    .catch(error=>{if(cache.get(index)===task)cache.delete(index);throw error;});
  cache.set(index,task);
  if(cache.size>3)cache.delete(cache.keys().next().value);
  return task;
}
function chapterResources(pub,index,book){
  return Promise.all([chapterData(pub,index,book),getPassage(pub,index,book)]);
}
const timelines=new WeakMap();
function offsets(items,duration){
  if(!timelines.has(items)){
    const times=[0];for(const item of items)times.push(times.at(-1)+duration(item));
    timelines.set(items,times);
  }
  return timelines.get(items);
}
function cueTimes(list){return offsets(list,c=>c.end-c.begin);}
function partDuration(s){return s.duration??cueTimes(s.cues).at(-1);}
function globalOffset(i){return offsets(publication.sections,partDuration)[i];}
function offsetOf(index){return cueTimes(cues)[Math.max(0,index)]||0;}
function audioTime(){return pendingSeek??(media.error||!media.readyState||!media.currentTime?lastAudioTime:media.currentTime);}
function within(){const c=cues[cueIndex];return c?Math.max(0,Math.min(c.end-c.begin,audioTime()-c.begin)):0;}
const resumeTab=sessionStorage.getItem("audilege-resume-tab")||Array.from(crypto.getRandomValues(new Uint32Array(3))).join("-");
sessionStorage.setItem("audilege-resume-tab",resumeTab);
function resumePrefix(){const mount=new URL(".",document.baseURI).pathname;
  const scope=mount==="/"?"":"mount="+encodeURIComponent(mount)+":";
  return "audilege-position:"+scope+encodeURIComponent(account.name)+":";}
async function sendPosition(key){
  const raw=localStorage.getItem(key);if(!raw)return;
  const item=JSON.parse(raw),entry=item.entry;
  let result=(await api("api/v1/reading-progress","PUT",{writes:[entry]})).results[0];
  if(result.status==="superseded"){
    const p=result.progress;
    const local=tr("Dieses Gerät")+" · "+Math.round(entry.percentage)+" %",remote="Server · "+Math.round(p.percentage)+" %";
    const matching=entry.kind==="text"?p.text.page===entry.text.page&&p.text.webOffset===entry.text.webOffset:
      p.narration.fragment===entry.narration.fragment&&p.narration.seconds===entry.narration.seconds;
    if(!(matching&&p.percentage===entry.percentage)){
      const keep=confirm(item.title+"\n"+local+"\n"+remote+"\n\n"+tr("Gerätestand übernehmen? Abbrechen übernimmt den Serverstand."));
      if(keep){
        entry.editedAt=p.updatedAt;
        if(entry.narration?.seconds===0)entry.explicitSeek=true;
        result=(await api("api/v1/reading-progress","PUT",{writes:[entry]})).results[0];
        if(result.status!=="saved")throw Error(tr("Der Stand wurde erneut geändert."));
      }else{
        // Discard any later queued sample from the rejected session as well.
        localStorage.removeItem(key);
        if(publication?.fileId===entry.fileId){
          recordAudioCheckpoint("jump");
          media.pause();dirty=false;loading=true;message(tr("Serverstand übernommen. Öffne den Titel erneut."));
        }
      }
    }
  }
  if(item.finishedBook&&result.progress.percentage>=100){
    const state=await players({kind:"queue",book:item.finishedBook,remove:true});
    if(!$("queueView").hidden)renderQueue(state);
  }
  if(localStorage.getItem(key)===raw)localStorage.removeItem(key);
  else {
    const newer=JSON.parse(localStorage.getItem(key)||"null");
    if(newer&&newer.entry.editedAt===item.base){newer.entry.editedAt=result.progress.updatedAt;newer.base=result.progress.updatedAt;localStorage.setItem(key,JSON.stringify(newer));}
  }
  if(publication?.fileId===entry.fileId)position=result.progress;
}
function retryPositions(){
  if(!account)return saveQueue;
  const prefix=resumePrefix();
  for(const k of Object.keys(localStorage).filter(k=>k.startsWith(prefix))){
    saveQueue=saveQueue.then(()=>sendPosition(k)).catch(hint);
  }
  return saveQueue;
}
window.addEventListener("online",()=>retryPositions().then(checkShelf));
function queueProgress(completed=false,explicitSeek=false){
  if(!publication||!dirty||loading)return saveQueue;
  const fileId=publication.fileId,gen=generation,sec=section(),c=isPaged()?null:cues[cueIndex];
  const elapsed=c?offsetOf(cueIndex)+within():0;
  const entry={fileId,kind:c?"narration":"text",resumeMode:readerMode,percentage:100*(chapter+(c?elapsed/Math.max(.001,partDuration(sec)):0))/publication.sections.length};
  if(c){
    const seconds=globalOffset(chapter)+elapsed;
    entry.narration={seconds,remainingSeconds:Math.max(0,globalOffset(publication.sections.length)-seconds),fragment:c.anchor,sectionIndex:chapter};
    if(explicitSeek&&seconds===0)entry.explicitSeek=true;
    // The final marked word may be followed by unmarked narration.
    entry.percentage=Math.min(99.999,seconds*100/Math.max(.001,globalOffset(publication.sections.length)));
  }
  else {
    entry.text={page:chapter+1,webOffset:pageOffset,cfi:cfiAt(pageOffset)};
    entry.percentage=100*(chapter+pageOffset/Math.max(1,pageContent.length))/publication.sections.length;
  }
  if(completed===true){
    entry.percentage=100;
    if(c)Object.assign(entry.narration,{seconds:globalOffset(publication.sections.length),remainingSeconds:0});
  }
  const key=resumePrefix()+fileId+":"+resumeTab;
  entry.editedAt=position?.updatedAt||"1970-01-01T00:00:00.000Z";
  const finishedBook=completed===true&&c?current.id:undefined;
  localStorage.setItem(key,JSON.stringify({title:current.title,base:entry.editedAt,entry,finishedBook}));
  dirty=false;
  saveQueue=saveQueue.then(()=>sendPosition(key)).catch(e=>{if(gen===generation&&navigator.onLine)hint(e);});
  return saveQueue;
}
function recordListening(){
  if(!segmentStart||!publication)return;
  const end=Date.now(),start=segmentStart;segmentStart=null;
  if(!segmentMoved)return;
  segmentMoved=false;
  const seconds=Math.floor((end-start)/1000);if(seconds<1)return;
  const sessionId=Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
  api("api/v1/books/files/"+publication.fileId+"/sessions","POST",{sessionId,startedAt:new Date(start).toISOString(),endedAt:new Date(end).toISOString(),durationSeconds:seconds,sessionType:"listen"}).catch(hint);
}
function playerVisible(){return !$("reader").hidden&&!$("activeBook").hidden;}
function updateMiniPlayer(){
  const bar=$("miniPlayer");
  bar.hidden=!publication||!current||isPaged()||loading||playerVisible();
  if(bar.hidden)return;
  const book=books.find(item=>item.id===current.id)||current;
  const key=[book.id,book.coverRevision,book.cover].join("/");
  const art=$("miniArt");
  if(bar.dataset.art!==key||(book.cover&&!art.querySelector("img"))){
    art.replaceChildren(cover(book,"audio"));bar.dataset.art=key;
  }
  $("miniTitle").textContent=current.title;
  $("miniTitle").title=tr("Wiedergabe")+" · "+current.title;
  const label=media.paused?tr("Abspielen"):"Pause";
  $("miniPlay").setAttribute("aria-label",label);$("miniPlay").title=label;
  $("miniPlay").textContent=media.paused?"▶":"Ⅱ";
}
function leaveReader(){
  if(publication&&!isPaged()&&!loading)return;
  readerRequest++;
  return closeReader();
}
async function closeReader(){
  if(!current)return;
  resetReadingTools();
  resetDock();finishReadSession();
  clearAudioWait();cancelAnimationFrame(frame);
  recordListening();media.pause();const saved=queueProgress();generation++;publication=null;current=null;loadedAudio="";loadedChapter=-1;pendingSeek=null;
  lastAudioTime=0;reloadAudio=false;chapterStopped=false;
  chapterRequest++;changingChapter=false;activeSection=null;cues=[];
  media.removeAttribute("src");media.load();highlight(-1);loading=false;
  currentPassage=null;spokenPassage=null;pageRuns=[];pageContent="";activeSpans=[];
  anchorNodes.clear();sentenceNodes.clear();pausedBook=null;freshEpisode=null;
  currentSelection=null;textActions.hidden=true;
  window.CSS?.highlights?.delete("audilege-note");
  $("text").replaceChildren();$("pageText").replaceChildren();$("trackRows").replaceChildren();
  systemTransport();
  updateMiniPlayer();
  await saved;
}
function renderText(){
  // The server's plain-text index also retains word and sentence anchors.
  const children=[],anchors=new Map();
  let content="";
  for(const [text,anchor,sentence] of section().tokens){
    if(anchor&&!anchors.has(anchor))anchors.set(anchor,content.length);
    children.push({text,anchor,sentence,start:content.length});
    content+=text;
    if(!anchor&&!sentence&&text==="\n")children.push({tag:"br",children:[]});
  }
  renderPassage($("text"),{tree:{children},content,anchors},false);
}
function updateMarkOptions(){
  const s=section();
  const hasTimedWords = s.wordTiming || s.cues.some(cue => {
    const sentence = anchorNodes.get(cue.anchor)?.[0]?.dataset.sentence;
    return sentence && sentence !== cue.anchor;
  });
  $("modeWrap").hidden=!hasTimedWords;
}
let highlightedCueIndex=-1;
const readAlongTimelines=new WeakMap();
function readAlongTimeline(){
  let timeline=readAlongTimelines.get(cues);
  if(!timeline){
    const rows=cues.map(c=>[c.anchor,c.path,Math.round(c.begin*1000),Math.round(c.end*1000)]);
    timeline=AudilegeReadAlong.createTimeline(rows);
    readAlongTimelines.set(cues,timeline);
  }
  return timeline;
}
function markingCueIndex(){
  if(readerMode!=="along")return -1;
  const positionMs=Math.round((pendingSeek??media.currentTime)*1000);
  return readAlongTimeline().cueAt(cueIndex,positionMs,Number(prefs.markDelay),$("mode").value);
}
function highlight(index=markingCueIndex()){
  highlightedCueIndex=index;
  for(const n of activeSpans)n.classList.remove("current");activeSpans=[];
  const c=cues[index];if(!c){clearReadAlongPhrase();return;}
  const word=anchorNodes.get(c.anchor);
  const sentenceCue=sentenceNodes.get(c.anchor);
  const target=word?.[0] || sentenceCue?.[0];if(!target){clearReadAlongPhrase();return;}
  const unit=$("mode").value;
  const phrase=unit==="phrase"&&markReadAlongPhrase(c.anchor);
  if(!phrase)clearReadAlongPhrase();
  const sentenceGroup=sentenceNodes.get(target.dataset.sentence);
  activeSpans=phrase?[]:sentenceCue || ((unit==="sentence"||unit==="phrase") && sentenceGroup) || word || [];
  for(const n of activeSpans)n.classList.add("current");
  if(playerVisible()&&readerMode==="along"&&!media.paused&&followPassage){const r=target.getBoundingClientRect();if(r.top<100||r.bottom>innerHeight-80)target.scrollIntoView({block:"center",behavior:"instant"});}
}
$("mode").value=localStorage.getItem("audilege-mark")||"word";
$("mode").onchange=()=>{localStorage.setItem("audilege-mark",$("mode").value);highlight();};
function clearAudioWait(){clearTimeout(audioTimeout);audioTimeout=null;}
function audioFailed(){
  if(!publication||!loadedAudio||isPaged())return;
  clearAudioWait();
  pendingSeek=lastAudioTime;reloadAudio=true;
  media.pause();recordListening();updateTransport();updateMiniPlayer();
  message(tr("Audio konnte nicht geladen werden. Mit „Abspielen“ erneut versuchen."));
}
function watchAudioStart(){
  if(audioTimeout||media.paused)return;
  const start=audioTime();
  audioTimeout=setTimeout(()=>{
    audioTimeout=null;
    if(!media.paused&&!media.ended&&(pendingSeek!=null||media.currentTime<=start))audioFailed();
  },12000);
}
function playAudio(){
  if(!publication||loading||isPaged()||changingChapter||!cues.length)return;
  if(chapterStopped||media.ended){nextSection(true);return;}
  if(reloadAudio||media.error){
    pendingSeek=lastAudioTime;reloadAudio=false;message("");
    media.load();
  }
  const pub=publication,url=loadedAudio;
  media.play().catch(e=>{
    if(pub===publication&&url===loadedAudio&&!reloadAudio&&e.name!=="AbortError")hint(e);
  });
  watchAudioStart();
}
function pauseAudio(){
  if(changingChapter){
    chapterRequest++;changingChapter=false;
    $("chapter").value=String(chapter);
  }
  media.pause();
}
function applyPendingSeek(){
  if(pendingSeek==null||!media.readyState||media.error)return;
  if(Math.abs(media.currentTime-pendingSeek)>.001)media.currentTime=pendingSeek;
  else if(!media.seeking)pendingSeek=null;
}
function setCue(i,offset=0,play=false){
  cueIndex=i;const c=cues[i];if(!c)return;
  loadedChapter=chapter;chapterStopped=false;
  const url="api/v1/epub/"+current.id+"/media-overlay/file/"+c.path.split("/").map(encodeURIComponent).join("/")+"?fileId="+publication.fileId;
  pendingSeek=lastAudioTime=c.begin+Math.max(0,Math.min(offset,c.end-c.begin));
  if(url!==loadedAudio){
    clearAudioWait();reloadAudio=false;loadedAudio=url;
    media.src=url;media.load();
  }else applyPendingSeek();
  highlight();updateTransport();
  if(play)playAudio();
}
media.onloadedmetadata=applyPendingSeek;
media.onseeked=()=>{
  if(!publication||!media.readyState||media.seeking||media.error||reloadAudio)return;
  if(pendingSeek>.08&&media.currentTime===0){audioFailed();return;}
  // Loading a saved position must never create a new progress entry.
  pendingSeek=null;lastAudioTime=media.currentTime;updateCue();highlight();
};
media.onerror=()=>{if(media.error)audioFailed();};
function displayChapter(i,data,model,offset=0){
  finishReadSession();
  activeSection=data;currentPassage=model;pageRuns=[];
  chapter=i;$("chapter").value=String(i);cues=data.cues;cueIndex=cues.length?0:-1;
  syncMode(offset);
  if(!cues.length){media.pause();media.removeAttribute("src");media.load();loadedAudio="";}
}
async function setChapter(i,offset=0,mode=readerMode){
  const pub=publication,book=current;
  if(!pub?.sections[i])return false;
  const request=++chapterRequest;
  changingChapter=true;
  if(!media.paused)media.pause();
  try{
    const [data,model]=await chapterResources(pub,i,book);
    if(pub!==publication||request!==chapterRequest)return false;
    readerMode=mode;
    displayChapter(i,data,model,offset);
    return true;
  }catch(e){
    if(pub===publication&&request===chapterRequest){$("chapter").value=String(chapter);hint(e);}
    return false;
  }finally{if(request===chapterRequest)changingChapter=false;}
}
async function nextSection(play){
  if(changingChapter)return;
  if(stopAtChapter)recordAudioCheckpoint("timer");
  let i=chapter+1;while(i<publication.sections.length&&!publication.sections[i].cueCount)i++;
  if(play&&i===publication.sections.length){
    stopAtChapter=false;
    finishTitle().catch(hint);
    return;
  }
  if(stopAtChapter||i===publication.sections.length){
    stopAtChapter=false;chapterStopped=true;media.pause();dirty=true;queueProgress();return;
  }
  if(await setChapter(i)){if(cues.length)setCue(0,0,play);dirty=true;}
}
function updateCue(){
  if(loading||changingChapter||!current||!cues.length||pendingSeek!=null||media.seeking||media.error)return;
  const c=cues[cueIndex],time=media.currentTime;if(!c)return;
  if(time>=c.begin && time<c.end)return;
  const next=cues[cueIndex+1];
  if(next && next.path===c.path && time>=c.end && time<next.begin)return;
  if(next && next.path===c.path && time>=next.begin && time<next.end){cueIndex++;highlight();return;}
  if(next && next.path===c.path && time>=next.end && next.begin>=c.begin){
    // Several short marks can elapse between frames, especially after a background tab resumes.
    // Follow the media clock through contiguous marks, including the silence between them.
    let last=cueIndex+1;
    while(last+1<cues.length && cues[last+1].path===c.path && cues[last+1].begin>=cues[last].begin && cues[last+1].begin<=time)last++;
    cueIndex=last;highlight();return;
  }
  const i=cues.findIndex(q=>q.path===c.path&&q.begin<=time&&time<q.end);
  if(i>=0){cueIndex=i;highlight();return;}
  if(!media.paused&&time>=c.end){
    if(keepAudioTail(c,next))return;
    if(cueIndex+1<cues.length)setCue(cueIndex+1,0,true);
    else nextSection(true);
  }
}
function capturePlayback(){
  if(!loading&&!changingChapter&&pendingSeek==null&&!media.seeking&&!media.error&&media.currentTime>lastAudioTime){
    lastAudioTime=media.currentTime;dirty=true;clearAudioWait();
    if(segmentStart)segmentMoved=true;
  }
}
media.ontimeupdate=()=>{if(!media.paused)capturePlayback();updateCue();};
function follow(){
  if(media.paused||!publication)return;
  updateCue();
  const index=markingCueIndex();
  if(index!==highlightedCueIndex)highlight(index);
  frame=requestAnimationFrame(follow);
}
media.onplaying=()=>{
  if(loading||media.paused||!publication)return;
  segmentStart??=Date.now();cancelAnimationFrame(frame);
  if(readerMode==="along"||cues.length>1||cues[0]?.end<media.duration)frame=requestAnimationFrame(follow);
};
media.onwaiting=()=>{recordListening();cancelAnimationFrame(frame);watchAudioStart();};
media.onpause=()=>{
  if(!media.paused)return;
  clearAudioWait();cancelAnimationFrame(frame);
  if(segmentStart)capturePlayback();
  recordListening();
  if(current&&!media.ended)queueProgress();
};
media.onended=()=>{if(!media.ended||!publication||loading||changingChapter||chapterStopped||pendingSeek!=null)return;dirty=true;if(cueIndex+1<cues.length)setCue(cueIndex+1,0,true);else nextSection(true);};
$("chapter").onchange=async()=>{
  const playing=!media.paused,i=Number($("chapter").value);
  if(publication&&cues.length&&i!==chapter)rememberJump();
  if(!await setChapter(i))return;
  if(cues.length)setCue(0,0,playing);
  dirty=true;await queueProgress(false,true);
};
$("text").onclick=e=>{const target=e.target.closest("[data-anchor]");if(!target?.dataset.anchor)return;let i=cues.findIndex(q=>q.anchor===target.dataset.anchor);
  if(i<0 && target.dataset.sentence)i=cues.findIndex(q=>q.anchor===target.dataset.sentence);
  if(i>=0){setCue(i,0,!media.paused);dirty=true;queueProgress(false,true);}};
function displayBook(book,active,remember=true){
  detailBook=book;$("reader").dataset.category=book.category;
  $("readerTitle").textContent=book.title;renderDetailFacets(book);
  const editions=$("detailEditions"),other=books.find(b=>b.id===book.companionId);
  editions.replaceChildren();
  if(other){
    for(const edition of [book,other].sort((a,b)=>a.category==="ebook"?-1:1)){
      const button=action(tr(edition.category==="ebook"?"E-Book":"Hörbuch"),()=>openReader(edition));
      button.setAttribute("aria-pressed",String(edition.id===book.id));editions.append(button);
    }
  }
  editions.hidden=!other;
  $("convert").hidden=!["audio","ebook"].includes(book.category);
  $("download").hidden=!["ebook","audilege"].includes(book.category);
  $("download").href="api/v1/books/files/"+book.files[0].id+"/download";
  configureBook(book);
  $("reader").dataset.mode=active?readerMode:"detail";$("detailHero").hidden=active;$("activeBook").hidden=!active;$("readerModes").hidden=!active;
  $("back").textContent=active?(book.category==="podcast"?tr("← Folgendetails"):tr("← Buchdetails")):category==="podcast"?"← Podcasts":tr("← Bibliothek");
  show("reader");
  if(remember)rememberRoute("reader",book.id,active?readerMode:null);
}
async function openReader(book,resume=false,requestedMode=null){
  if(!resume){
    await leaveReader();displayBook(book,false);return;
  }
  const updatedElsewhere=media.paused&&!dirty&&book.updatedAt>(position?.updatedAt||"");
  if(publication&&!loading&&current?.id===book.id&&!updatedElsewhere){
    displayBook(current,true);
    if(requestedMode&&requestedMode!==readerMode)await changeMode(requestedMode);
    else if(!isPaged())syncMode(0);
    return;
  }
  const request=++readerRequest;
  await closeReader();if(request!==readerRequest)return;
  current=book;
  displayBook(book,false,false);
  const fileId=book.files?.find(file=>file.role==="primary")?.id;
  const readProgress=id=>api("api/v1/reading-progress?fileId="+id).then(result=>result.items[0]);
  const knownProgress=fileId?readProgress(fileId).catch(()=>null):null;
  const pub=await api("web/editions/"+book.id+"/manifest");
  if(request!==readerRequest)return;
  const savedRow=(fileId===pub.fileId?await knownProgress:null)??await readProgress(pub.fileId);
  const row=savedRow.percentage>=100?
    {...savedRow,percentage:0,text:{},narration:{sectionIndex:0,percentage:0,seconds:0}}:savedRow;
  if(request!==readerRequest)return;
  const recentText=row.text.updatedAt && (!row.narration.updatedAt||row.text.updatedAt>row.narration.updatedAt);
  const lastMode=["read","listen","along"].includes(row.resumeMode)?row.resumeMode:(recentText?"read":"along");
  const mode=requestedMode||(book.category==="audilege"?lastMode:book.category==="ebook"?"read":"listen");
  let index=row.narration.sectionIndex??Math.floor(row.percentage*pub.sections.length/100);
  if(!recentText&&row.narration.sectionIndex==null&&row.narration.seconds>0){
    index=offsets(pub.sections,partDuration).findLastIndex(t=>t<=row.narration.seconds);
  }
  if(recentText){
    const match=/^epubcfi\(\/\d+\/(\d+)(?:\[[^\]]*\])?!/.exec(row.text.cfi||"");
    index=match?Number(match[1])/2-1:(row.text.page?row.text.page-1:Math.floor(row.percentage*pub.sections.length/100));
  }
  index=Math.max(0,Math.min(index,pub.sections.length-1));
  if(mode!=="read"&&!pub.sections[index].cueCount){
    const next=pub.sections.findIndex((s,i)=>i>=index&&s.cueCount);
    if(next>=0)index=next;
  }
  const [data,model]=await chapterResources(pub,index,book);
  if(request!==readerRequest)return;
  loading=true;publication=pub;position=row;dirty=false;readerMode=mode;activateListeningOptions();
  displayBook(book,true);
  $("chapter").replaceChildren(...pub.sections.map((s,i)=>new Option(s.name,String(i))));
  const fromText=recentText?(row.text.webOffset!=null && /!\/4\)$/.test(row.text.cfi||"")?row.text.webOffset:
    fromCfi(model,row.text.cfi)??row.text.webOffset??0):0;
  const savedAnchor=row.narration.fragment;
  displayChapter(index,data,model,recentText?fromText:model?.anchors.get(savedAnchor)??0);
  if(!isPaged()&&cues.length&&!recentText){
    const fromSeconds=(row.narration.seconds??0)-globalOffset(chapter);
    const fromFraction=((row.narration.percentage??0)*pub.sections.length/100-chapter)*partDuration(section());
    const hasSeconds=row.narration.seconds>0&&fromSeconds>=0;
    const elapsed=hasSeconds?fromSeconds:Math.max(0,fromFraction);
    let start=cues.findIndex(c=>c.anchor===savedAnchor);
    if(start<0||hasSeconds&&(elapsed<offsetOf(start)||elapsed>=offsetOf(start+1))){
      start=Math.min(cues.length-1,cueTimes(cues).findLastIndex(t=>t<=elapsed));
    }
    setCue(start,elapsed-offsetOf(start));
  }
  if(!isPaged()&&cues.length&&recentText)setCue(cueAtOffset(fromText));
  if(!isPaged())prepareEpisodeIntro(row);
  loading=false;
  updateMiniPlayer();
}
function saveListeningSegment(){
  if(!segmentStart||media.paused)return;
  recordListening();segmentStart=Date.now();
}
setInterval(()=>{if(!media.paused&&dirty){queueProgress();saveListeningSegment();}},5000);
document.addEventListener("visibilitychange",()=>{if(document.hidden){queueProgress();saveListeningSegment();}});
$("back").onclick=()=>{
  if(playerVisible()&&current&&history.state?.priorDetail!==current.id){
    displayBook(current,false,false);
    rememberRoute("reader",current.id,null,true);return;
  }
  if(history.state?.audilegeDepth>0){history.back();return;}
  (playerVisible()&&current?openReader(current):home()).catch(hint);
};
$("miniTitle").onclick=()=>{if(current)openReader(current,true).catch(hint);};
$("miniPlay").onclick=()=>{if(media.paused)playAudio();else media.pause();};
for(const event of ["play","pause"])media.addEventListener(event,updateMiniPlayer);
function resetShelf(){searchAll=false;shelfPage="library";facetValue="";category="";discovering=false;podcastFilter="";allEpisodes=false;$("bookSearch").value="";$("shelfStatus").value="";}
$("libraryNav").onclick=()=>{resetShelf();home().catch(hint);};
$("folderBack").onclick=()=>{
  if(history.state?.audilegeDepth>0){history.back();return;}
  resetShelf();renderShelf();rememberRoute("shelf",null,null,true);
};
$("statsNav").onclick=()=>statistics().catch(hint);
document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog").close());
let restoringRoute=false;
function shelfRoute(){
  return {shelfPage,facetValue,category,discovering,podcastFilter,allEpisodes,
    query:$("bookSearch").value,status:$("shelfStatus").value,searchAll,pages:shelfPages};
}
function rememberRoute(view,book=null,mode=null,replace=false){
  if(restoringRoute||$("shell").hidden)return;
  const route={view,book,mode,shelf:shelfRoute()};
  if(JSON.stringify(history.state?.audilege)===JSON.stringify(route))return;
  const depth=history.state?.audilegeDepth||0;
  const url=new URL(location.href);if(view==="queueView")url.hash="up-next";else if(url.hash==="#up-next")url.hash="";
  if(replace||!history.state?.audilege)history.replaceState({audilege:route,audilegeDepth:depth},"",url);
  else {
    const prev=history.state?.audilege;
    history.pushState({audilege:route,audilegeDepth:depth+1,priorDetail:prev?.view==="reader"&&!prev.mode?prev.book:null},"",url);
  }
}
async function restoreRoute(route,reuse=false){
  if(!route)return;
  restoringRoute=true;
  try{
    const saved=route.shelf||{};
    resetShelf();
    shelfPage=saved.shelfPage||"start";facetValue=saved.facetValue||"";category=saved.category||"";
    discovering=Boolean(saved.discovering);podcastFilter=saved.podcastFilter||"";allEpisodes=Boolean(saved.allEpisodes);
    searchAll=Boolean(saved.searchAll);shelfPages=saved.pages||{};pageScope=null;
    $("bookSearch").value=saved.query||"";$("shelfStatus").value=saved.status||"";
    switch(route.view){
      case "reader": {
        const book=books.find(item=>item.id===route.book);
        if(book){await openReader(book,Boolean(route.mode),route.mode);break;}
        await home();break;
      }
      case "queueView":await queuePage();break;
      case "statistics":await statistics();break;
      case "users":if(account.is_admin)await listUsers();else await home();break;
      case "settingsView":await leaveReader();show("settingsView");break;
      case "profileView":await openProfileView();break;
      default:
        await home(reuse);
        if(route.view==="shelf")restoreShelfPosition(history.state?.shelfPosition);

    }
  }finally{restoringRoute=false;}
}
window.addEventListener("popstate",event=>{if(account)restoreRoute(event.state?.audilege).catch(hint);});
async function enter(){
  const route=location.hash==="#up-next"?{view:"queueView"}:history.state?.audilege;
  await refresh(!route||(route.view==="shelf"&&route.shelf?.shelfPage==="start"));
  $("loginView").hidden=true;$("shell").hidden=false;
  if(route)await restoreRoute(route,true);else rememberRoute("shelf");
  await retryPositions();
}
$("loginForm").onsubmit=async e=>{e.preventDefault();try{await api("web/login","POST",Object.fromEntries(new FormData(e.target)));e.target.reset();$("loginError").textContent="";await enter();}catch(e){$("loginError").textContent=e.message;}};
$("logout").onclick=async()=>{try{await closeReader();await api("web/logout","POST",{});history.replaceState(null,"");location.reload();}catch(e){hint(e);}};
document.addEventListener("DOMContentLoaded",()=>enter().catch(()=>{$("loginView").hidden=false;}));
