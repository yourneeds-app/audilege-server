"use strict";
let shelfPage="start",facetValue="",libraryLinks=[];
const facets={series:tr("Reihen"),tags:tr("Genres"),authors:tr("Autoren"),narrator:tr("Sprecher")};
function action(label,callback,cls=""){
  const b=el("button",label,cls);b.type="button";
  b.onclick=()=>Promise.resolve().then(callback).catch(hint);return b;
}
function labelControl(title,control){const label=el("label",title);label.append(control);return label;}
function choices(pairs,selected){
  const select=el("select");for(const [value,label] of pairs)select.add(new Option(label,value));select.value=selected;return select;
}
function catalogPage(name,value=""){
  resetShelf();shelfPage=name;facetValue=value;return home();
}
function facetLink(field,value,label=value){
  return action(label,()=>catalogPage(field,value),"facetLink");
}
const creditRole=/\s*\((Autor(?:in)?|Author|Sprecher(?:in)?|Narrator|Erzähler(?:in)?|Übersetzer(?:in)?|Translator)\)\s*$/i;
const authorRole=/^(Autor(?:in)?|Author)$/i;
const narratorRole=/^(Sprecher(?:in)?|Narrator|Erzähler(?:in)?)$/i;
function creditParts(name){
  return name.split(/(?<=\))\s*[,;]\s*/);
}

