const form=document.querySelector('#search-form');
const input=document.querySelector('#query');
const results=document.querySelector('#results');

function el(tag,cls,text){
  const node=document.createElement(tag);
  if(cls) node.className=cls;
  if(text!==undefined) node.textContent=text;
  return node;
}
function iconMarkup(name,extraClass=''){
  const paths={"search-x":"<path d=\"m3 3 18 18\"/><circle cx=\"11\" cy=\"11\" r=\"8\"/><path d=\"m21 21-4.35-4.35\"/>","music-2":"<circle cx=\"8\" cy=\"18\" r=\"4\"/><path d=\"M12 18V2l8-2v16\"/><circle cx=\"16\" cy=\"16\" r=\"4\"/>","loader-circle":"<path d=\"M21 12a9 9 0 1 1-6.2-8.56\"/>"};
  return '<svg class="icon '+extraClass+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+(paths[name]||'')+'</svg>';
}
function externalLink(url,label,className='source-link'){
  if(!url) return null;
  try {
    const parsed=new URL(url);
    if(!['https:'].includes(parsed.protocol)) return null;
    const link=el('a',className,label);
    link.href=parsed.href;
    link.target='_blank';
    link.rel='noopener noreferrer';
    return link;
  } catch { return null; }
}
function render(items){
  results.replaceChildren();
  results.setAttribute('aria-busy','false');
  if(!items.length){
    const empty=el('div','empty');
    const icon=el('div','empty-icon');
    icon.innerHTML=iconMarkup('search-x');
    empty.append(icon,el('h3','','Ничего не найдено'),el('p','','Попробуй изменить запрос или добавить имя исполнителя.'));
    results.append(empty);
    return;
  }
  for(const track of items){
    const card=el('article','track-card');
    if(track.artwork_url){
      const image=el('img','track-art');
      image.src=track.artwork_url;
      image.alt='Обложка '+(track.title||'трека');
      image.loading='lazy';
      image.referrerPolicy='no-referrer';
      card.append(image);
    }else{
      const cover=el('div','track-art track-art-placeholder');
      cover.innerHTML=iconMarkup('music-2');
      card.append(cover);
    }
    const body=el('div','track-info');
    body.append(el('h3','',track.title||'Без названия'),el('p','',track.artist||'Неизвестный исполнитель'));
    const sources=el('div','track-source-list');
    for(const source of track.sources||[]){
      const link=externalLink(source.url,source.name||'Источник');
      if(link) sources.append(link);
    }
    if(sources.childElementCount){
      const sourceLabel=el('p','track-meta','Найдено в источниках');
      body.append(sourceLabel,sources);
    }
    const options=track.download_options||[];
    for(const option of options){
      const label=option.lossless?'Lossless':(option.bitrate_kbps?option.bitrate_kbps+' kbps':'Высокое качество');
      const link=externalLink(option.url,'Скачать · '+label,'download-link');
      if(link) body.append(link);
    }
    card.append(body);
    results.append(card);
  }
}
form.addEventListener('submit',async event=>{
  event.preventDefault();
  const query=input.value.trim();
  if(!query) return;
  const loading=el('div','empty');
  const icon=el('div','empty-icon');
  icon.innerHTML=iconMarkup('loader-circle','spin-icon');
  loading.append(icon,el('h3','','Ищем музыку'),el('p','','Проверяем доступные источники…'));
  results.replaceChildren(loading);
  results.setAttribute('aria-busy','true');
  try{
    const response=await fetch('/api/search',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({query})
    });
    if(!response.ok) throw new Error('Search failed: '+response.status);
    const data=await response.json();
    render(Array.isArray(data.results)?data.results:[]);
  }catch(error){
    results.setAttribute('aria-busy','false');
    const message=el('div','empty');
    message.append(el('h3','','Не удалось выполнить поиск'),el('p','','Сервис временно недоступен. Попробуй ещё раз чуть позже.'));
    results.replaceChildren(message);
  }
});
document.querySelectorAll('.chips button').forEach(button=>{
  button.addEventListener('click',()=>{
    input.value=button.textContent.trim();
    form.requestSubmit();
  });
});
document.querySelectorAll('.bottom-nav a').forEach(link=>{
  link.addEventListener('click',()=>{
    document.querySelectorAll('.bottom-nav a').forEach(item=>item.classList.toggle('active',item===link));
    if(link.getAttribute('href')==='#search-form'){
      setTimeout(()=>input.focus({preventScroll:true}),80);
    }
  });
});
