import { spawn } from 'node:child_process';
import http from 'node:http';
function sleep(ms){return new Promise(r=>setTimeout(r,ms))}
function getJson(url){return new Promise((resolveP,reject)=>{http.get(url,res=>{let d='';res.on('data',c=>d+=c);res.on('end',()=>resolveP(JSON.parse(d)))}).on('error',reject)})}
class Cdp{constructor(u){this.u=u;this.id=0;this.pending=new Map()}
async connect(){this.ws=new WebSocket(this.u);await new Promise((res,rej)=>{this.ws.addEventListener('open',res);this.ws.addEventListener('error',rej)});this.ws.addEventListener('message',ev=>{const msg=JSON.parse(String(ev.data));if(msg.id&&this.pending.has(msg.id)){const {resolveP,reject}=this.pending.get(msg.id);this.pending.delete(msg.id);msg.error?reject(new Error(JSON.stringify(msg.error))):resolveP(msg.result)}})}
send(method,params={}){const id=++this.id;return new Promise((resolveP,reject)=>{this.pending.set(id,{resolveP,reject});this.ws.send(JSON.stringify({id,method,params}))})}
close(){this.ws.close()}}
const port=9230;
const child=spawn('/usr/bin/google-chrome',['--headless=new','--no-sandbox','--disable-gpu','--remote-debugging-port='+port,'--user-data-dir=/tmp/cdp-inspect-'+Date.now(),'--window-size=1440,900','about:blank'],{stdio:['ignore','pipe','pipe']});
for(let i=0;i<40;i++){try{await getJson('http://127.0.0.1:'+port+'/json/version');break}catch{await sleep(200)}}
const targets=await getJson('http://127.0.0.1:'+port+'/json/list');
const page=targets.find(t=>t.type==='page')||targets[0];
const cdp=new Cdp(page.webSocketDebuggerUrl);await cdp.connect();
await cdp.send('Page.enable');await cdp.send('Runtime.enable');
await cdp.send('Page.navigate',{url:'http://127.0.0.1:4173/?ui_mock=1'});
await sleep(3500);
const expr = `(() => ({ title: document.title, url: location.href, text: document.body.innerText.slice(0,1000), titles: [...document.querySelectorAll('[title]')].map(el => el.getAttribute('title')).slice(0,50), buttons: [...document.querySelectorAll('button')].map(b => (b.getAttribute('title')||b.getAttribute('aria-label')||b.textContent||'').trim().slice(0,50)).filter(Boolean).slice(0,50), }))()`;
const info=await cdp.send('Runtime.evaluate',{expression: expr, returnByValue:true});
console.log(JSON.stringify(info.result.value,null,2));
cdp.close();child.kill('SIGKILL');