const CITIES=['Bengaluru','Mumbai','Delhi','Hyderabad','Chennai','Pune'];
const CUISINES=['South Indian','North Indian','Chinese','Street Food','Healthy','Seafood','Biryani','Desserts'];
const ICON={'South Indian':'🥞','North Indian':'🍛','Chinese':'🥡','Street Food':'🌮','Healthy':'🥗','Seafood':'🦐','Biryani':'🍲','Desserts':'🍨'};
const $=id=>document.getElementById(id);
let token=sessionStorage.getItem('token'), me=null, filter={q:'',cuisine:'',sort:'rating'}, drawn=0;

function h(tag,props={},...kids){const e=Object.assign(document.createElement(tag),props);e.append(...kids.filter(x=>x!==null&&x!==false));return e}
function toast(msg){$('toast').textContent=msg;$('toast').hidden=false;clearTimeout(toast.t);toast.t=setTimeout(()=>$('toast').hidden=true,4000)}
const guard=f=>async(...a)=>{try{await f(...a)}catch(e){toast(e.message)}};
const button=(text,fn,cls='')=>h('button',{textContent:text,className:cls,type:'button',onclick:guard(fn)});
const line=(text,cls='')=>h('div',{textContent:text,className:cls});

async function api(path,method='GET',body){
  const r=await fetch(path,{method,headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:body&&JSON.stringify(body)});
  const j=await r.json().catch(()=>({}));
  if(r.status===401){token=null;sessionStorage.clear();login();throw new Error('Please log in')}
  if(!r.ok)throw new Error(j.error||(typeof j.detail==='string'?j.detail:'Request failed'));
  return j;
}
async function load(){
  me=await api('/me');
  $('count').textContent=me.cart.items.reduce((n,i)=>n+i.quantity,0);
  if(me.profile)$('city').value=me.profile.city;
}
function login(){
  const name=h('input',{placeholder:'Name',autocomplete:'username'}),pass=h('input',{placeholder:'Password (8+ characters)',type:'password'});
  const enter=async path=>{const j=await api('/'+path,'POST',{name:name.value,password:pass.value});token=j.token;sessionStorage.setItem('token',token);await render()};
  $('view').replaceChildren(h('form',{className:'card',onsubmit:e=>{e.preventDefault();guard(enter)('login')}},
    h('h2',{textContent:'Welcome to Twiggy'}),name,pass,h('button',{textContent:'Log in'}),' ',button('Sign up',()=>enter('signup'),'ghost')));
}
const saveProfile=p=>api('/profile','PUT',p);

function tile(cuisine){
  const box=h('div',{className:'tile',textContent:ICON[cuisine]||'🍽️'});
  const img=h('img',{alt:cuisine,onload:()=>box.replaceChildren(img)});
  img.src='/images/'+cuisine.toLowerCase().replaceAll(' ','-')+'.svg';
  return box;
}
async function home(){
  const grid=h('div',{className:'grid'});
  const list=async()=>{
    const n=++drawn,rows=await api('/restaurants?'+new URLSearchParams(filter));
    if(n!==drawn)return;
    grid.replaceChildren(...rows.map(r=>h('a',{className:'card'+(r.open?'':' closed'),href:'#/r/'+r.id},
      tile(r.cuisine),h('h3',{textContent:r.name}),
      h('span',{className:'tag',textContent:'★ '+r.rating+(r.review_count?' · '+r.review_count+' reviews':' · listed score')}),' '+(r.open?r.eta_minutes+' min':'Closed now'),
      line(r.cuisine+' · from ₹'+r.from_price,'muted'))));
    if(!rows.length)grid.replaceChildren(line('No restaurant matches. Try another search.'));
  };
  const search=h('input',{placeholder:'Search restaurants or dishes',value:filter.q,oninput:e=>{filter.q=e.target.value;guard(list)()}});
  const sort=h('select',{onchange:e=>{filter.sort=e.target.value;guard(list)()}},
    ...[['rating','Top rated'],['time','Fastest'],['price','Lowest price']].map(([v,t])=>h('option',{value:v,textContent:t})));
  sort.value=filter.sort;
  const chips=h('div',{className:'chips'},...['',...CUISINES].map(c=>button(c||'All',()=>{filter.cuisine=c;return render()},filter.cuisine===c?'':'ghost')));
  $('view').replaceChildren(h('div',{className:'hero'},h('h1',{textContent:'Hungry? Order in '+me.profile.city}),search),chips,
    h('div',{className:'row'},h('h2',{textContent:'Restaurants'}),sort),grid);
  await list();
}
async function setQty(id,quantity){await api('/cart','PUT',{dish_id:id,quantity});await render()}
const stepper=(id,q)=>h('span',{},button('−',()=>setQty(id,q-1),'ghost'),' '+q+' ',button('+',()=>setQty(id,q+1),'ghost'));

