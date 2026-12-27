const $=id=>document.getElementById(id);
const NEXT={restaurant:{placed:'accepted',accepted:'preparing',preparing:'ready'},partner:{ready:'out for delivery','out for delivery':'delivered'}};
const el=(tag,text,parent)=>{const e=document.createElement(tag);e.textContent=text;parent.append(e);return e};
async function api(path,method='GET'){
  const r=await fetch(path,{method,headers:{'X-Staff-Key':$('key').value}}),j=await r.json();
  if(!r.ok)throw new Error(j.error||j.detail);
  return j;
}
async function refresh(){
  if(!$('key').value)return;
  try{
    const all=await api('/staff/orders'),role=$('role').value,chosen=$('shop').value;
    $('shop').hidden=role!=='restaurant';
    $('shop').replaceChildren();el('option','All restaurants',$('shop')).value='';
    for(const [id,name] of new Map(all.map(o=>[o.restaurant_id,o.restaurant])))el('option',name,$('shop')).value=id;
    $('shop').value=chosen;
    $('view').replaceChildren();
    const rows=all.filter(o=>NEXT[role][o.status]&&(role!=='restaurant'||!$('shop').value||o.restaurant_id===$('shop').value));
    if(!rows.length)el('p','No orders waiting.',$('view'));
    for(const o of rows){
      const c=el('div','',$('view'));c.className='card';
      el('b',o.order_id+' · '+o.restaurant+' · '+o.status,c);
      el('div',o.items.map(i=>i.quantity+' × '+i.name).join(', '),c);
      if(role==='partner')el('div',(o.address||'No address')+(o.payment==='cod'?' · collect ₹'+o.total:' · demo paid'),c);
      const to=NEXT[role][o.status];
      el('button','Mark '+to,c).onclick=async()=>{try{await api('/staff/orders/'+o.order_id+'?to='+encodeURIComponent(to),'POST')}catch(e){alert(e.message)}refresh()};
    }
  }catch(e){$('view').textContent=e.message}
}
$('key').onchange=$('role').onchange=$('shop').onchange=refresh;
setInterval(()=>{if(document.activeElement!==$('shop'))refresh()},4000);