function creditedAuthors(book){
  return [...new Set(book.authors.flatMap(({name})=>{
    const parts=creditParts(name);
    if(!parts.some(part=>creditRole.test(part)))return [name.trim()];
    return parts.flatMap(part=>{
      const role=part.match(creditRole);
      return !role||authorRole.test(role[1])?[part.replace(creditRole,"").trim()]:[];
    });
  }).filter(Boolean))];
}
function creditedNarrator(book){
  const direct=book.metadata?.narrator?.trim();
  if(direct)return direct;
  return book.authors.flatMap(({name})=>creditParts(name)
    .filter(part=>narratorRole.test(part.match(creditRole)?.[1]||""))
    .map(part=>part.replace(creditRole,"").trim())).filter(Boolean).join(", ");
}
function appendAuthorLinks(container,book){
  creditedAuthors(book).forEach((author,index)=>{
    if(index)container.append(document.createTextNode(", "));
    container.append(facetLink("authors",author));
  });
}
function renderDetailFacets(book){
  $("author").replaceChildren();
  appendAuthorLinks($("author"),book);
  const series=book.metadata?.series;
  $("detailSeries").replaceChildren(...(series?[facetLink("series",series)]:[]));
  $("detailSeries").hidden=!series;
  const names=values(book,"narrator"),credit=$("detailNarrator");
  credit.replaceChildren();
  names.forEach((name,index)=>credit.append(index?", ":tr("Gelesen von")+" ",facetLink("narrator",name)));
  credit.hidden=!names.length;
}
let shelfPages={},pageScope="",searchAll=false;
function appendBookPage(grid,list,offset=0){
  const key=grid.dataset.pageKey??=String($("books").querySelectorAll(".grid").length);
  const limit=Math.max(offset+48,shelfPages[key]||0);
  for(const b of list.slice(offset,limit))grid.append(bookTile(b));
  if(list.length>limit){
    const next=action(tr("Weitere Titel anzeigen"),()=>{
      next.remove();shelfPages={...shelfPages,[key]:limit+48};
      appendBookPage(grid,list,limit);rememberRoute("shelf",null,null,true);
      grid.children[limit]?.querySelector("button")?.focus({preventScroll:true});
    });grid.append(next);
  }
}
function sectionHead(box,title,more){
  const header=el("div",null,"sectionHeading");header.append(el("h2",title));
  if(more)header.append(action(tr("Alle anzeigen"),more,"textButton"));box.append(header);
}
function values(b,field){
  if(field==="authors")return creditedAuthors(b);
  if(field==="narrator")return creditedNarrator(b).split(";").map(name=>name.trim()).filter(Boolean);
  return String(b.metadata?.[field]||"").split(field==="tags"?/[,;|]/:/[;]/).map(x=>x.trim()).filter(Boolean);
}
function fold(s){return String(s??"").normalize("NFKD").toLocaleLowerCase().replace(/[\u0300-\u036f]/g,"").replace(/ø/g,"o").replace(/ß/g,"ss");}
function collect(field,source=books){
  const groups=new Map();
  for(const b of source.filter(b=>b.category!=="podcast"))for(const value of new Set(values(b,field))){
    if(!groups.has(value))groups.set(value,[]);groups.get(value).push(b);
  }
  return groups;
}
function groupsInto(box,field,groups,limit=Infinity){
  const options=el("div",null,field==="series"?"facetList seriesList":"facetList");box.append(options);
  for(const [value,items] of [...groups].sort((a,b)=>byName.compare(a[0],b[0])).slice(0,limit)){
    const b=action("",()=>catalogPage(field,value));b.append(el("strong",value),el("small",String(items.length)));
    if(field==="series"){
      b.prepend(seriesCovers(seriesVolumes(items)));
    }
    options.append(b);
  }
}
function seriesVolumes(items){
  const volumes=new Map(),finished=b=>b.played||b.readingProgress>=100;
  for(const book of items){
    const volume=String(book.metadata?.volume??"").trim().replace(",",".");
    const key=volume&&Number.isFinite(Number(volume))?Number(volume):book.title.toLocaleLowerCase();
    const previous=volumes.get(key);
    if(!previous||Number(finished(book))>Number(finished(previous))
        ||(finished(book)===finished(previous)&&book.readingProgress>previous.readingProgress))volumes.set(key,book);
  }
  return [...volumes.values()].sort((a,b)=>volumeOrder(a.metadata?.volume,b.metadata?.volume)||byName.compare(a.title,b.title));
}
function seriesCovers(items,lead){
  const stack=el("span",null,"seriesStack");stack.setAttribute("aria-hidden","true");
  const ordered=[...new Set([lead,...items].filter(Boolean))];
  const illustrated=ordered.filter(book=>book.cover);
  const visible=(illustrated.length?illustrated:ordered).slice(0,3);
  for(const [index,book] of visible.entries()) {
    const art=cover(book);
    art.style.setProperty("--stack-offset",index);
    stack.prepend(art);
  }
  return stack;
}
function continueSeries(box,excluded){
  const rows=[];
  for(const [name,items] of collect("series")){
    const volumes=seriesVolumes(items);
    const current=volumes.find(b=>!b.played&&b.readingProgress>0&&b.readingProgress<100);
    const completed=volumes.findLastIndex(b=>b.played||b.readingProgress>=100);
    const next=current||(completed>=0?volumes[completed+1]:null);
    if(next&&!excluded.has(next.id))rows.push({name,volumes,next});
  }
  if(!rows.length)return;
  const section=el("section",null,"homeSeries");
  sectionHead(section,tr("Serie fortsetzen"),()=>catalogPage("series"));
  const grid=el("div",null,"seriesList");section.append(grid);
  for(const row of rows.sort((a,b)=>byName.compare(a.name,b.name)).slice(0,6)){
    const button=action("",()=>openReader(row.next,true));
    const text=el("span");text.append(el("strong",row.name),el("small",row.next.title));
    button.append(seriesCovers(row.volumes,row.next),text);grid.append(button);
  }
  box.append(section);
}
function globalResults(box,term){
  const tokens=fold(term).trim().split(/\s+/),matches=(...parts)=>tokens.every(t=>fold(parts.join(" ")).includes(t));
  let count=0;
  const scoped=category&&!searchAll;
  const source=scoped?books.filter(b=>inLibraryCategory(b,category)):books;
  if(category){
    const scope=$("categories");
    for(const [label,all] of [[categories[category],false],[tr("Überall"),true]]){
      const choice=action(label,()=>{searchAll=all;renderShelf();rememberRoute("shelf",null,null,true);});
      choice.setAttribute("aria-pressed",String(searchAll===all));scope.append(choice);
    }
  }
  const hits=source.filter(b=>matches(b.title,...creditedAuthors(b),creditedNarrator(b),b.metadata?.series,b.metadata?.tags,b.metadata?.isbn,b.podcast?.show,b.podcast?.creator));
  const titles=filteredEditions(hits,!scoped).sort(compareBooks);
  for(const [heading,items] of [[tr("Titel"),titles.filter(b=>b.category!=="podcast")],[tr("Podcastfolgen"),titles.filter(b=>b.category==="podcast")]]){
    if(!items.length)continue;count+=items.length;sectionHead(box,heading);const grid=el("div",null,"grid");box.append(grid);appendBookPage(grid,items);
  }
  for(const [field,heading] of Object.entries(facets)){
    const groups=[...collect(field,source)].filter(([v])=>matches(v));if(!groups.length)continue;
    count+=groups.length;sectionHead(box,heading);groupsInto(box,field,groups);
  }
  const shows=scoped&&category!=="podcast"?[]:subscriptions.filter(s=>matches(s.show,s.creator));
  if(shows.length){count+=shows.length;sectionHead(box,tr("Sendungen"));for(const s of shows)box.append(action(s.show,()=>{resetShelf();openPodcastFolder(s.key);}));}
  const n=el("p",count?count+tr(" Treffer"):tr("Keine passenden Titel gefunden."),"muted");n.setAttribute("role","status");box.prepend(n);
}
function renderStart(box){
  const recent=books.filter(unfinishedActivity)
    .sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt)).slice(0,13);
  const labels={read:[tr("Zuletzt gelesen"),tr("Weiterlesen")],listen:[tr("Zuletzt gehört"),tr("Weiterhören")],along:[tr("Zuletzt mitgelesen"),tr("Weiter mitlesen")]};
  for(const [index,book] of recent.entries()){
    const mode=book.resumeMode,hero=index===0,card=action("",()=>resumeBook(book),hero?"homeFeature":"homeSmall");
    const art=cover(book,mode==="listen"?"audio":"book");
    const info=el("span",null,"homeInfo"),percent=Math.round(book.readingProgress)+" %";
    if(hero){
      const [eyeline,cta]=labels[mode]||[tr("Zuletzt geöffnet"),tr("Fortsetzen")];
      info.append(el("small",eyeline),el("strong",book.title),el("span",book.podcast?.show||creditedAuthors(book).join(", ")));
      const progress=el("progress");progress.max=100;progress.value=book.readingProgress;progress.setAttribute("aria-label",tr("Fortschritt"));
      const chapter=book.category!=="podcast"&&book.resumeChapter>0?tr("Kapitel {n}").replace("{n}",book.resumeChapter):"";
      info.append(progress,el("small",[chapter,percent,mode==="listen"&&Number.isFinite(book.remainingSeconds)?tr("Noch {time}").replace("{time}",clock(book.remainingSeconds)):""].filter(Boolean).join(" · ")),el("span",cta,"homeCTA"));
      card.append(info,art);box.append(card);
      applyArtworkColors(card,art);
      if(book.category==="audilege"){
        const modes=el("div",null,"modeTabs");
        for(const other of ["read","listen","along"].filter(m=>m!==mode))modes.append(action(modeLabels[other],()=>openReader(book,true,other)));
        box.append(modes);
      }
      if(recent.length>1){sectionHead(box,tr("Auch angefangen"));box.append(el("div",null,"homeStarted"));}
    }else{
      info.append(el("strong",book.title),el("small",[modeLabels[mode],percent].filter(Boolean).join(" · ")));
      card.append(art,info);box.lastElementChild.append(card);
    }
  }
  const excluded=new Set(recent.map(b=>b.id));
  const picks=el("div",null,"homeColumns");
  const waiting=queuePreview.filter(i=>i.id!==recent[0]?.id).slice(0,3);
  if(waiting.length){
    const queue=el("section");sectionHead(queue,tr("Als Nächstes"),()=>queuePage());
    for(const i of waiting){
      const book=books.find(b=>b.id===i.id);
      const link=action(i.title,()=>book?openReader(book,true):queuePage(),"homeQueueTitle");
      if(book)link.prepend(cover(book));
      queue.append(link);
      excluded.add(i.id);
    }
    picks.append(queue);
  }
  continueSeries(picks,excluded);
  if(picks.children.length)box.append(picks);
  const newest=groupEditions(books).filter(b=>b.category!=="podcast"&&!excluded.has(b.id)).sort((a,b)=>(b.addedAt||"").localeCompare(a.addedAt||"")||b.id-a.id).slice(0,3);
  const columns=el("div",null,"homeColumns");
  if(newest.length){
    const shelf=el("section");sectionHead(shelf,tr("Neu im Regal"),()=>catalogPage("library"));
    const tiles=el("div",null,"homeBooks");newest.forEach(b=>tiles.append(bookTile(b)));shelf.append(tiles);columns.append(shelf);
  }
  const feeds=new Set(subscriptions.map(s=>s.key)),seen=new Set();
  const episodes=books.filter(b=>feeds.has(b.podcast?.key)&&!excluded.has(b.id)&&!b.played&&b.readingProgress<100)
    .sort((a,b)=>(b.podcast.published||0)-(a.podcast.published||0))
    .filter(b=>!seen.has(b.podcast.key)&&seen.add(b.podcast.key)).slice(0,3);
  if(episodes.length){
    const podcasts=el("section");sectionHead(podcasts,tr("Neue Podcastfolgen"),()=>openPodcastFolder());
    for(const b of episodes){
      const row=action("",()=>openReader(b,true,"listen"),"episodeRow"),label=el("span");
      label.append(el("strong",b.title),el("small",b.podcast.show));row.append(cover(b),label);podcasts.append(row);
    }
    columns.prepend(podcasts);
  }
  if(columns.children.length)box.append(columns);
  if(!box.children.length)box.append(el("p",tr("Deine Bibliothek ist leer.")));
}
function updateSearchVisibility(){
  const librarySearch = shelfPage==="library" && !discovering && !podcastFilter;
  $("globalTools").hidden = $("shelf").hidden || !(shelfPage==="start" || librarySearch);
}
function renderCollection(){
  updateSearchVisibility();
  if ($("globalTools").hidden) $("bookSearch").value="";
  const term=$("bookSearch").value.trim(),box=$("books");
  const sortKey="audilege-sort:"+[shelfPage,category,podcastFilter,facetValue,Boolean(term),discovering].join("/");
  if(!term)searchAll=false;
  const scope=JSON.stringify([sortKey,term,searchAll,$("shelfStatus").value]);
  if(pageScope!==null&&scope!==pageScope)shelfPages={};
  pageScope=scope;
  const seriesDetail=shelfPage==="series"&&Boolean(facetValue);
  $("shelfSort").querySelector('[value="series"]').textContent=tr(seriesDetail?"Band aufsteigend":"Reihe A–Z");
  $("shelfSort").querySelector('[value="seriesDesc"]').textContent=tr(seriesDetail?"Band absteigend":"Reihe Z–A");
  const podcast=category==="podcast";
  $("shelfSort").querySelector('[value="author"]').textContent=tr(podcast?"Podcast A–Z":"Autor A–Z");
  $("shelfSort").querySelector('[value="authorDesc"]').textContent=tr(podcast?"Podcast Z–A":"Autor Z–A");
  if($("shelfSort").dataset.key!==sortKey){$("shelfSort").dataset.key=sortKey;$("shelfSort").value=localStorage.getItem(sortKey)||(shelfPage==="series"&&facetValue?"series":localStorage.getItem("audilege-sort"))||"new";}
  $("shelfSort").onchange=()=>{localStorage.setItem(sortKey,$("shelfSort").value);shelfPages={};renderShelf();rememberRoute("shelf",null,null,true);};
  const custom=term||shelfPage==="start"||shelfPage in facets||discovering;
  const startPage=shelfPage==="start"&&!term;
  $("shelf").classList.toggle("startPage",startPage);
  $("shelfTitle").hidden=startPage;
  $("startNav").setAttribute("aria-current",shelfPage==="start"&&!term?"page":"false");
  for(const key of Object.keys(facets))$(key+"Nav").setAttribute("aria-current",shelfPage===key&&!term?"page":"false");
  $("libraryNav").setAttribute("aria-current",!custom?"page":"false");
  $("shelfStatus").hidden=shelfPage!=="library"||discovering;
  $("shelfSort").hidden=!term&&(shelfPage==="start"||shelfPage in facets&&!facetValue);
  $("showSeries").parentElement.hidden=!term&&(category==="podcast"||shelfPage in facets&&!facetValue);
  if(!custom)return false;
  $("resume").replaceChildren();$("resume").hidden=true;$("categories").replaceChildren();box.replaceChildren();
  renderSidebarCategories(availableShelfCategories());
  $("folderBack").hidden=!term&&(shelfPage==="start"||shelfPage==="library"&&!discovering);
  if(term){$("shelfTitle").textContent=tr("Suchergebnisse");globalResults(box,term);return true;}
  if(shelfPage in facets){
    const groups=collect(shelfPage);$("shelfTitle").textContent=facetValue||facets[shelfPage];
    if(facetValue){
      const items=[...(groups.get(facetValue)||[])];
      items.sort(compareBooks);
      if(!items.length&&groups.size)box.append(el("p",tr("Keine passenden Titel gefunden."),"empty"));
      const grid=el("div",null,"grid");box.append(grid);appendBookPage(grid,groupEditions(items));
      if(shelfPage==="series")for(const link of libraryLinks.filter(x=>x.kind==="gap"&&items.some(b=>b.id===x.book)))box.append(el("p",tr("Fehlender Band: ")+link.target));
    }else groupsInto(box,shelfPage,groups);
    if(!groups.size)box.append(el("p",tr("Noch keine Einträge vorhanden.")));return true;
  }
  if(discovering){
    $("shelfTitle").textContent=tr("Entdecken");
    const fresh=books.filter(b=>!b.updatedAt&&b.category!=="podcast");
    const next=fresh.filter(b=>b.metadata?.series&&Number(b.metadata.volume)>0&&books.some(p=>p.metadata?.series===b.metadata.series&&p.readingProgress>=99&&Number(p.metadata.volume)+1===Number(b.metadata.volume)));
    for(const [label,items] of [[tr("Zuletzt hinzugefügt"),books.filter(b=>b.category!=="podcast").sort((a,b)=>b.id-a.id).slice(0,6)],[tr("Nächster Band"),next],[tr("Noch nicht begonnen"),fresh.sort(compareBooks)]]){
      if(!items.length)continue;sectionHead(box,label);const grid=el("div",null,"grid");box.append(grid);appendBookPage(grid,groupEditions(items));
    }
    return true;
  }
  renderStart(box);return true;
}

