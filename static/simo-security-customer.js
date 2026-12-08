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
if(typeof module!=='undefined') module.exports={inspectLink,inspectMessage};
if(typeof document!=='undefined'){
 const $=id=>document.getElementById(id);let checks=0,warnings=0,decoded=0,revision=0;
 function show(id,msg,warning=false){const el=$(id+'-result');el.textContent=msg;el.dataset.state=warning?'warning':'idle';}
 function count(warning=false,qr=false){$('checks').textContent=String(++checks);if(warning) $('warnings').textContent=String(++warnings);if(qr) $('decoded').textContent=String(++decoded);$('last').textContent='Last completed check: '+new Date().toLocaleString();}
 for(const [id,fn] of [['link',inspectLink],['message',inspectMessage]]){
  $(id+'-check').addEventListener('click',()=>{const flags=fn($(id).value);const invalid=/^(Invalid|Enter a message)/.test(flags[0]);const warning=!invalid&&!flags[0].startsWith('No listed warning signs found.');show(id,(invalid?'CHECK INCOMPLETE':warning?'CAUTION — WARNING SIGNS':'LOCAL CHECK COMPLETE')+'\n'+flags.join('\n'),warning);if(!invalid)count(warning);});
  $(id+'-clear').addEventListener('click',()=>{$(id).value='';show(id,'');});$(id).addEventListener('input',()=>show(id,''));
 }
 $('qr').addEventListener('change',()=>{revision++;show('qr','');});$('qr-clear').addEventListener('click',()=>{revision++;$('qr').value='';show('qr','');});
 $('qr-check').addEventListener('click',async()=>{const f=$('qr').files[0],r=++revision;if(!f||f.size>5*1024*1024||!['image/png','image/jpeg','image/webp'].includes(f.type)){show('qr','Choose a supported image up to 5 MB.');return;}let bitmap;const b=$('qr-check');b.disabled=true;try{if(typeof window.jsQR!=='function')throw Error();bitmap=await createImageBitmap(f);if(bitmap.width*bitmap.height>16000000)throw Error();const scale=Math.min(1,1600/Math.max(bitmap.width,bitmap.height));const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(bitmap.width*scale));canvas.height=Math.max(1,Math.round(bitmap.height*scale));const ctx=canvas.getContext('2d');ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);const p=ctx.getImageData(0,0,canvas.width,canvas.height);const q=window.jsQR(p.data,p.width,p.height,{inversionAttempts:'attemptBoth'});if(r!==revision)return;if(!q){show('qr','No QR code decoded. Try a clearer image.');return;}show('qr','Decoded content (not verified or opened):\n'+q.data.slice(0,5000));count(false,true);}catch{if(r===revision)show('qr','Unable to decode this image. Try a smaller or clearer image.');}finally{if(bitmap)bitmap.close();b.disabled=false;}});
}
