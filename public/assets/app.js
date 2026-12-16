const form=document.querySelector('#search-form');
const input=document.querySelector('#query');
const results=document.querySelector('#results');
const hero=document.querySelector('.hero');
const genreSection=document.querySelector('.section');
const navLinks=[...document.querySelectorAll('.bottom-nav a')];
const STORE={favorites:'aurora:favorites:v1',downloads:'aurora:downloads:v1'};

function el(tag,cls,text){
  const node=document.createElement(tag);
  if(cls) node.className=cls;
  if(text!==undefined) node.textContent=text;
  return node;
}
function iconMarkup(name,extraClass=''){
  const files={'search-x':'search','music-2':'audio-waveform','loader-circle':'loader-circle','heart':'heart','heart-filled':'heart','download':'download'};
  const file=files[name]||'audio-waveform';
  return '<img class="icon '+extraClass+'" src="/assets/icons/'+file+'.svg" alt="" aria-hidden="true">';
}
function readStore(key){
  try{const value=JSON.parse(localStorage.getItem(key)||'[]');return Array.isArray(value)?value:[];}
  catch{return [];}
}
function writeStore(key,value){
  try{localStorage.setItem(key,JSON.stringify(value));return true;}catch{return false;}
}
function trackKey(track){
  return track.id||[track.title,track.artist].map(v=>(v||'').toLocaleLowerCase()).join('::');
}
function externalLink(url,label,className='source-link'){
  if(!url)return null;
  try{
    const link=el('a',className,label);
    if(url.startsWith('/api/download/audius/')){
      if(!/^\/api\/download\/audius\/[A-Za-z0-9_-]{1,100}$/.test(url))return null;
      link.href=url;
    }else{
      const parsed=new URL(url);
      if(parsed.protocol!=='https:')return null;
      link.href=parsed.href;
    }
    link.target='_blank';link.rel='noopener noreferrer';
    return link;
  }catch{return null;}
}
function emptyState(title,description,icon='music-2'){
  const empty=el('div','empty');
  const visual=el('div','empty-icon');
  visual.innerHTML=iconMarkup(icon);
  empty.append(visual,el('h3','',title),el('p','',description));
  return empty;
}
function toggleFavorite(track){
  const saved=readStore(STORE.favorites);
  const key=trackKey(track);
  const exists=saved.some(item=>trackKey(item)===key);
  const next=exists?saved.filter(item=>trackKey(item)!==key):[track,...saved].slice(0,300);
  if(!writeStore(STORE.favorites,next))return false;
  return !exists;
}
function recordDownload(track,option){
  const history=readStore(STORE.downloads);
  history.unshift({track,option,at:Date.now()});
  writeStore(STORE.downloads,history.slice(0,100));
}
function renderTracks(items,mode='search',providerStatuses=[]){
  results.replaceChildren();
  results.setAttribute('aria-busy','false');
  if(mode==='search'&&providerStatuses.some(provider=>provider.status!=='needs_credentials')){
    const statusRow=el('div','provider-status');
    for(const provider of providerStatuses.filter(provider=>provider.status!=='needs_credentials')){
      const labels={ok:'работает','no_results':'без совпадений',needs_credentials:'нужен ключ',timeout:'тайм-аут',unavailable:'недоступен'};
      const chip=el('span','provider-chip provider-'+provider.status,(provider.name||'Источник')+' · '+(labels[provider.status]||'проверка'));
      statusRow.append(chip);
    }
    results.append(statusRow);
  }
  if(!items.length){
    const isFav=mode==='favorites';
    const isDownloads=mode==='downloads';
    results.append(emptyState(isFav?'Пока нет избранного':isDownloads?'Загрузок пока нет':'Ничего не найдено',
      isFav?'Нажимай на сердечко у понравившихся треков.':isDownloads?'Здесь появятся треки, которые ты открывал по ссылке скачивания.':'Попробуй изменить запрос или добавить имя исполнителя.',
      isFav?'heart':'search-x'));
    return;
  }
  for(const entry of items){
    const track=mode==='downloads'?entry.track:entry;
    if(!track)continue;
    const card=el('article','track-card');
    if(track.artwork_url){
      const image=el('img','track-art');image.src=track.artwork_url;image.alt='Обложка '+(track.title||'трека');image.loading='lazy';image.referrerPolicy='no-referrer';card.append(image);
    }else{
      const cover=el('div','track-art track-art-placeholder');cover.innerHTML=iconMarkup('music-2');card.append(cover);
    }
    const body=el('div','track-info');
    const top=el('div','track-title-row');
    top.append(el('h3','',track.title||'Без названия'));
    const fav=el('button','favorite-button');
    const saved=readStore(STORE.favorites).some(item=>trackKey(item)===trackKey(track));
    fav.type='button';fav.setAttribute('aria-label',saved?'Убрать из избранного':'В избранное');fav.setAttribute('aria-pressed',String(saved));
    fav.innerHTML=iconMarkup(saved?'heart-filled':'heart');
    fav.addEventListener('click',()=>{
      const active=toggleFavorite(track);
      fav.innerHTML=iconMarkup(active?'heart-filled':'heart');
      fav.classList.toggle('is-saved',active);
      fav.setAttribute('aria-pressed',String(active));
      fav.setAttribute('aria-label',active?'Убрать из избранного':'В избранное');
      if(mode==='favorites'&&!active)renderTracks(readStore(STORE.favorites),'favorites');
    });
    fav.classList.toggle('is-saved',saved);top.append(fav);body.append(top,el('p','',track.artist||'Неизвестный исполнитель'));
    if(mode==='downloads'&&entry.at){
      body.append(el('p','track-meta','Открыто: '+new Date(entry.at).toLocaleString()));
      const link=externalLink(entry.option?.url,'Открыть источник скачивания','download-link');if(link)body.append(link);
    }else{
      const sources=el('div','track-source-list');
      for(const source of track.sources||[]){const link=externalLink(source.url,source.name||'Источник');if(link)sources.append(link);}
      if(sources.childElementCount)body.append(el('p','track-meta','Найдено в источниках'),sources);
      for(const option of track.download_options||[]){
        const quality=option.lossless?'Lossless':(option.bitrate_kbps?option.bitrate_kbps+' kbps':'Высокое качество');
        const link=externalLink(option.url,'Скачать · '+quality,'download-link');
        if(link){link.addEventListener('click',()=>recordDownload(track,option));body.append(link);}
      }
    }
    card.append(body);results.append(card);
  }
}
let pageTransitionId=0;
function renderPage(page){
  const isHome=page==='home'||page==='search';
  hero.hidden=!isHome;genreSection.hidden=!isHome;
  if(page==='home'){results.replaceChildren(emptyState('Что будем искать?','Введи название трека или имя исполнителя.'));return;}
  if(page==='search'){input.focus({preventScroll:true});return;}
  if(page==='favorites'){renderTracks(readStore(STORE.favorites),'favorites');return;}
  if(page==='downloads'){renderTracks(readStore(STORE.downloads),'downloads');return;}
  if(page==='profile'){
    results.replaceChildren();
    const box=emptyState('Локальный профиль','Избранное и история загрузок хранятся на этом устройстве. Авторизация пока не подключена.','music-2');
    const clear=el('button','clear-local-data','Очистить локальные данные');
    clear.type='button';clear.addEventListener('click',()=>{
      localStorage.removeItem(STORE.favorites);localStorage.removeItem(STORE.downloads);
      setPage('profile');
    });
    box.append(clear);results.append(box);
  }
}
async function setPage(page){
  const transitionId=++pageTransitionId;
  navLinks.forEach(link=>link.classList.toggle('active',link.dataset.page===page));
  const panels=[hero,genreSection,results].filter(node=>node&&!node.hidden);
  const reduceMotion=window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if(!reduceMotion&&panels.length){
    await Promise.all(panels.map(node=>{
      const animation=node.animate(
        [{opacity:1,transform:'translate3d(0,0,0)'},{opacity:0,transform:'translate3d(0,9px,0)'}],
        {duration:150,easing:'cubic-bezier(.4,0,.2,1)',fill:'forwards'}
      );
      return animation.finished.catch(()=>{});
    }));
  }
  if(transitionId!==pageTransitionId)return;
  renderPage(page);
  if(!reduceMotion){
    const visible=[hero,genreSection,results].filter(node=>node&&!node.hidden);
    visible.forEach((node,index)=>{
      node.animate(
        [{opacity:0,transform:'translate3d(0,24px,0) scale(.975)'},{opacity:1,transform:'translate3d(0,0,0) scale(1)'}],
        {duration:380,delay:index*55,easing:'cubic-bezier(.16,1,.3,1)'}
      );
    });
  }
  if(page==='search')input.focus({preventScroll:true});
}
form.addEventListener('submit',async event=>{
  event.preventDefault();
  const query=input.value.trim();if(!query)return;
  navLinks.forEach(link=>link.classList.toggle('active',link.dataset.page==='search'));
  hero.hidden=false;genreSection.hidden=true;
  const loading=emptyState('Ищем музыку','Проверяем доступные источники…','loader-circle');
  loading.querySelector('.icon').classList.add('spin-icon');
  results.replaceChildren(loading);results.setAttribute('aria-busy','true');
  try{
    const response=await fetch('/api/search',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query})});
    if(!response.ok)throw new Error('Search failed: '+response.status);
    const data=await response.json();renderTracks(Array.isArray(data.results)?data.results:[],'search',Array.isArray(data.providers)?data.providers:[]);
  }catch{
    results.setAttribute('aria-busy','false');
    results.replaceChildren(emptyState('Не удалось выполнить поиск','Сервис временно недоступен. Попробуй ещё раз чуть позже.','search-x'));
  }
});
document.querySelectorAll('.chips button').forEach(button=>button.addEventListener('click',()=>{input.value=button.textContent.trim();form.requestSubmit();}));
navLinks.forEach(link=>{
  const page=link.getAttribute('href').replace('#','');
  link.dataset.page=page==='search-form'?'search':page;
  link.addEventListener('click',event=>{
    event.preventDefault();setPage(link.dataset.page);
    if(link.dataset.page==='search')setTimeout(()=>input.focus({preventScroll:true}),180);
  });
});