$("shelfStatus").onchange=()=>{renderShelf();rememberRoute("shelf",null,null,true);};
$("showSeries").checked=localStorage.getItem("audilege-show-series")==="true";
$("showSeries").onchange=()=>{
  localStorage.setItem("audilege-show-series",String($("showSeries").checked));renderShelf();
};
const globalTools=el("div",null,"globalTools");globalTools.id="globalTools";
const search=$("bookSearch");globalTools.append(search);document.querySelector("main.page").prepend(globalTools);
const navIcons={startNav:[tr("Start"),"⌂"],seriesNav:[tr("Reihen"),"▤"],tagsNav:[tr("Genres"),"◇"],authorsNav:[tr("Autoren"),"♙"],settingsNav:[tr("Einstellungen"),"⚙"],profileNav:[tr("Server & Profil"),"▣"],versionNav:[tr("Info & Updates"),"ⓘ"]};
const start=action(tr("Start"),()=>catalogPage("start"));start.id="startNav";$("libraryNav").before(start);
for(const [key,label] of Object.entries(facets)){const b=action(label,()=>catalogPage(key));b.id=key+"Nav";$("categoryNav").append(b);}
const versionButton=action("",async()=>{await leaveReader();show("settingsView");$("infoPanel").open=true;});versionButton.id="versionNav";$("settingsNav").after(versionButton);
for(const [id,[label,symbol]] of Object.entries(navIcons)){
  const b=$(id);b.title=label;b.setAttribute("aria-label",label);b.dataset.symbol=symbol;
}
for(const b of [$("libraryNav"),$("statsNav"),$("usersNav"),$("discoverNav")]){b.title=b.textContent;b.setAttribute("aria-label",b.textContent);}
search.oninput=()=>{if(!globalTools.hidden){renderShelf();rememberRoute("shelf",null,null,true);}};
document.addEventListener("keydown",e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"&&!$("shell").hidden&&!globalTools.hidden&&!$("mainPage").inert&&!document.querySelector("dialog[open]")){
    e.preventDefault();search.focus();search.select();
  }
  if(e.key==="Escape"&&document.activeElement===search){search.value="";renderShelf();rememberRoute("shelf",null,null,true);}
});
$("folderBack").onclick=()=>{
  if(search.value){search.value="";renderShelf();rememberRoute("shelf",null,null,true);return;}
  if(history.state?.audilegeDepth>0){history.back();return;}
  if(facetValue)facetValue="";else resetShelf();
  renderShelf();rememberRoute("shelf",null,null,true);
};
