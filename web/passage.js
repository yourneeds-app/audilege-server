"use strict";
// Keep the original EPUB location on every run of displayed text. The two
// reader modes use the same chapter model and create only local, inert markup.
const passageCache = new WeakMap();
const blockTags = new Set("p div section article aside figure figcaption blockquote h1 h2 h3 h4 h5 h6 ul ol li pre hr br table caption thead tbody tfoot tr th td dl dt dd".split(" "));
const inlineTags = new Set("em strong b i sup sub small ruby rt a img".split(" "));
let pageRuns = [], currentPassage = null, spokenPassage = null;

function epubLink(path, raw) {
  if (!raw || /^(?:[a-z][a-z\d+.\-]*:|\/|\\)/i.test(raw.trim())) return null;
  try {
    const url=new URL(raw,new URL(path.split("/").map(encodeURIComponent).join("/"),"https://epub.invalid/"));
    if(url.origin!=="https://epub.invalid")return null;
    const member=decodeURIComponent(url.pathname.slice(1));
    if(member.includes("\\")||member.split("/").some(part=>!part||part==="."||part===".."))return null;
    return {path:member,id:decodeURIComponent(url.hash.slice(1))};
  } catch { return null; }
}
function chapterModel(xml, path) {
  const doc = new DOMParser().parseFromString(xml,"application/xml");
  const body = doc.getElementsByTagNameNS("*","body")[0];
  if (!body || doc.getElementsByTagName("parsererror").length) throw Error("EPUB-Abschnitt konnte nicht gelesen werden.");
  const runs = [], anchors = new Map(), locations = new Map(), notes = new Map();
  let content = "";
  function visit(element, cfi, inherited, sentence) {
    let tag = element.localName.toLowerCase();
    if (["script","style","iframe","object","audio","video","foreignobject"].includes(tag) || element.hasAttribute("hidden")) return null;
    const id = element.getAttribute("id");
    const anchor = id ? path + "#" + id : inherited;
    const types = (element.getAttributeNS("http://www.idpf.org/2007/ops","type") || "").split(/\s+/);
    if (types.includes("storyteller:sentence-span")) sentence = anchor;
    if (tag==="image" && element.namespaceURI==="http://www.w3.org/2000/svg") tag="img";
    const branch = {tag:blockTags.has(tag)||inlineTags.has(tag)?tag:"span",children:[]};
    if(tag==="img"){
      branch.src=epubLink(path,element.getAttribute("src")||element.getAttribute("href")||element.getAttributeNS("http://www.w3.org/1999/xlink","href"));
      branch.alt=element.getAttribute("alt")||element.getAttribute("aria-label")||element.parentElement?.querySelector("title")?.textContent||"";
    }
    if(tag==="a"){
      branch.link=epubLink(path,element.getAttribute("href"));
      branch.footnote=types.includes("noteref")||element.getAttribute("role")==="doc-noteref";
    }
    if(id && !tag.match(/^(span|i|b|em|strong)$/))notes.set(anchor,{
      text:element.textContent.trim(),footnote:types.includes("footnote")||types.includes("endnote")||element.getAttribute("role")==="doc-footnote"
    });
    if(tag==="th"||tag==="td")for(const attr of ["rowspan","colspan","scope"]){
      const value=element.getAttribute(attr)||"";
      if((attr==="scope"&&["row","col","rowgroup","colgroup"].includes(value))||(attr!=="scope"&&/^[1-9]\d?$/.test(value)))branch[attr]=value;
    }
    locations.set(cfi,content.length);
    if (id) anchors.set(anchor,content.length);
    let children = 0;
    for (const child of element.childNodes) {
      if (child.nodeType === 1) {
        const item = visit(child,cfi+"/"+(++children*2),anchor,sentence);
        if (item) branch.children.push(item);
      } else if (child.nodeType === 3 || child.nodeType === 4) {
        const text = child.nodeValue;
        if (!text || (!text.trim() && /[\r\n]/.test(text) && (child.previousElementSibling===null || blockTags.has(child.previousElementSibling.localName)))) continue;
        const location = cfi + "/" + (children*2+1);
        const run = {text,location,anchor,sentence,start:content.length};
        locations.set(location,content.length);
        content += text; runs.push(run);branch.children.push(run);
      }
    }
    return branch;
  }
  const bodyStep = ([...doc.documentElement.children].indexOf(body)+1)*2;
  const tree = visit(body,"/"+bodyStep,"","");
  return {tree,runs,anchors,locations,content,notes,path};
}
async function getPassage(pub,index,book) {
  const sec=pub.sections[index];
  if (!sec.path || !["audilege","ebook"].includes(book.category)) return null;
  let chapters=passageCache.get(pub);
  if(!chapters){chapters=new Map();passageCache.set(pub,chapters);}
  let task=chapters.get(index);
  if(task)chapters.delete(index);
  else{
    const path=sec.path.split("/").map(encodeURIComponent).join("/");
    task=fetch("api/v1/epub/"+book.id+"/file/"+path+"?fileId="+pub.fileId).then(async response=>{
      if (!response.ok) throw Error(tr("Abschnitt konnte nicht geladen werden."));
      return chapterModel(await response.text(),sec.path);
    }).catch(()=>{
      if(chapters.get(index)===task)chapters.delete(index);
      if(current===book && publication===pub && chapter===index)message(tr("Originalformatierung konnte nicht geladen werden. Der Abschnitt wird als Text angezeigt."));
      return null;
    });
  }
  chapters.set(index,task);
  if(chapters.size>3)chapters.delete(chapters.keys().next().value);
  return task;
}
function passageRunIndex(runs,offset) {
  let lo=0,hi=runs.length;
  while(lo<hi){const mid=(lo+hi)>>>1;if(runs[mid].start<=offset)lo=mid+1;else hi=mid;}
  return Math.max(0,lo-1);
}
function passageRun(runs,offset) {return runs[passageRunIndex(runs,offset)];}
function cfiAt(offset) {
  const run=currentPassage && passageRun(currentPassage.runs,offset);
  return "epubcfi(/"+(publication.spineStep||6)+"/"+(2*(chapter+1))+"!"+
    (run ? run.location+":"+Math.min(run.text.length,Math.max(0,offset-run.start)) : "/4")+")";
}
function fromCfi(model,value) {
  if (!model || !value) return null;
  const match=/!((?:\/\d+(?:\[[^\]]*\])?)+)(?::(\d+))?\)$/.exec(value);
  if (!match) return null;
  const start=model.locations.get(match[1].replace(/\[[^\]]*\]/g,""));
  return start == null ? null : Math.min(model.content.length,start+Number(match[2]||0));
}
function cueAtOffset(offset) {
  if (!currentPassage) return 0;
  let last=0;
  for (const [i,cue] of cues.entries()) {
    const start=currentPassage.anchors.get(cue.anchor);
    if (start==null) continue;
    if(start>offset) break;
    last=i;
  }
  return last;
}
function renderPassage(root,model,paged) {
  const pub=publication,book=current;
  const live=[];
  if(!paged){
    root.lang=pub.language||"de";
    if(spokenPassage?.model===model && spokenPassage.timed===cues &&
       spokenPassage.first===root.firstChild && spokenPassage.anchors===anchorNodes){
      highlight();
      paintReaderNotes();
      return;
    }
    highlight(-1);
    anchorNodes=new Map();sentenceNodes=new Map();
    spokenPassage={model,runs:live,groups:new Map(),timed:cues,pauses:[],marked:null,lastSentence:null};
    for(let i=1;i<cues.length;i++){
      const a=cues[i-1],b=cues[i],at=model.anchors.get(b.anchor);
      if(a.path===b.path&&b.begin-a.end>=.1999&&at!=null)spokenPassage.pauses.push(at);
    }
  }
  function build(item) {
    if(item.text===undefined) {
      // Location and sentence IDs are recorded on the text run. Keep one
      // highlightable span per word instead of nesting it in an empty wrapper.
      if(item.tag==="span" && item.children.length===1 && item.children[0].text!==undefined)
        return build(item.children[0]);
      const node=document.createElement(item.tag);
      if(item.tag==="img"){
        node.alt=item.alt;
        if(item.src)node.src="api/v1/epub/"+encodeURIComponent(book.id)+"/file/"+item.src.path.split("/").map(encodeURIComponent).join("/")+"?fileId="+encodeURIComponent(pub.fileId);
        node.addEventListener("load",()=>{if(paged&&currentPassage===model&&isPaged())positionPage(pageOffset);},{once:true});
      }
      if(item.tag==="a" && item.link){
        const index=pub.sections.findIndex(s=>s.path===item.link.path);
        if(index!==-1){
          node.href="#";
          node.onclick=async event=>{
            event.preventDefault();event.stopPropagation();
            try{
              const target=await getPassage(pub,index,book);
              if(publication!==pub||!target)return;
              const key=item.link.path+"#"+item.link.id,offset=target.anchors.get(key)??0;
              const note=item.link.id&&target.notes.get(key);
              if(note&&(item.footnote||note.footnote)){
                sheet(tr("Fußnote")).append(el("p",note.text));return;
              }
              await locate(index,offset);
            }catch(e){hint(e);}
          };
        }
      }
      for(const attr of ["rowspan","colspan","scope"])if(item[attr])node.setAttribute(attr,item[attr]);
      for(const child of item.children)node.append(build(child));
      return node;
    }
    const node=document.createTextNode(item.text);live.push({start:item.start,node});
    if(!paged&&item.sentence){
      const group=spokenPassage.groups.get(item.sentence);
      const end=item.start+item.text.length;
      if(group)group.end=end;else spokenPassage.groups.set(item.sentence,{start:item.start,end});
    }
    if(paged || (!item.anchor&&!item.sentence))return node;
    const span=document.createElement("span");span.append(node);
    span.dataset.anchor=item.anchor;span.dataset.sentence=item.sentence;
    if(item.anchor)appendSpan(anchorNodes,item.anchor,span);
    if(item.sentence)appendSpan(sentenceNodes,item.sentence,span);
    return span;
  }
  root.replaceChildren(...model.tree.children.map(build));
  if(paged){pageContent=model.content;pageRuns=live;}
  else {
    spokenPassage.first=root.firstChild;
    spokenPassage.anchors=anchorNodes;
    // Group unaligned word spans with the nearest timed word in their sentence.
    // Never invent timestamps or bridge a sentence boundary.
    const timed=new Set(cues.map(c=>c.anchor));
    for(const group of sentenceNodes.values()){
      let previous=null;const prefix=[];
      for(const span of group){
        const key=span.dataset.anchor;
        if(timed.has(key)){previous=key;if(prefix.length)anchorNodes.get(key).push(...prefix.splice(0));}
        else if(key!==span.dataset.sentence && span.textContent.trim()){
          if(previous)anchorNodes.get(previous).push(span);else prefix.push(span);
        }
      }
    }
    highlight();
  }
  paintReaderNotes();
}
function appendSpan(map,id,span) {
  const existing=map.get(id);
  if(existing)existing.push(span);else map.set(id,[span]);
}
function makePassageRange(runs,from,to){
  const a=passageRun(runs,from),b=passageRun(runs,to);
  if(!a||!b||from>=to)return null;
  const range=new Range();
  range.setStart(a.node,Math.min(a.node.length,from-a.start));
  range.setEnd(b.node,Math.min(b.node.length,to-b.start));
  return range;
}
// Split only when a phrase boundary falls inside one original text run. Keep the
// live node offsets accurate so selections, notes and EPUB locations still agree.
function phraseRunBoundary(runs,offset){
  const index=passageRunIndex(runs,offset),run=runs[index],within=offset-run.start;
  if(within===0)return index;
  if(within<run.node.length){
    const node=run.node.splitText(within);
    runs.splice(index+1,0,{start:offset,node});
  }
  return index+1;
}
function markReadAlongPhrase(anchor){
  const state=spokenPassage;
  if(!state||state.model!==currentPassage
      ||state.timed!==cues||sentenceNodes.has(anchor))return false;
  const text=state.model.content;
  let at=state.model.anchors.get(anchor);
  const source=anchorNodes.get(anchor)?.[0]?.dataset.sentence;
  if(at==null)return false;
  while(at<text.length&&/\s/u.test(text[at]))at++;
  let bounds=state.groups.get(source);
  if(!bounds){
    bounds=state.lastSentence;
    if(!bounds||at<bounds.start||at>=bounds.end){
      if(!globalThis.Intl?.Segmenter)return false;
      state.segmenter??=new Intl.Segmenter(publication.language||uiLanguage,{granularity:"sentence"}).segment(text);
      const part=state.segmenter.containing(at);
      if(!part)return false;
      state.lastSentence=bounds={start:part.index,end:part.index+part.segment.length};
    }
  }
  const [from,to]=audilegePhraseBounds(text,bounds.start,bounds.end,at,state.pauses);
  if(state.marked?.from===from&&state.marked.to===to)return true;
  clearReadAlongPhrase();
  if(from>=to)return false;
  const first=phraseRunBoundary(state.runs,from),end=phraseRunBoundary(state.runs,to);
  const spans=[];
  let wrapped=false;
  for(let i=first;i<end;i++){
    const node=state.runs[i].node;
    let span=node.parentElement;
    if(span.tagName!=="SPAN"||span.childNodes.length!==1){
      span=document.createElement("span");
      node.before(span);span.append(node);wrapped=true;
    }
    span.classList.add("phraseCurrent");spans.push(span);
  }
  state.marked={from,to,spans};
  if(wrapped)paintReaderNotes();
  return true;
}
function clearReadAlongPhrase(){
  if(!spokenPassage?.marked)return;
  for(const span of spokenPassage.marked.spans)span.classList.remove("phraseCurrent");
  spokenPassage.marked=null;
}
