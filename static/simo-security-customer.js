'use strict';
function inspectLink(raw) {
  if (typeof raw !== 'string' || raw.length > 2048 || /[\s\\\u0000-\u001f\u007f]/u.test(raw) || !/^https?:\/\//i.test(raw)) return ['Invalid or unsupported link. Enter a complete HTTP or HTTPS URL.'];
  let u;
  try { u = new URL(raw); } catch { return ['Invalid link.']; }
  const flags = [];
  if (u.protocol !== 'https:') flags.push('Unencrypted HTTP connection.');
  if (u.username || u.password) flags.push('Link contains embedded credentials or a misleading address.');
  if (/xn--/i.test(u.hostname)) flags.push('Internationalized domain: verify the spelling independently.');
  if (/^\d+\.\d+\.\d+\.\d+$|^\[/u.test(u.hostname)) flags.push('Numeric network address: verify the destination.');
  if (u.port) flags.push('Nonstandard network port.');
  if (u.hostname.split('.').length > 4) flags.push('Many domain levels: verify the actual domain.');
  return flags.length ? flags : ['No listed warning signs found. This does not establish that the link is safe.'];
}
function inspectMessage(raw) {
  if (typeof raw !== 'string' || !raw.trim() || raw.length > 5000) return ['Enter a message of 1–5,000 characters.'];
  const rules = [[/gift cards?|wire transfer|crypto(?:currency)?|bitcoin/i,'Unusual payment method mentioned.'],[/urgent|immediately|act now|within 24 hours|final warning/i,'Urgency or pressure language.'],[/password|verification code|one.time code|social security/i,'Sensitive information mentioned.'],[/account.{0,25}(suspend|lock|close)|verify your account/i,'Account-threat or verification language.']];
  const flags = rules.filter(([re]) => re.test(raw)).map(([,label]) => label);
  return flags.length ? flags : ['No listed warning signs found. This does not establish that the message is safe.'];
}
// Advisory severity is based on local indicators, never provider confirmation.
function advisorySeverity(id, flags) {
  if (/^(Invalid|Enter a message)/.test(flags[0])) return 'incomplete';
  if (flags[0].startsWith('No listed warning signs found.')) return 'neutral';
  const high = id === 'message'
    ? flags.includes('Urgency or pressure language.') &&
      (flags.includes('Sensitive information mentioned.') || flags.includes('Unusual payment method mentioned.')) &&
      (flags.length >= 3)
    : flags.includes('Link contains embedded credentials or a misleading address.') ||
      (flags.includes('Unencrypted HTTP connection.') && flags.includes('Numeric network address: verify the destination.'));
  return high ? 'high' : 'warning';
}
if(typeof module!=='undefined') module.exports={inspectLink,inspectMessage,advisorySeverity};
if(typeof document!=='undefined'){
 const $=id=>document.getElementById(id);let checks=0,warnings=0,decoded=0,revision=0;
 function show(id,msg,state='neutral'){const el=$(id+'-result');el.dataset.state=msg?state:'idle';el.classList.remove('attention-once');el.textContent=msg;if(state==='high'&&msg){void el.offsetWidth;el.classList.add('attention-once');}}
 function announce(state){const panel=$('security-attention');const heading=$('security-attention-title');const detail=$('security-attention-detail');panel.dataset.state=state;if(state==='high'){heading.textContent='High-risk warning — take action';detail.textContent='Strong local warning signs detected. Do not click links, send passwords or make payments. Verify the sender independently. This is not a confirmed threat or an automatic block.';}else if(state==='warning'){heading.textContent='Caution — review before proceeding';detail.textContent='Local warning signs were found. Verify the source independently. No threat has been confirmed or blocked.';}else if(state==='neutral'){heading.textContent='Local check complete';detail.textContent='No listed warning signs were found. This does not establish safety.';}else{heading.textContent='Check incomplete';detail.textContent='Correct the input and try again. No safety determination was made.';}}
 function resetAttention(){const panel=$('security-attention');panel.dataset.state='neutral';$('security-attention-title').textContent='Ready for a manual check';$('security-attention-detail').textContent='Automatic protection is reported separately. Local warnings do not confirm or block threats.';}
 function count(warning=false,qr=false){$('checks').textContent=String(++checks);if(warning) $('warnings').textContent=String(++warnings);if(qr) $('decoded').textContent=String(++decoded);$('last').textContent='Last completed check: '+new Date().toLocaleString();}
 for(const [id,fn] of [['link',inspectLink],['message',inspectMessage]]){
  $(id+'-check').addEventListener('click',()=>{const flags=fn($(id).value);const state=advisorySeverity(id,flags);const labels={incomplete:'CHECK INCOMPLETE',neutral:'LOCAL CHECK COMPLETE',warning:'CAUTION — WARNING SIGNS',high:'HIGH-RISK WARNING — STRONG SCAM INDICATORS'};const advice=state==='high'?'\nDo not proceed. Verify the source independently. Not a confirmed threat or block.':state==='warning'?'\nVerify the source before proceeding. Not a confirmed threat or block.':'';show(id,labels[state]+'\n'+flags.join('\n')+advice,state);announce(state);if(state!=='incomplete')count(state==='warning'||state==='high');});
  $(id+'-clear').addEventListener('click',()=>{$(id).value='';show(id,'');resetAttention();});$(id).addEventListener('input',()=>{show(id,'');resetAttention();});
 }
 $('qr').addEventListener('change',()=>{revision++;show('qr','');});$('qr-clear').addEventListener('click',()=>{revision++;$('qr').value='';show('qr','');});
 $('qr-check').addEventListener('click',async()=>{const f=$('qr').files[0],r=++revision;if(!f||f.size>5*1024*1024||!['image/png','image/jpeg','image/webp'].includes(f.type)){show('qr','Choose a supported image up to 5 MB.');return;}let bitmap;const b=$('qr-check');b.disabled=true;try{if(typeof window.jsQR!=='function')throw Error();bitmap=await createImageBitmap(f);if(bitmap.width*bitmap.height>16000000)throw Error();const scale=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));const ctx=canvas.getContext('2d');ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);const p=ctx.getImageData(0,0,canvas.width,canvas.height);const q=window.jsQR(p.data,p.width,p.height,{inversionAttempts:'attemptBoth'});if(r!==revision)return;if(!q){show('qr','No QR code decoded. Try a clearer image.');return;}show('qr','Decoded content (not verified or opened):\n'+q.data.slice(0,5000));count(false,true);}catch{if(r===revision)show('qr','Unable to decode this image. Try a smaller or clearer image.');}finally{if(bitmap)bitmap.close();b.disabled=false;}});
}