async function restaurant(id){
  const {restaurant:r,dishes,reviews,review_average,review_count}=await api('/restaurants/'+id+'/menu');
  const inCart=Object.fromEntries(me.cart.items.map(i=>[i.dish_id,i.quantity]));
  $('view').replaceChildren(h('h1',{textContent:r.name}),line('★ '+(review_count?review_average:r.rating)+' · '+(review_count?review_count+' customer reviews':'listed score')+' · '+r.cuisine+' · '+r.open_hours+(r.open?'':' · Closed now'),'muted'),
    ...dishes.map(d=>{
      let action=stepper(d.id,inCart[d.id]||0);
      if(!inCart[d.id])action=button('Add',async()=>{
        try{await setQty(d.id,1)}catch(e){
          if(!e.message.includes('another restaurant')||!confirm('Your cart has food from another restaurant. Start a new cart?'))throw e;
          await api('/cart','DELETE');await setQty(d.id,1)}});
      if(d.blocked){action=h('button',{textContent:'Unavailable',disabled:true})}
      return h('div',{className:'card row'+(d.blocked?' closed':'')},h('div',{},h('b',{textContent:(d.veg_type==='veg'?'🟢 ':d.veg_type==='egg'?'🟡 ':'🔴 ')+d.name}),
        line('₹'+d.price+' · ★ '+d.rating+' · '+d.eta_minutes+' min · spice '+d.spice_level+'/5'),
        line(d.blocked||(d.allergens.length?'Contains: '+d.allergens.join(', '):'No listed allergens'),'muted')),action);
    }),h('h3',{textContent:review_count?'Customer reviews · '+review_count:'Customer reviews'}),...(reviews.length?reviews.map(v=>line('★ '+v.rating+'  '+v.text,'card')):[line('No reviews yet.','muted')]));
}
async function cart(){
  const c=me.cart;
  if(!c.items.length){$('view').replaceChildren(h('h2',{textContent:'Your cart is empty'}),h('a',{href:'#/',textContent:'Browse restaurants'}));return}
  const address=h('input',{placeholder:'Delivery address',size:40,value:sessionStorage.getItem('address')||''});
  const over=me.profile.budget&&c.total>me.profile.budget;
  const coupon=h('input',{placeholder:'Coupon: TWIGGY50 or WELCOME10'});
  const {online}=await api('/pay/config');
  const payment=h('select',{},h('option',{value:'cod',textContent:'Cash on delivery'}),online?h('option',{value:'razorpay',textContent:'Pay online (UPI, card)'}):h('option',{value:'upi_demo',textContent:'UPI (demo, no money moves)'}));
  $('view').replaceChildren(h('h2',{textContent:'Your cart'}),
    ...c.items.map(i=>h('div',{className:'card row'},line(i.name+' · ₹'+i.price*i.quantity),stepper(i.dish_id,i.quantity))),
    h('div',{className:'card'},h('h3',{textContent:'To pay: ₹'+c.total}),line(over?'Over your budget':'','muted'),address,' ',coupon,' ',payment,' ',
      button('Place order',async()=>{
        if(!address.value.trim())throw new Error('Enter your delivery address');
        sessionStorage.setItem('address',address.value);
        const q=await api('/preview?coupon='+encodeURIComponent(coupon.value),'POST');
        if(!confirm((q.discount?'Coupon saves ₹'+q.discount+'. ':'')+(payment.value==='upi_demo'?'Demo-pay':payment.value==='cod'?'Order':'Pay')+' ₹'+q.total+', about '+q.eta_minutes+' min?'))return;
        const big=q.needs_large_order_confirmation;
        if(big&&!confirm('This is over ₹2000. Are you sure?'))return;
        if(payment.value==='razorpay'){
          const p=await api('/pay/start','POST',{confirmation_code:q.confirmation_code,large_order_confirmed:big,address:address.value});
          if(!window.Razorpay)await new Promise((ok,no)=>document.head.append(h('script',{src:'https://checkout.razorpay.com/v1/checkout.js',onload:ok,onerror:()=>no(new Error('Could not load the payment page'))})));
          const checkout=new Razorpay({key:p.key_id,order_id:p.razorpay_order_id,amount:p.amount,currency:'INR',name:'Twiggy',description:'Food order',
            modal:{ondismiss:()=>toast('Payment cancelled. No order was placed.')},handler:async r=>{
            try{await api('/pay/verify','POST',r);location.hash='#/orders'}catch(e){alert(e.message)}
            await render()}});
          checkout.on('payment.failed',r=>toast(r.error?.description||'Payment failed. No order was placed.'));
          checkout.open();
          return;
        }
        await api('/approve','POST',{confirmation_code:q.confirmation_code,large_order_confirmed:big,address:address.value,payment:payment.value});
        location.hash='#/orders';
      })));
}
const STAGES=['placed','accepted','preparing','ready','out for delivery','delivered'];
let riders={}, signature='';
const sign=()=>JSON.stringify(me.orders.map(o=>[o.order_id,o.status,o.review]));
const between=o=>o.rider_location||[0,1].map(i=>o.from[i]+(o.to[i]-o.from[i])*o.progress);
function reviewForm(o){
  const rating=h('select',{},...[5,4,3,2,1].map(n=>h('option',{textContent:n}))),text=h('input',{placeholder:'Write a review'});
  return h('div',{},rating,' ',text,' ',button('Send review',async()=>{await api('/orders/'+o.order_id+'/review','POST',{rating:+rating.value,text:text.value});await render()}));
}
async function orders(){
  riders={};signature=sign();const maps=[];
  $('view').replaceChildren(h('h2',{textContent:'Your orders'}),...(me.orders.length?me.orders:[null]).map(o=>{
    if(!o)return line('No orders yet.');
    const at=STAGES.indexOf(o.status),live=at>=0&&o.status!=='delivered'&&o.from;
    const map=live&&window.L&&h('div',{className:'map'});
    if(map)maps.push([map,o]);
    return h('div',{className:'card'},h('b',{textContent:o.order_id+' · ₹'+o.total+' · '+o.status}),
      line(o.items.map(i=>i.quantity+' × '+i.name).join(', ')),line(o.address||'','muted'),
      line(o.payment==='razorpay'?(o.status==='cancelled'?'Paid online: refund started':'Paid online'):o.payment!=='upi_demo'?'Cash on delivery':o.status==='cancelled'?'UPI demo: refunded':'UPI demo: paid','muted'),
      at>=0&&h('div',{className:'steps'},...STAGES.map((s,i)=>h('span',{textContent:s,className:i<=at?'on':''}))),
      map,live&&!window.L&&line('Map needs an internet connection.','muted'),
      at>=0&&at<2&&button('Cancel order',async()=>{await api('/orders/'+o.order_id+'/cancel','POST');await render()},'ghost'),
      o.status==='delivered'&&(o.review?line('Your review: ★ '+o.review.rating+' '+o.review.text):reviewForm(o)));
  }));
  for(const [box,o] of maps){
    const m=L.map(box).fitBounds([o.from,o.to],{padding:[30,30]});
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'© OpenStreetMap contributors'}).addTo(m);
    L.circleMarker(o.from,{color:'#e8590c'}).bindTooltip('Restaurant').addTo(m);
    L.circleMarker(o.to,{color:'#2b8a3e'}).bindTooltip(o.address_assumed?'Delivery address estimate':'Delivery location').addTo(m);
    riders[o.order_id]=L.circleMarker(between(o),{color:'#1c7ed6',radius:8}).bindTooltip(o.rider_location?'Rider (live GPS)':'Rider (estimated)').addTo(m);
  }
}
async function live(){
  const before=JSON.stringify(me?.cart);
  await load();
  miniCart();
  if(location.hash==='#/cart'&&JSON.stringify(me.cart)!==before)return cart();
  if(location.hash!=='#/orders'||document.activeElement?.closest('.card input, .card select'))return;
  if(sign()!==signature)return orders();
  for(const o of me.orders)riders[o.order_id]?.setLatLng(between(o));
}
async function profile(){
  const p=me.profile||{diet:'veg',city:'Bengaluru',allergens:[],budget:null,address_assumed:true};
  const diet=h('select',{},...['veg','jain','egg','nonveg'].map(v=>h('option',{textContent:v})));diet.value=p.diet;
  const city=h('select',{},...CITIES.map(v=>h('option',{textContent:v})));city.value=p.city;
  const allergens=h('input',{placeholder:'Allergies, e.g. peanut, dairy',value:p.allergens.join(', ')});
  const budget=h('input',{type:'number',placeholder:'Budget in ₹ (optional)',value:p.budget||''});
  const profileData=()=>({diet:diet.value,city:city.value,budget:+budget.value||null,allergens:allergens.value.split(',').map(s=>s.trim()).filter(Boolean),lat:p.city===city.value?p.lat??null:null,lng:p.city===city.value?p.lng??null:null});
  const useLocation=button('Use my current location',async()=>{
    if(!navigator.geolocation)throw new Error('This browser does not provide location access');
    const pos=await new Promise((resolve,reject)=>navigator.geolocation.getCurrentPosition(resolve,reject,{enableHighAccuracy:true,timeout:15000}));
    await saveProfile({...profileData(),lat:pos.coords.latitude,lng:pos.coords.longitude});
    await render();toast('Delivery location saved');
  },'ghost');
  $('view').replaceChildren(h('form',{className:'card',onsubmit:e=>{e.preventDefault();guard(async()=>{
      await saveProfile(profileData());
      location.hash='#/';await render()})()}},
    h('h2',{textContent:'Your food profile'}),diet,city,allergens,budget,
    line(p.address_assumed?'Delivery map uses the city center. Save your device location for more accurate tracking.':'Delivery map uses your saved device location.','muted'),useLocation,h('button',{textContent:'Save'})),
    h('details',{className:'card'},h('summary',{textContent:'Connect another AI assistant (MCP)'}),line(location.origin+'/mcp'),line(me.mcp_token),
      button('Log out',()=>{sessionStorage.clear();location.reload()},'ghost')));
}
async function render(){
  if(!token)return login();
  await load();
  const [,page,id]=location.hash.split('/');
  if(!me.profile||page==='profile')return profile();
  if(page==='r')return restaurant(id);
  return ({cart,orders}[page]||home)();
}
$('city').append(...CITIES.map(c=>h('option',{textContent:c})));
$('city').onchange=guard(async()=>{
  if(!me?.profile)return;
  if(me.cart.items.length&&!confirm('Changing city empties your cart. Continue?')){$('city').value=me.profile.city;return}
  await saveProfile({...me.profile,city:$('city').value,lat:null,lng:null});location.hash='#/';await render();
});
$('fab').onclick=()=>{miniCart();$('genie').hidden=false;$('fab').hidden=true};
$('close').onclick=()=>{$('genie').hidden=true;$('fab').hidden=false};
const say=t=>{$('log').append(line(t));$('log').scrollTop=1e9};
const mini=h('div',{className:'card'}),Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
$('log').before(mini);
function miniCart(){
  const c=me?.cart;
  mini.replaceChildren(...(c?.items.length?[...c.items.map(i=>line(i.quantity+' × '+i.name)),h('a',{href:'#/cart',textContent:'Total ₹'+c.total+': open cart'})]:[line('Cart is empty','muted')]));
}
async function send(spoken){
  const text=$('text').value.trim();if(!text)return;$('text').value='';say('You: '+text);
  const r=await fetch('/chat/stream',{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},body:JSON.stringify({text})});
  if(!r.ok)throw new Error('Please log in and try again');
  const reader=r.body.getReader(),decoder=new TextDecoder();let buffer='';
  for(;;){
    const {value,done}=await reader.read();if(done)break;
    const parts=(buffer+decoder.decode(value,{stream:true})).split('\n');buffer=parts.pop();
    for(const part of parts){
      const j=JSON.parse(part);
      if(j.tool){say('⚙ '+j.tool.replaceAll('_',' '));continue}
      say('Genie'+(j.mode==='simple'?' (simple mode)':'')+': '+j.reply);
      if(spoken&&window.speechSynthesis)speechSynthesis.speak(new SpeechSynthesisUtterance(j.reply));
    }
  }
  await render();miniCart();
}
$('send').onclick=guard(()=>send(false));
if(Speech)$('send').before(button('🎤',()=>{
  const rec=new Speech();rec.lang='en-IN';
  rec.onresult=e=>{$('text').value=e.results[0][0].transcript;guard(send)(true)};
  rec.onerror=()=>toast('Could not hear you. Check microphone permission.');
  rec.start();
},'ghost'));
$('text').onkeydown=e=>{if(e.key==='Enter')$('send').click()};
onhashchange=guard(render);
async function listen(){
  for(;;){
    try{
      if(token){
        const r=await fetch('/events',{headers:{Authorization:'Bearer '+token}});
        if(r.ok){
          const reader=r.body.getReader(),text=new TextDecoder();
          for(;;){const {value,done}=await reader.read();if(done)break;if(text.decode(value).includes('data:'))await live()}
        }
      }
    }catch(e){}
    await new Promise(ok=>setTimeout(ok,2000));
  }
}
listen();
guard(render)();
