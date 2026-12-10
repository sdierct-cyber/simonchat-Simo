
'use strict';
(()=>{
 const by=id=>document.getElementById(id);
 const quick=by('simo-u-quick');
 if(quick){document.addEventListener('click',e=>{if(quick.open&&!quick.contains(e.target))quick.open=false;});document.addEventListener('keydown',e=>{if(e.key==='Escape'&&quick.open){quick.open=false;quick.querySelector('summary')?.focus();}});}
 function reveal(){let id;try{id=decodeURIComponent(location.hash.slice(1));}catch{return;}if(!id)return;const target=by(id);if(!target)return;for(let node=target;node;node=node.parentElement){if(node.tagName==='DETAILS')node.open=true;}target.scrollIntoView({block:'start'});}
 if(document.body.classList.contains('simo-u-page')){window.addEventListener('hashchange',reveal);document.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]');if(a&&a.hash===location.hash)reveal();});if(location.hash)reveal();}
 const watchers=new Map();
 for(const copy of document.querySelectorAll('[data-simo-copy]')){const source=by(copy.dataset.simoCopy);if(!source)continue;const update=()=>{let value=source.textContent.trim();if(copy.dataset.simoFirst==='yes')value=value.split('\n')[0];copy.textContent=value||'No current status';const state=source.dataset.state;copy.dataset.tone=(state==='caution'||state==='danger'||state==='warning'||state==='high')?'warning':state==='success'?'success':'neutral';};update();if(!watchers.has(source))watchers.set(source,[]);watchers.get(source).push(update);}
 const toast=by('simo-u-toast');let timer=null,last='';
 function notice(key,title,message,tone){if(!toast||key===last)return;if(!toast.hidden&&toast.dataset.tone==='danger'&&tone!=='danger')return;last=key;by('simo-u-toast-title').textContent=title;by('simo-u-toast-text').textContent=message;toast.dataset.tone=tone;toast.hidden=false;clearTimeout(timer);if(tone!=='danger')timer=setTimeout(()=>{toast.hidden=true;},10000);}
 if(toast)by('simo-u-toast-close').addEventListener('click',()=>{toast.hidden=true;clearTimeout(timer);});
 function observe(id,action){const n=by(id);if(!n)return;if(!watchers.has(n))watchers.set(n,[]);watchers.get(n).push(action);}
 let localLast='';
 observe('security-attention',()=>{const n=by('security-attention'),state=n.dataset.state,title=by('security-attention-title').textContent;if(!['warning','high'].includes(state)){localLast='';return;}const key=state+':'+title;if(key===localLast)return;localLast=key;last='';notice('local:'+key,title,'Local warning signs found. Review the result. No confirmed threat or automatic block.','warning');});
 let reputationLast='';
 observe('security-summary',()=>{const n=by('security-summary'),text=n.textContent.trim();const live=by('reputation-mode')?.dataset.mode==='live';if(n.dataset.state!=='danger'||!live||!text.startsWith('THREAT DETECTED')){reputationLast='';return;}if(text===reputationLast)return;reputationLast=text;last='';notice('reputation:'+text,'Confirmed reputation match','Do not visit the reported link. A manual lookup is not an automatic block.','danger');});
 let ownerLast='';
 observe('monitor-notices',()=>{const n=by('monitor-notices'),text=n.textContent.trim();if(n.dataset.state!=='caution'||!text||text==='No current notice data.'){ownerLast='';return;}if(text===ownerLast)return;ownerLast=text;last='';notice('owner:'+text,'Security service attention',text.split('\n')[0],'warning');});
 for(const [source,actions] of watchers){const observer=new MutationObserver(()=>actions.forEach(fn=>fn()));observer.observe(source,{attributes:true,attributeFilter:['data-state'],childList:true,characterData:true,subtree:true});}
})();

;(()=>{
 const quick=document.getElementById('simo-u-quick'), line=document.getElementById('simo-u-contact');
 const ownerNotice=document.querySelector('[data-simo-copy="monitor-notices"]');
 const localNotice=document.querySelector('[data-simo-copy="security-attention-title"]');
 for(const n of [ownerNotice,localNotice]){if(!n)continue;const update=()=>{const panel=n.closest('.simo-u-notice');if(!panel)return;panel.dataset.tone=n.dataset.tone==='warning'?'warning':n.textContent.trim()==='No active notices from recorded evidence.'?'success':'neutral';};update();new MutationObserver(update).observe(n,{childList:true,subtree:true,attributes:true,attributeFilter:['data-tone']});}
 if(!quick&&!line)return;
 const state=quick?.querySelector('.simo-u-quick-state'), note=quick?.querySelector('.simo-u-menu p');
 function paint(code,stamp){const messages={recent_contact:'Account browser service contacted recently. This device is not verified.',contact_lists_unverified:'Account browser contact recorded; list freshness unverified.',paired_unverified:'Browser paired; no recent successful service contact.',unpaired:'No current paired browser.',unavailable:'Browser service status unavailable.'};const msg=messages[code]||messages.unavailable;if(line)line.textContent=msg+(Number.isSafeInteger(stamp)&&stamp>0?' Last contact: '+new Date(stamp*1000).toLocaleString():'');if(state)state.textContent=code==='recent_contact'?'Account contact':code==='paired_unverified'?'Pairing only':code==='contact_lists_unverified'?'Attention':'Unverified';if(note)note.textContent=msg;if(quick)quick.dataset.contact=code==='recent_contact'?'recent':code==='contact_lists_unverified'?'warning':'unknown';}
 let running=false;async function refresh(){if(running||document.hidden)return;running=true;try{const r=await fetch('/api/simo-security/customer-auto/account-status',{credentials:'same-origin',cache:'no-store',redirect:'error',headers:{'Accept':'application/json'}});if(!r.ok)throw Error();const d=await r.json();if(d.device_protection_verified!==false)throw Error();paint(d.state,d.last_contact);}catch{paint('unavailable');}finally{running=false;}}
 refresh();setInterval(refresh,60000);document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});
})();
