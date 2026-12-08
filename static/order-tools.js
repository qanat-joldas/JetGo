window.jetgoFindAddress = async function(query) {
    const response = await fetch('/api/jetgo/geocode', {method:'POST', credentials:'same-origin', body:new URLSearchParams({q:query,demo:'true'}), signal:AbortSignal.timeout(22000)});
    if (!response.ok) throw new Error('Address search failed');
    return response.json();
};

(() => {
    if (window.jetgoDashboardLoaded) return;
    window.jetgoDashboardLoaded = true;
    const path = location.pathname.replace(/\/$/, '') || '/';
    const client = path === '/client', courier = path === '/courier';
    const admin = path === '/admin', management = path === '/admin/management';
    if (!client && !courier && !admin && !management) return;
    const run = () => {
        const main = document.querySelector('main') || document.body;
        const el = (tag, text, cls) => {const n=document.createElement(tag); if(text !== undefined) n.textContent=text; if(cls)n.className=cls; return n;};
        const button = (text, fn, cls='jg-btn') => {const b=el('button',text,cls); b.type='button'; b.addEventListener('click',fn); return b;};
        const section = title => {const s=el('section',undefined,'jg-panel'); s.append(el('h2',title)); return s;};
        const money = n => Number(n).toLocaleString('ru-RU',{maximumFractionDigits:2})+' ₸';
        const request = async (url, data) => {
            const res=await fetch(url, {cache:'no-store', credentials:'same-origin', ...(data===undefined?{}:{method:'POST',body:new URLSearchParams(data)})});
            if(!res.ok){let msg='Операция орындалмады ('+res.status+')'; try{const e=await res.json();if(typeof e.detail==='string')msg=e.detail;}catch{} throw new Error(msg);}
            return res.json();
        };
        let data=null, snapshot='', busy=false, chatBusy=false, polling=false, activeChat='', chatSnapshot='', chatGeneration=0, seen=0, account='', lastEvent=null, events=[], opened=false;
        const errors=el('p','', 'jg-error'); errors.setAttribute('role','status');
        const notice=el('div','', 'jg-toast'); notice.hidden=true; notice.setAttribute('role','status'); document.body.append(notice);
        let noticeTimer;
        function toast(text){notice.textContent=text;notice.hidden=false;clearTimeout(noticeTimer);noticeTimer=setTimeout(()=>notice.hidden=true,6000);}
        const panel=section(client?'Тапсырыстарды басқару':courier?'Курьер статистикасы':management?'Курьерлердің жұмыс режимі':'Төлемдерді басқару');
        if (management) {
            const old=Array.from(main.querySelectorAll('strong')).find(n=>n.textContent.trim().startsWith('Онлайн курьерлер:'));
            if(old && old.parentElement?.tagName==='DIV') old.parentElement.hidden=true;
        }
        main.prepend(panel); panel.after(errors);
        const content=el('div');panel.append(content);
        let bell,drawer,chatBox,chatSelect,chatLog,chatInput,chatSend,chatInfo,chatForm;
        const chatOptions = new Map();
        function readSeen(){try{return Number(localStorage.getItem(account))||0;}catch{return 0;}}
        function latest(){return Math.max(0,...events.map(e=>Number(e.id)));}
        function markRead(){seen=Math.max(seen,latest());try{localStorage.setItem(account,String(seen));}catch{}}
        function updateBell(){if(!bell)return;const count=events.filter(e=>e.id>seen).length;bell.textContent='🔔'+(count?' '+count:'');bell.setAttribute('aria-expanded',String(opened));bell.setAttribute('aria-label','Хабарламалар, оқылмаған: '+count);}
        function renderEvents(){if(!drawer)return;drawer.replaceChildren(el('h2','Хабарламалар'));if(!events.length)drawer.append(el('p','Хабарламалар жоқ')); for(const e of events){const row=el('div',undefined,'jg-event');row.append(el('strong',courier?'Жаңа тапсырыс':e.status),el('p',e.number),el('small',e.time+' (UTC+5)'));drawer.append(row);}drawer.append(el('small','Соңғы 50 хабарлама · әр 5 секунд сайын жаңарады.'));if(opened)markRead();updateBell();}
        if(client||courier){
            const nav=document.querySelector('header nav')||document.querySelector('nav')||main;
            bell=button('🔔',()=>{opened=!opened;drawer.hidden=!opened;if(opened)markRead();updateBell();},'jg-bell');bell.setAttribute('aria-expanded','false');nav.append(bell);
            drawer=section('Хабарламалар');drawer.classList.add('jg-drawer');drawer.hidden=true;panel.before(drawer);
            chatBox=section('Клиент пен курьер чаты');
            chatSelect=el('select');chatSelect.setAttribute('aria-label','Тапсырысты таңдаңыз');
            chatLog=el('div',undefined,'jg-chat-log');chatLog.setAttribute('role','log');
            chatInfo=el('p','Тапсырысты таңдаңыз.');
            chatForm=el('form',undefined,'jg-chat-form');chatInput=el('input');chatInput.placeholder='Хабарлама жазыңыз...';chatInput.maxLength=1000;chatInput.required=true;chatSend=el('button','Жіберу','jg-btn');chatSend.type='submit';chatForm.append(chatInput,chatSend);
            chatForm.hidden=true;chatBox.append(chatSelect,chatLog,chatInfo,chatForm);const ordersEl=document.getElementById('orders');if(ordersEl)ordersEl.before(chatBox);else panel.after(chatBox);
            chatSelect.addEventListener('change',()=>{activeChat=chatSelect.value;chatGeneration++;chatSnapshot='';chatLog.replaceChildren();chatInput.value='';refreshChat();});
            chatForm.addEventListener('submit',async e=>{e.preventDefault();if(chatBusy||!activeChat||!chatInput.value.trim())return;const id=activeChat;chatBusy=true;chatSend.disabled=true;try{await request('/api/jetgo/chat/'+id,{body:chatInput.value});if(activeChat===id)chatInput.value='';await refreshChat();}catch(e){toast(e.message);}finally{chatBusy=false;chatSend.disabled=false;}});
        }
        function syncChat(orders){if(!chatSelect)return;const opts=orders.filter(o=>o.chat);const signature=JSON.stringify(opts.map(o=>[o.id,o.number,o.status,o.chat_write]));if(signature===chatSelect.dataset.signature)return;chatSelect.dataset.signature=signature;chatOptions.clear();chatSelect.replaceChildren();for(const o of opts){chatOptions.set(String(o.id),o);const option=el('option',o.number+' · '+o.status);option.value=String(o.id);chatSelect.append(option);}const old=activeChat;activeChat=chatOptions.has(old)?old:(opts.length?String(opts[0].id):'');chatSelect.value=activeChat;chatSelect.disabled=!opts.length;if(old!==activeChat){chatGeneration++;chatSnapshot='';chatLog.replaceChildren();chatInput.value='';}if(!activeChat){chatInfo.textContent='Чат үшін курьер тағайындалуы керек.';chatForm.hidden=true;}else if(!chatOptions.get(activeChat).chat_write){chatForm.hidden=true;chatInfo.textContent='Жеткізілім аяқталды. Чат тарихы.';}}
        async function refreshChat(){if(!activeChat||!chatLog)return;const id=activeChat;const version=chatGeneration;try{const d=await request('/api/jetgo/chat/'+id);if(version!==chatGeneration||id!==activeChat)return;const sig=JSON.stringify(d.messages);if(sig!==chatSnapshot){chatLog.replaceChildren();for(const m of d.messages){const item=el('div',undefined,'jg-message'+(m.mine?' mine':''));item.append(el('strong',m.mine?'Сіз':client?'Курьер':'Клиент'),el('p',m.body),el('small',m.time+' (UTC+5)'));chatLog.append(item);}if(!d.messages.length)chatLog.append(el('p','Хабарлама жоқ'));chatLog.scrollTop=chatLog.scrollHeight;chatSnapshot=sig;}chatForm.hidden=!d.write;chatInfo.textContent=d.write?'Хабарламалар әр 5 секунд сайын жаңарады.':'Жеткізілім аяқталды. Чат тарихы.';}catch(e){if(version===chatGeneration){chatInfo.textContent=e.message;chatForm.hidden=true;}}}
        async function action(url, payload, question, b){if(busy||!confirm(question))return;busy=true;b.disabled=true;try{await request(url,payload);location.reload();}catch(e){toast(e.message);busy=false;b.disabled=false;}}
        function orderRow(o){const row=el('div',undefined,'jg-row');row.append(el('strong',o.number),el('p',o.status+' · '+money(o.price)));return row;}
        function render(d){
            content.replaceChildren();
            if(client||admin){content.append(el('p','Бас тартылған тапсырыстар: '+d.cancelled));const list=d.orders.filter(o=>o.can_cancel||o.can_pay||(client&&(o.rate||o.stars)));if(!list.length)content.append(el('p',client?'Бас тартуға немесе бағалауға болатын тапсырыс жоқ':'Төлемді растауға арналған тапсырыс жоқ'));for(const o of list){const row=orderRow(o);if(o.can_cancel){let b;b=button('Тапсырыстан бас тарту',()=>action('/api/orders/'+o.id+'/cancel',{},'Тапсырыстан бас тартасыз ба?',b),'jg-btn danger');row.append(b);}if(o.can_pay){let b;b=button('Төлем қабылданды',()=>action('/api/orders/'+o.id+'/paid',{},'Төлемнің нақты қабылданғанын растайсыз ба?',b));row.append(b);}if(client&&o.rate){const label=el('label','Жеткізілім бағасы: ');const select=el('select');for(let i=5;i>=1;i--){const opt=el('option','★'.repeat(i)+' '+i);opt.value=i;select.append(opt);}label.append(select);let b;b=button('Бағалау',()=>action('/api/jetgo/rating/'+o.id,{stars:select.value},'Бағаны сақтайсыз ба?',b));row.append(label,b);}if(client&&o.stars)row.append(el('p','Сіздің бағаңыз: '+'★'.repeat(o.stars)+' '+o.stars+'/5'));content.append(row);}}
            if(courier){const s=d.stats;const grid=el('div',undefined,'jg-grid');for(const [name,value] of [['Аяқталған',s.completed],['Жеткізілген тапсырыстар',money(s.gross)],['Төленген тапсырыстар',money(s.paid)],['Есептік табыс ('+s.share+'%)',money(s.earnings)],['Орташа баға',s.rating===null?'—':s.rating+' / 5 ('+s.rated+')']]){const c=el('div',undefined,'jg-stat');c.append(el('small',name),el('strong',String(value)));grid.append(c);}content.append(grid,el('small','Есептік табыс — демонстрациялық үлес, нақты жалақы емес.'));const active=d.orders.filter(o=>['Курьер тағайындалды','Курьерге берілді','Жолда'].includes(o.status));if(active.length){content.append(el('h3','Белсенді жеткізілімдер'));for(const o of active)content.append(orderRow(o));content.append(button('Жеткізілімдер бетін жаңарту',()=>location.reload()));}}
            if(admin||management){const couriers=d.couriers||[];content.append(el('h3','Онлайн курьерлер: '+couriers.filter(c=>c.online).length+' / '+couriers.length));for(const c of couriers){const row=el('div',undefined,'jg-row');row.append(el('strong',c.name),el('p',c.online?'● Онлайн':'● Офлайн',c.online?'jg-online':'jg-offline'));content.append(row);}}
            if(client||courier){const key='jetgo_seen_v2_'+d.user_id;if(account!==key){account=key;seen=readSeen();lastEvent=null;}events=d.events||[];const newest=latest();if(lastEvent!==null&&newest>lastEvent){const fresh=events.find(e=>e.id>lastEvent);if(fresh)toast((courier?'Жаңа тапсырыс: ':fresh.status+': ')+fresh.number);}lastEvent=Math.max(lastEvent||0,newest);renderEvents();syncChat(d.orders);}
        }
        async function refresh(){if(polling||busy)return;polling=true;try{const d=await request('/api/jetgo/overview');if(busy)return;data=d;const sig=JSON.stringify(d);if(sig!==snapshot){render(d);snapshot=sig;}errors.textContent='';await refreshChat();}catch(e){errors.textContent=e.message;snapshot='';}finally{polling=false;}}
        if(client){
            for(const name of ['from_address','to_address']){
                const input=document.querySelector('[name="'+name+'"]');if(!input)continue;
                const wrap=el('div',undefined,'jg-address');const info=el('p','Қажет болса, мекенжайды карта сервисінен табыңыз.');const results=el('div',undefined,'jg-address-results');
                let search;search=button('Мекенжайды табу',async()=>{const q=input.value.trim();if(q.length<3){info.textContent='Көше және үй нөмірін жазыңыз.';return;}if(!confirm('Тек тестілік мекенжай Photon сыртқы сервисіне жіберіледі. Нақты жеке мекенжайды қолданбаңыз. Жалғастыру?'))return;search.disabled=true;results.replaceChildren();info.textContent='Ізделуде...';try{const d=await window.jetgoFindAddress(q);info.textContent=d.features.length?'Дұрыс мекенжайды таңдаңыз.':'Табылмады. Мекенжайды қолмен жазыңыз.';for(const f of d.features){const p=f.properties;const label=[p.city||p.state,p.street,p.housenumber,p.name].filter(Boolean).filter((v,i,a)=>a.indexOf(v)===i).join(', ');const b=button(label||'Картадағы нүкте',()=>{input.value=label||q;input.dispatchEvent(new Event('input',{bubbles:true}));results.replaceChildren();info.textContent='Мекенжай таңдалды.';},'jg-address-choice');results.append(b);}}catch{info.textContent='Сервис қолжетімсіз. Мекенжайды қолмен енгізіңіз.';}finally{search.disabled=false;}});
                wrap.append(search,info,results);input.after(wrap);
            }
        }
        refresh();setInterval(refresh,5000);
    };
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',run);else run();
})();


(() => {
    function convert(){
        document.querySelectorAll('small,time').forEach(n => {
            if(n.children.length) return;
            const s=n.textContent;
            const m=s.match(/^\s*(\d{2})\.(\d{2})\.(\d{4})\s+(\d{2}):(\d{2})(?::(\d{2}))?\s*\(?UTC\)?\s*$/);
            if(!m)return;
            const d=new Date(Date.UTC(+m[3],+m[2]-1,+m[1],+m[4],+m[5],+(m[6]||0))+5*3600000);
            const p=x=>String(x).padStart(2,'0');
            n.textContent=p(d.getUTCDate())+'.'+p(d.getUTCMonth()+1)+'.'+d.getUTCFullYear()+' '+p(d.getUTCHours())+':'+p(d.getUTCMinutes())+(m[6]?':'+p(d.getUTCSeconds()):'')+' (UTC+5)';
        });
    }
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',convert);else convert();
})();
