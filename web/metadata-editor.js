"use strict";

function episodeNotes(data){
  const episode=detailBook;
  const box=el("details",null,"episodeNotes");
  box.open=true;
  box.append(el("summary",uiLanguage==="de"?"Über diese Folge":"About this episode"));
  if(data.podcastSummary){
    box.append(el("strong",uiLanguage==="de"?"KI-Kurzfassung":"AI summary"),el("p",data.podcastSummary));
  }
  if(data.description){
    const text=el("p");
    // All feed markup stays inert. Only explicit web links become anchors.
    for(const part of data.description.split(/(https?:\/\/[^\s<>"]+)/gi)){
      if(/^https?:\/\//i.test(part)){
        const href=part.replace(/[.,!?;:]+$/,"").replace(/\)$/,s=>part.includes("(")?s:"");
        const link=el("a",href);
        link.href=href;link.target="_blank";link.rel="noopener noreferrer nofollow";
        text.append(link,document.createTextNode(part.slice(href.length)));
      }else{
        let start=0;
        const times=/^([ \t]*)(?:(\d{1,2}):)?(\d{1,2}):([0-5]\d)(?=\s|$|\s*[-–—])/gm;
        for(const m of part.matchAll(times)){
          if(m[2]&&Number(m[3])>=60)continue;
          const seconds=Number(m[2]||0)*3600+Number(m[3])*60+Number(m[4]);
          const stamp=action(m[0].trim(),async()=>{
            await openReader(episode,true,"listen");
            if(detailBook?.id===episode.id&&!$("activeBook").hidden)await seekEpisode(seconds,episode.id);
          },"textButton mdTime");
          text.append(document.createTextNode(part.slice(start,m.index)+m[1]),stamp);
          start=m.index+m[0].length;
        }
        text.append(document.createTextNode(part.slice(start)));
      }
    }
    box.append(text);
  }
  return box;
}

const metadataUI=(()=>{
  const t=(de,en)=>uiLanguage==="de"?de:en;
  const names={...metadataFields,audioCover:tr("Audiocover"),bookCover:tr("Buchcover"),
    podcastSummary:t("KI-Kurzfassung","AI summary")};
  const sourceNames={feed:t("Originalfeed","Original feed"),file:tr("Dateitags auslesen"),audible:"Audible",
    manual:t("Eigene Angabe","Manual entry"),legacy:t("Bisherige Angabe","Previous entry"),ai:t("KI","AI")};
  const sourceName=k=>sourceNames[k]||sources[k]||k;
  const dialog=$("metadataDialog");
  const isArt=k=>k==="audioCover"||k==="bookCover";
  const activeRole=k=>k==="audioCover"?"audio":"book";
  const btn=(name,fn,cls="")=>action(name,fn,cls);
  const fieldLabel=(key,state)=>state.category==="podcast"&&key==="author"?t("Podcast von","Podcast by"):names[key];
  function picture(url,role){
    const img=el("img",null,"mdThumb "+role);
    img.alt=role==="audio"?names.audioCover:names.bookCover;
    img.loading="lazy";img.referrerPolicy="no-referrer";
    if(/^https:\/\//i.test(url)||/^data:image\/(jpeg|png|webp);base64,/i.test(url))img.src=url;
    img.onerror=()=>{img.hidden=true};
    return img;
  }
  function paths(id){return "web/admin/metadata/"+id}
  let epoch=0,dirty=false,saving=false;
  const changesPending=()=>!saving&&(!dirty||confirm(t("Ungespeicherte Änderungen verwerfen?","Discard unsaved changes?")));
  dialog.addEventListener("cancel",e=>{if(!changesPending())e.preventDefault()});
  dialog.addEventListener("close",()=>{if(!dialog.open){epoch++;dialog.replaceChildren();dirty=false}});
  async function updateBook(book){
    await refresh();
    const latest=books.find(b=>b.id===book.id);
    if(!latest)return;
    Object.assign(book,latest);
    if(detailBook?.id===book.id){
      Object.assign(detailBook,latest);
      $("readerTitle").textContent=latest.title;
      renderDetailFacets(detailBook);configureBook(detailBook);
    }
  }
  function open(book){
    if(!book||!account?.is_admin)return;
    const instance=++epoch,path=paths(book.id),live=()=>instance===epoch&&dialog.open;
    let state,locks,manual={},draft={},hits=[],active=-1,busy=false,summaryBasis="";
    const head=el("div",null,"mdHead"),title=el("h2",t("Metadaten abgleichen","Match metadata"));
    title.id="metaHeading";
    const close=btn(tr("Schließen"),()=>{if(changesPending())dialog.close()});
    head.append(title,close);
    const layout=el("div",null,"mdLayout"),left=el("section",null,"mdLeft"),right=el("section",null,"mdRight");
    const hero=el("div",null,"mdHero"),info=el("div"),status=el("p",null,"mdStatus");
    status.setAttribute("role","status");
    const foot=el("footer",null,"mdFoot"),tools=el("div",null,"mdTools");
    const count=el("small"),save=btn(tr("Metadaten speichern"),commit,"primary");
    const undo=btn(tr("Rückgängig"),()=>run(async()=>{
      if(!changesPending())return;
      saving=true;
      try{
        await api(path+"/undo","POST",{change:state.undo});
        await load(true,t("Änderung zurückgenommen.","Change undone."));
      }finally{saving=false}
    }));
    const filter=check(t("Nur Unterschiede","Differences only"),true);
    filter[1].onchange=renderFields;
    const results=el("div",null,"mdHits"),compare=el("div",null,"mdCompare"),bar=el("div",null,"mdTools");
    const manualButton=btn(t("Selbst bearbeiten","Edit manually"),()=>choose(-1));
    const previous=el("div",null,"mdReview");
    bar.append(manualButton,filter[0]);right.append(hero,bar,compare);
    layout.append(left,right);tools.append(undo,save);foot.append(status,count,tools);
    dialog.replaceChildren(head,layout,foot);
    if(!dialog.open)dialog.showModal();
    dirty=false;saving=false;
    const setStatus=msg=>{status.textContent=msg||""};
    function countEdits(){
      if(!state){save.disabled=true;undo.hidden=true;return}
      const edited=new Set(Object.keys(draft));
      for(const k of Object.keys(names))if(locks.has(k)!==state.protected.includes(k))edited.add(k);
      dirty=edited.size>0;
      count.textContent=dirty?edited.size+t(" ausgewählt"," selected"):"";
      undo.hidden=!state.undo;undo.disabled=busy;
      undo.title=state.undoFields.map(k=>names[k]||k).join(", ");
      close.disabled=saving;
      save.disabled=!dirty||busy;
    }
    async function run(fn){
      if(busy||!live())return;
      busy=true;layout.inert=true;countEdits();
      try{await fn()}catch(err){if(live())setStatus(err.message)}
      finally{if(live()){busy=false;layout.inert=false;countEdits()}}
    }
    async function load(refreshBook=false,message=""){
      if(refreshBook)await updateBook(book);
      const data=await api(path+"/state");
      if(!live())return;
      state=data;locks=new Set(state.protected);manual={};draft={};summaryBasis="";
      hits=[];active=-1;results.replaceChildren();info.replaceChildren();hero.replaceChildren();previous.replaceChildren();
      info.append(el("small",categories[book.category]||"Audilege"),el("h3",state.fields.title),
        el("span",book.podcast?.show||state.fields.author));
      hero.append(cover(book),info);
      left.replaceChildren(el("h3",t("Quellen vergleichen","Compare sources")));
      if(state.podcast){
        if(state.feed)hits.push({label:sourceNames.feed,detail:t("Mit dem Feed aktuell halten","Keep in sync with feed"),
          reason:t("Die Kennung der Folge stimmt überein. Mit der Übernahme folgt der Text dem Originalfeed.","The episode ID matches. Applying this restores automatic feed updates."),
          entries:{description:{value:state.feed,source:"feed",follow:true,automatic:!state.fields.description}}});
        if(state.audible)hits.push({label:"Audible",detail:tr("Beschreibung"),
          entries:{description:{value:state.audible,source:"audible"}}});
        left.append(btn(t("Feed neu einlesen","Refresh feed"),()=>run(async()=>{
          if(!changesPending())return;
          setStatus(t("Folgentexte werden aktualisiert …","Refreshing episode notes …"));
          const r=await api(path+"/refresh","POST",{});
          await load(true,r.updated+t(" Texte aktualisiert"," descriptions updated"));
        })));
        if(state.aiEnabled&&state.fields.description)left.append(btn(t("KI-Kurzfassung erstellen","Generate AI summary"),()=>run(async()=>{
          if(draft.description){setStatus(t("Zuerst die Beschreibung speichern.","Save the description first."));return}
          setStatus(t("Kurzfassung wird erstellt …","Writing summary …"));
          const r=await api(path+"/summary","POST",{});
          if(!live())return;
          summaryBasis=r.basis;
          const item={label:names.podcastSummary,detail:t("Vorschau","Preview"),
            reason:t("Das Original bleibt erhalten. Ausgeblendete Werbezeilen","Original retained. Advertising lines excluded")+" · "+r.skipped,
            entries:{podcastSummary:{source:"ai",value:r.text}}};
          addResult(item);setStatus(t("Kurzfassung vor dem Speichern prüfen.","Review the summary before saving."));
        })));
        else if(!state.aiEnabled)left.append(el("small",t("KI-Kurzfassungen lassen sich über „KI-Anbieter & Modell“ aktivieren.","Enable AI summaries under AI provider & model.")));
      }else searchForm();
      left.append(btn(tr("Dateitags auslesen"),()=>run(async()=>{
        const tags=await api(path);
        if(!live())return;
        const entry=candidate(tags);
        addResult({...entry,label:t("Dateitags","File tags"),detail:tags.title||""});
        setStatus(t("Dateitags ausgelesen.","File tags loaded."));
      })),results,previous);
      choose(hits.length?0:-1);
      if(!message&&state.podcast&&!state.feed)message=t("Noch kein Text aus dem Feed vorhanden.","No feed description yet.");
      setStatus(message);
    }
    function searchForm(){
      const form=el("form",null,"mdSearch"),query=input("search",state.fields.title);
      query.required=true;query.minLength=2;query.maxLength=200;
      const submit=el("button",t("Suchen","Search"),"primary");
      const opts=el("details"),legend=el("summary");
      let selected=state.catalogues?.length?state.catalogues:Object.keys(sources);
      try{
        const saved=JSON.parse(localStorage.getItem("audilege-catalogues"));
        if(Array.isArray(saved))selected=saved;
      }catch{}
      const choices=Object.entries(sources).map(([id,name])=>{
        const [label,tick]=check(name,selected.includes(id));tick.value=id;opts.append(label);return tick;
      });
      const ids=()=>choices.filter(c=>c.checked).map(c=>c.value);
      function label(){legend.textContent=t("Suchanbieter","Catalogues")+" · "+ids().length}
      label();opts.prepend(legend);
      opts.onchange=()=>{label();localStorage.setItem("audilege-catalogues",JSON.stringify(ids()))};
      form.append(labelControl(t("Titel, Autor oder ISBN","Title, author or ISBN"),query),opts,submit);
      form.onsubmit=e=>{
        e.preventDefault();
        run(async()=>{
          if(!ids().length)throw new Error(tr("Bitte einen Suchanbieter auswählen."));
          setStatus(state.aiEnabled?t("Kataloge und KI prüfen die Ausgaben …","Checking catalogues and editions with AI …"):tr("Kataloge werden durchsucht …"));
          const r=await api("web/admin/metadata/search","POST",{book:book.id,term:query.value.trim(),sources:ids()});
          if(!live())return;
          hits=r.matches.map(candidate).filter(h=>Object.keys(h.entries).length);
          const entries={},reasons=new Set();
          for(const s of r.suggestions||[]){
            if(!Object.hasOwn(names,s.field)||!s.value||entries[s.field])continue;
            entries[s.field]=s;
            if(s.reason)reasons.add(s.reason);
          }
          if(Object.keys(entries).length)hits.unshift({entries,label:r.aiStatus==="used"?t("KI-Vorschlag","AI suggestion"):t("Beste Kombination","Best combination"),
            detail:t("Nach Feld und Ausgabe","Matched by field and edition"),reason:[...reasons].join(" "),image:entries.audioCover?.value||entries.bookCover?.value,
            role:entries.audioCover?"audio":"book",recommended:true});
          choose(hits.length?0:-1);
          const report=[r.matches.length+tr(" Treffer")];
          if(r.aiStatus==="fallback")report.push(t("KI nicht verfügbar, Katalogvergleich aktiv","AI unavailable, showing catalogue matches"));
          if(r.unavailable?.length)report.push(t("Nicht erreichbar","Unavailable")+" · "+r.unavailable.join(", "));
          if(r.queries?.length>1)report.push(t("Suchvarianten","Search terms")+" · "+r.queries.join(" / "));
          setStatus(report.join(" · "));
        });
      };
      left.append(form);
    }
    function candidate(hit){
      const entries={},source=sourceName(hit.source)||t("Dateitags","File tags");
      for(const k of Object.keys(metadataFields)){
        if(hit[k]!=null&&String(hit[k]).trim())entries[k]={value:String(hit[k]),source};
      }
      const role=hit.coverRole;
      if(hit.image&&["audio","book"].includes(role))entries[role+"Cover"]={value:hit.image,source,reason:hit.coverCheck};
      return {label:hit.title||source,detail:[source,hit.author,hit.year,hit.narrator].filter(Boolean).join(" · "),
        image:hit.image,role,reason:hit.coverCheck,entries};
    }
    function addResult(item){
      hits=hits.filter(h=>h.label!==item.label);hits.unshift(item);choose(0);
    }
    function choose(index){
      active=index;
      // Preserve explicit choices across sources. A preview never merges two hits implicitly.
      for(const [k,d] of Object.entries(draft))if(d.suggested)delete draft[k];
      const hit=hits[index];
      if(hit)for(const [k,d] of Object.entries(hit.entries)){
        if(d.automatic&&!locks.has(k)&&!draft[k]&&!state.fields[k]&&(!isArt(k)||!state.artwork.includes(activeRole(k))))
          draft[k]={...d,suggested:true};
      }
      manualButton.setAttribute("aria-pressed",String(index===-1));filter[0].hidden=index===-1;
      results.replaceChildren();
      hits.forEach((v,n)=>{
        const b=btn("",()=>choose(n),"mdHit");
        const info=el("span");info.append(el("strong",v.label),el("small",v.detail));
        if(v.image)b.append(picture(v.image,v.role));
        if(v.recommended)b.classList.add("mdBest");
        b.append(info);b.setAttribute("aria-pressed",String(n===index));results.append(b);
      });
      renderFields();right.scrollTop=0;
    }
    function renderFields(){
      const hit=hits[active];
      compare.replaceChildren();
      if(hit?.reason){
        const why=el("details",null,"mdReason");
        why.append(el("summary",t("Warum dieser Treffer?","Why this match?")),el("p",hit.reason));
        why.open=hit.recommended;
        compare.append(why);
      }
      const visible=hit?Object.keys(hit.entries):Object.keys(state.fields);
      let shown=0;
      for(const k of visible){
        if(isArt(k))continue;
        const offer=hit?.entries[k],current=state.fields[k]||"",locked=locks.has(k);
        const same=offer&&offer.value===current&&!(offer.follow&&locked);
        if(same&&filter[1].checked)continue;
        shown++;
        const row=el("div",null,"mdField"),label=el("div"),value=el("div");
        const source=sourceName(offer?.source||state.sources[k]);
        const field=fieldLabel(k,state);
        label.append(el("strong",field));
        if(source)label.append(el("small",source));
        if(offer){
          const allowed=!locked||offer.follow;
          const selected=draft[k]&&draft[k].value===offer.value&&draft[k].source===offer.source;
          const tick=input("checkbox");tick.checked=!!selected;tick.disabled=!allowed||same;
          tick.setAttribute("aria-label",field);
          tick.onchange=()=>{
            if(tick.checked)draft[k]={...offer};else delete draft[k];
            countEdits();review();
          };
          row.append(tick);
          if(locked&&!offer.follow)value.append(el("small",t("Eigene Angabe geschützt","Manual entry protected")));
          if(!same)value.append(el("small",current?t("Bisher · ","Current · ")+current:t("Bisher leer","Currently empty")));
          value.append(el("p",offer.value));
          if(offer.follow)value.append(el("small",t("Bei Feed-Änderungen aktualisieren","Keep up with the feed")));
        }else{
          const control=["description","podcastSummary"].includes(k)?el("textarea"):input();
          control.value=manual[k]??draft[k]?.value??current;
          control.setAttribute("aria-label",field);control.maxLength=k==="description"?8000:2000;
          const [protect,tick]=check(t("Geschützt","Protected"),locked);
          tick.onchange=()=>{tick.checked?locks.add(k):locks.delete(k);countEdits()};
          control.oninput=()=>{
            manual[k]=control.value;
            if(control.value.trim()!==current){
              draft[k]={value:control.value,source:"manual"};
              tick.checked=true;locks.add(k);
            }else{
              delete draft[k];tick.checked=state.protected.includes(k);tick.onchange();
            }
            countEdits();review();
          };
          row.classList.add("mdManual");label.append(protect);value.append(control);
        }
        row.append(label,value);compare.append(row);
      }
      if(!state.podcast||!book.podcast?.subscriptionId){
        const pair=el("div",null,"mdPair");
        for(const k of ["audioCover","bookCover"]){
          const proposal=hit?.entries[k];
          if(hit&&!proposal)continue;
          const role=activeRole(k),box=el("div",null,"mdArtwork"),tag=el("strong",names[k]);
          box.append(tag);
          if(proposal){
            const [label,tick]=check(sourceName(proposal.source),draft[k]?.value===proposal.value);
            tick.disabled=locks.has(k);
            tick.onchange=()=>{
              if(tick.checked)draft[k]={...proposal};else delete draft[k];
              countEdits();review();
            };
            const images=el("div",null,"mdPreview");
            if(book.cover){
              const old=el("div");old.append(el("small",t("Bisher","Current")),cover(book,role));images.append(old);
            }
            const next=el("div");next.append(el("small",tr("Vorschlag")),picture(proposal.value,role));images.append(next);
            box.append(images,label);
            if(tick.disabled)box.append(el("small",t("Geschützt","Protected")));
            if(proposal.reason)box.append(el("small",proposal.reason));
          }else{
            const selected=draft[k];
            if(selected?.value)box.append(picture(selected.value,role));
            else if(book.cover&&!selected?.reset)box.append(cover(book,role));
            const file=input("file");file.accept="image/png,image/webp,image/jpeg";
            file.setAttribute("aria-label",names[k]);
            file.onchange=()=>run(async()=>{
              const f=file.files[0];if(!f)return;
              if(f.size>5*1024*1024)throw new Error(tr("Bitte ein Cover bis 5 MB wählen."));
              const url=await new Promise((ok,fail)=>{
                const r=new FileReader();r.onload=()=>ok(r.result);r.onerror=()=>fail(new Error(tr("Cover konnte nicht gelesen werden.")));r.readAsDataURL(f);
              });
              if(live()){draft[k]={value:url,source:"manual",upload:true};renderFields()}
            });
            box.append(file);
            if(state.artwork.includes(role))box.append(btn(t("Original wiederherstellen","Restore original"),()=>{
              draft[k]={reset:true};locks.delete(k);renderFields();
            }));
            const [lock,tick]=check(t("Geschützt","Protected"),locks.has(k));
            tick.onchange=()=>{tick.checked?locks.add(k):locks.delete(k);countEdits()};
            box.append(lock);
          }
          pair.append(box);shown++;
        }
        if(pair.childElementCount)compare.append(pair);
      }
      if(!shown)compare.append(el("p",t("Keine abweichenden Angaben.","All values match.")));
      review();countEdits();
    }
    function review(){
      previous.replaceChildren();
      if(!Object.keys(draft).length)return;
      previous.append(el("strong",t("Auswahl","Selection")));
      for(const [k,d] of Object.entries(draft)){
        const b=btn("",()=>{
          delete draft[k];delete manual[k];
          if(state.protected.includes(k))locks.add(k);else locks.delete(k);
          renderFields();
        },"mdRemove");
        b.append(el("span",names[k]+" · "+(sourceName(d.source)||t("Original","Original"))),el("span","×"));
        b.setAttribute("aria-label",t("Entfernen","Remove")+" · "+names[k]);previous.append(b);
      }
    }
    function commit(){
      if(!dirty||!state)return;
      return run(async()=>{
        const data={revision:state.revision,protected:[...locks],fieldSources:{},covers:{}};
        for(const [k,d] of Object.entries(draft)){
          if(d.follow){data.followFeed=true;continue}
          if(isArt(k))data.covers[activeRole(k)]=d.reset?null:d.upload?{data:d.value.split(",")[1]}:{url:d.value};
          else data[k]=d.value;
          if(k==="podcastSummary"&&d.source==="ai")data.summaryBasis=summaryBasis;
          data.fieldSources[k]=d.source;
        }
        saving=true;close.disabled=true;
        try{
          setStatus(t("Auswahl wird gespeichert …","Saving selection …"));
          await api(path,"POST",data);
          await load(true,t("Gespeichert. Rückgängig ist möglich.","Saved. You can undo this change."));
        }finally{saving=false}
      });
    }
    setStatus(t("Angaben werden geladen …","Loading details …"));
    return run(()=>load());
  }
  return {open,names};
})();
$("metaOpen").onclick=()=>{
  $("reader").querySelector(".more").open=false;
  metadataUI.open(detailBook);
};

// Keep the review scope, open titles and edited suggestions intact while a job is running.
async function aiStudio(){
  const t=(de,en)=>uiLanguage==="de"?de:en;
  clearTimeout(reviewPoll);
  const box=sheet(t("Metadaten & Prüfung","Metadata & review"),true);
  const layout=el("div",null,"mdLayout"),side=el("section",null,"mdLeft"),main=el("section",null,"mdRight");
  layout.append(side,main);box.append(layout);
  const live=()=>studio.open&&layout.isConnected;
  let state,history=[],tab="pending",version=0,wasRunning=false;
  const rows=new Map(),progress=el("progress"),job=el("span"),report=el("div",null,"mdProgress");
  const tabs=el("div",null,"mdTools"),search=input("search"),list=el("div",null,"mdGroups");
  report.setAttribute("role","status");progress.setAttribute("aria-label",tr("Bibliothek prüfen"));
  report.append(job,progress);
  const labels={pending:t("Offen","Pending"),applied:tr("Übernommene Änderungen"),manual:t("Manuell","Manual")};
  search.placeholder=t("Nach Titel filtern","Filter by title");search.setAttribute("aria-label",search.placeholder);
  search.oninput=render;main.append(report,tabs,search,list);
  const run=action(tr("Prüfung starten"),async()=>{
    run.disabled=true;
    try{await start()}catch(e){if(live()){run.disabled=false;failure(e)}}
  },"primary");
  let scope,changed,autoApply,checks;
  function setup(){
    const titles=books.filter(b=>b.category!=="podcast").sort((a,b)=>a.title.localeCompare(b.title,uiLanguage));
    scope=choices([["",t("Alle Bücher","All books")],...Object.entries(categories).filter(([k])=>titles.some(b=>b.category===k)),
      ...titles.map(b=>[String(b.id),b.title])],"");
    const fresh=check(t("Nur neue und geänderte Titel","Only new and changed titles"),true);
    changed=fresh[1];
    const automatic=check(tr("Eindeutige Ergänzungen automatisch übernehmen"),true);
    autoApply=automatic[1];
    side.append(el("h3",tr("Bibliothek prüfen")),labelControl(tr("Umfang"),scope),fresh[0],el("hr"));
    checks=Object.entries(state.checks).filter(([key])=>state.config.enabled||key!=="inventory").map(([key,title])=>{
      const [label,tick]=check(tr(title),true);tick.value=key;side.append(label);return tick;
    });
    side.append(el("hr"),automatic[0],run,el("small",state.config.enabled?
      [state.providers[state.config.provider],state.config.model].filter(Boolean).join(" · "):t("Katalogvergleich ohne KI","Catalogue matching without AI")),
      tool(tr("KI-Anbieter & Modell"),()=>aiSettings(state)));
  }
  async function start(){
    const selected=checks.filter(n=>n.checked).map(n=>n.value);
    if(!selected.length)throw Error(t("Wähle mindestens eine Prüfung.","Select a check."));
    await aiApi("run",{book:/^\d+$/.test(scope.value)?Number(scope.value):null,category:scope.value in categories?scope.value:null,
      changed:changed.checked,autoApply:autoApply.checked,checks:selected});
    if(!live())return;
    wasRunning=true;tab="pending";search.value="";await update();
  }
  function card(item){
    const row=el("div",null,"mdDecision");
    if(tab==="manual"){
      row.append(el("strong",item.fields.map(k=>metadataUI.names[k]||k).join(", ")),
        el("small",new Date(item.created*1000).toLocaleString(uiLanguage)));
      if(item.canUndo)row.append(tool(tr("Rückgängig"),async()=>{
        await api("web/admin/metadata/"+item.book+"/undo","POST",{change:item.id});await refresh();await update();
      }));
      return row;
    }
    const field=item.kind==="cover"?metadataUI.names[item.field+"Cover"]:(metadataUI.names[item.field]||tr(state.checks[item.kind]));
    row.append(el("strong",field),el("span",tr(item.reason)),el("small",tr(item.evidence)));
    const mutable=["metadata","series","names"].includes(item.kind);
    const value=item.field==="description"?el("textarea"):input();
    value.value=item.new;
    if(mutable){
      row.append(el("small",t("Bisher · ","Previous · ")+(item.old||"—")));
      if(item.state==="pending")row.append(labelControl(tr("Vorschlag"),value));
      else row.append(el("span",item.new));
    }else if(item.kind==="cover"){
      const candidate=el("img",null,"mdThumb "+item.field);
      candidate.alt=tr("Covervorschlag");candidate.referrerPolicy="no-referrer";candidate.loading="lazy";
      if(/^https:\/\//i.test(item.new))candidate.src=item.new;
      const b=books.find(b=>b.id===item.book);
      row.append(b&&item.state==="pending"?line(cover(b,item.field),candidate):candidate);
    }else row.append(el("span",books.find(b=>String(b.id)===item.new)?.title||item.new));
    async function decide(action){
      row.inert=true;
      try{
        await aiApi("review",{id:item.id,action,value:value.value});
        if(action!=="reject")await refresh();
        await update();
      }finally{row.inert=false}
    }
    row.append(item.state==="applied"?tool(tr("Rückgängig"),()=>decide("undo")):
      line(tool(tr("Übernehmen"),()=>decide("approve"),"primary"),tool(tr("Verwerfen"),()=>decide("reject"))));
    return row;
  }
  function render(){
    if(!state)return;
    const items={manual:history,pending:[],applied:[]};
    for(const s of state.suggestions)items[s.state]?.push(s);
    tabs.replaceChildren();
    for(const [key,title] of Object.entries(labels)){
      const b=action(title+" · "+items[key].length,()=>{tab=key;render()});
      b.setAttribute("aria-pressed",String(key===tab));tabs.append(b);
    }
    const term=search.value.toLocaleLowerCase().trim(),groups=new Map();
    for(const item of items[tab]){
      if(!item.title.toLocaleLowerCase().includes(term))continue;
      if(!groups.has(item.book))groups.set(item.book,[]);
      groups.get(item.book).push(item);
    }
    const current=new Set(),shown=new Set();
    for(const [id,items] of groups){
      const key=tab+":"+id,signature=JSON.stringify(items);
      current.add(key);
      const old=rows.get(key);
      if(old?.signature!==signature){
        const group=el("details"),head=el("summary"),b=books.find(b=>b.id===id);
        if(b)head.append(cover(b));
        head.append(el("strong",items[0].title),el("small",String(items.length)));
        group.append(head);
        if(b)group.append(tool(t("Im Editor öffnen","Open editor"),()=>{
          $("metadataDialog").addEventListener("close",()=>{if(live())update().catch(failure)},{once:true});
          return metadataUI.open(b);
        }));
        for(const item of items){
          const itemKey=tab+":"+item.id;
          const previous=old?.node.querySelector('[data-item="'+itemKey+'"]');
          const node=previous||card(item);
          node.dataset.item=itemKey;
          if(tab==="manual"&&!!node.querySelector("button")!==item.canUndo)node.replaceChildren(...card(item).childNodes);
          group.append(node);
        }
        group.open=old?old.node.open:shown.size===0;
        rows.set(key,{signature,node:group});
      }
      shown.add(rows.get(key).node);
    }
    for(const n of [...list.children])if(!shown.has(n))n.remove();
    for(const key of rows.keys())if(key.startsWith(tab+":")&&!current.has(key))rows.delete(key);
    let at=0;
    for(const n of shown){if(n!==list.children[at])list.insertBefore(n,list.children[at]||null);at++}
    if(!shown.size)list.append(el("p",term?t("Keine passenden Titel.","No matching titles."):
      tab==="pending"?t("Keine offenen Vorschläge.","No pending suggestions."):t("Noch keine Änderungen.","No changes yet.")));
  }
  function failure(e){
    if(!live())return;
    studioNote.textContent=e.message;
    if(wasRunning)reviewPoll=setTimeout(()=>update().catch(failure),8000);
  }
  async function update(){
    if(!live())return;
    const seq=++version;
    clearTimeout(reviewPoll);
    const [s,h]=await Promise.all([aiApi("state"),api("web/admin/metadata/history")]);
    if(seq!==version||!live())return;
    state=s;history=h;
    if(!scope)setup();
    studioNote.textContent="";
    const running=s.jobs.find(j=>j.state==="running"),last=running||s.jobs[0];
    run.disabled=!!running;report.hidden=!last;
    if(last){
      job.textContent=({running:tr("Prüfung läuft"),done:tr("Prüfung abgeschlossen"),failed:tr("Prüfung unterbrochen")}[last.state])+" · "+last.note;
      progress.hidden=!running;
      if(last.total){progress.max=last.total;progress.value=last.processed}else progress.removeAttribute("value");
    }
    render();
    const finished=wasRunning&&!running;wasRunning=!!running;
    if(running)reviewPoll=setTimeout(()=>update().catch(failure),4000);
    if(finished)await refresh();
  }
  studioNote.textContent=t("Prüfungen werden geladen …","Loading reviews …");
  await update().catch(failure);
}
