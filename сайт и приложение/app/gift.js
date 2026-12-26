(async()=>{
  'use strict';
  const el=id=>document.getElementById(id);
  const exit=el('close-gift');
  exit?.addEventListener('click',event=>{
    event.preventDefault();
    // The certificate can open in place, in a new tab, or directly from a message.
    const standalone=navigator.standalone||matchMedia('(display-mode: standalone)').matches;
    // A direct link may have a blank tab in its history.
    const canBack=window.navigation?.canGoBack ??
      (history.length>1&&(standalone||document.referrer.startsWith(location.origin+'/')));
    if(!canBack&&(standalone||history.length>1)){
      location.replace(exit.href);
      return;
    }
    // Some mobile browsers ignore close() or have no previous page.
    const fallback=setTimeout(()=>location.replace(exit.href),700);
    window.addEventListener('pagehide',()=>clearTimeout(fallback),{once:true});
    if(canBack) history.back();
    else window.close();
  },{once:true});
  const token=location.hash.slice(1);
  const rub=x=>Number(x).toLocaleString('ru-RU')+' ₽';
  async function get(mode) {
    if(!/^[\w-]{43}$/.test(token))throw Error('Откройте полную ссылку из сообщения.');
    const res=await fetch('/app/api-proxy.php?action=cert',{
      method:'POST',cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({mode,token})
    });
    const data=await res.json();
    if(!res.ok||!data.ok)throw Error(data.message||'Сертификат недоступен.');
    return data;
  }
  window.addEventListener('hashchange',()=>location.reload());
  window.addEventListener('pageshow',event=>{if(event.persisted)location.reload();});
  try{
    const {gift:g}=await get('gift_view');
    if(!/^ME-[A-F0-9]{16}$/.test(g.code))throw Error('Проверьте ссылку.');
    el('face').onerror=()=>{el('face').hidden=true;el('value').hidden=false;};
    el('value').textContent=rub(g.amount);
    el('face').src='gift-'+Number(g.amount)+'-front.jpg?v=47';
    el('face').alt='Подарочный сертификат '+rub(g.amount);
    el('name').textContent=g.name;
    el('wish').textContent=g.greeting;
    el('validity').textContent='Выпущен '+g.issued+' · до '+g.expires;
    el('balance').textContent=!g.balance?'Сертификат использован':g.expired?'Срок истёк':'Остаток · '+rub(g.balance);
    if(g.balance&&!g.expired) {
      el('qr').innerHTML=window.ClubQR.toSVG(g.code,{size:172,margin:4,light:'#ffffff'});
      el('code').textContent=g.code;
    }else el('download').hidden=true;
    el('notice').hidden=true;
    el('card').hidden=false;
    el('download').onclick=async()=>{
      const b=el('download');
      b.disabled=true;
      b.textContent='Готовим PDF…';
      try{
        const {pdf}=await get('gift_pdf');
        const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(pdf),x=>x.charCodeAt(0))],{type:'application/pdf'}));
        const a=document.createElement('a');
        a.href=url;a.download='Malesthetic.pdf';document.body.append(a);a.click();a.remove();
        setTimeout(()=>URL.revokeObjectURL(url),60000);
        b.textContent='Скачать PDF';
      }catch(_){b.textContent='Повторить загрузку PDF';}
      b.disabled=false;
    };
  }catch(err){el('notice').textContent=err.message||'Проверьте подключение и обновите страницу.';}
})();
