import React, {useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

type Router = {id:string;label:string;host:string;port:number;service_role:string;username:string};
type Form = Omit<Router,'id'> & {password:string;ca_pem:string};
type Snapshot = {identity:{name:string};resource:{version:string};users?:Record<string,string>[];profiles?:Record<string,string>[]};
const blank:Form={label:'',host:'',port:443,service_role:'both',username:'',password:'',ca_pem:''};
const base='/api/crm/router-inventory';

async function api<T>(path:string,token:string,method='GET',body?:unknown):Promise<T>{
 const headers:Record<string,string>={'Content-Type':'application/json'};
 if(token) headers.Authorization='Bearer '+token;
 const response=await fetch(path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});
 const data=await response.json().catch(()=>({}));
 if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'خطای ارتباط ('+response.status+')');
 return data as T;
}

function App(){
 const [advanced,setAdvanced]=useState(false);
 const [page,setPage]=useState<'dashboard'|'routers'>('dashboard');
 const [checks,setChecks]=useState<Record<string,boolean>>({});
 const [status,setStatus]=useState('در حال بررسی');
 const [token,setToken]=useState('');
 const [username,setUsername]=useState('');
 const [password,setPassword]=useState('');
 const [rows,setRows]=useState<Router[]>([]);
 const [form,setForm]=useState<Form>(blank);
 const [edit,setEdit]=useState('');
 const [error,setError]=useState('');
 const [notice,setNotice]=useState('');
 const [busy,setBusy]=useState(false);
 const [snapshot,setSnapshot]=useState<Snapshot|null>(null);
 const [tested,setTested]=useState('');
 useEffect(()=>{fetch('/api/ready').then(r=>setStatus(r.ok?'آماده':'دیتابیس در دسترس نیست')).catch(()=>setStatus('ارتباط برقرار نیست'));},[]);
 async function run(task:()=>Promise<void>){
   setBusy(true);setError('');setNotice('');
   try{await task()}catch(e){setError(e instanceof Error?e.message:'خطای نامشخص')}finally{setBusy(false)}
 }
 async function refresh(t=token){setRows(await api<Router[]>(base,t))}
 function field<K extends keyof Form>(key:K,value:Form[K]){setForm(f=>({...f,[key]:value}))}
 function clear(){setForm({...blank});setEdit('');setAdvanced(false)}
 function logout(){setToken('');setRows([]);setChecks({});setPage('dashboard');setSnapshot(null);setTested('');clear();setPassword('');setNotice('');setError('')}
 async function login(e:React.FormEvent){e.preventDefault();await run(async()=>{
   const result=await api<{access_token:string}>('/api/auth/login','','POST',{username,password});
   setPassword('');setToken(result.access_token);await refresh(result.access_token);
 })}
 async function preflight(){await run(async()=>{
   const result=await api<{tls_verified:boolean;tls_version:string;fingerprint_sha256:string;expires_at:string}>(base+'/preflight',token,'POST',{host:form.host,port:form.port,ca_pem:form.ca_pem});
   setNotice('گواهی معتبر است؛ '+result.tls_version+' · انقضا: '+result.expires_at.slice(0,10)+' · SHA256: '+result.fingerprint_sha256);
 })}
 async function save(e:React.FormEvent){e.preventDefault();await run(async()=>{
   const payload={...form,password:form.password||null};
   await api<Router>(edit?base+'/'+edit:base,token,edit?'PUT':'POST',payload);
   clear();setSnapshot(null);setTested('');setChecks({});await refresh();setNotice('اطلاعات روتر ذخیره شد. برای مشاهده کاربران و پروفایل‌ها، تست اتصال را انتخاب کنید.');
 })}
 async function begin(r:Router){await run(async()=>{
   const ca=await api<{ca_pem:string}>(base+'/'+r.id+'/ca',token);
   setAdvanced(true);setEdit(r.id);setForm({label:r.label,host:r.host,port:r.port,service_role:r.service_role,username:r.username,password:'',ca_pem:ca.ca_pem});
 })}
 async function test(r:Router){await run(async()=>{
   setSnapshot(null);setTested('');setChecks(c=>({...c,[r.id]:false}));const data=await api<Snapshot>(base+'/'+r.id+'/test',token,'POST');
   setSnapshot(data);setTested(r.label);setChecks(c=>({...c,[r.id]:true}));setNotice('ارتباط امن و احراز هویت موفق بود.');
 })}
 async function remove(r:Router){
   if(!window.confirm('حذف '+r.label+' فقط از فهرست CRM؟'))return;
   await run(async()=>{await api(base+'/'+r.id,token,'DELETE');if(edit===r.id)clear();setSnapshot(null);setTested('');await refresh();setNotice('از فهرست CRM حذف شد. تنظیمات روتر تغییر نکرد.')});
 }
 return <main dir="rtl"><aside><h2>MikroCRM</h2>{token&&<nav aria-label="منوی اصلی"><button type="button" aria-current={page==='dashboard'?'page':undefined} onClick={()=>setPage('dashboard')}>داشبورد</button><button type="button" aria-current={page==='routers'?'page':undefined} onClick={()=>setPage('routers')}>مدیریت میکروتیک</button></nav>}<p>مشتریان · در دست توسعه</p><p>فروش · در دست توسعه</p>{token&&<button onClick={logout} disabled={busy}>خروج</button>}</aside><section>
 <h1>{token&&page==='dashboard'?'داشبورد مدیریت':'مدیریت میکروتیک و User Manager'}</h1><article>وضعیت زیرساخت: {status}</article>
 {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {!token?<article><h2>ورود مدیر</h2><form onSubmit={login}><label>نام کاربری <input required autoComplete="username" value={username} onChange={e=>setUsername(e.target.value)}/></label><label>رمز عبور <input required type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)}/></label><button disabled={busy}>ورود</button></form></article>:page==='dashboard'?<><article><h2>خلاصه زیرساخت</h2><p>روترهای ثبت‌شده: {rows.length}</p><p>اتصال موفق در این نشست: {rows.filter(r=>checks[r.id]).length}</p><button onClick={()=>setPage('routers')}>مدیریت روترها</button></article><article><h2>شروع کار</h2><p>روتر را ثبت و اتصال امن را آزمایش کنید. مدیریت فروش و مشترکین هنوز فعال نشده است.</p></article></>:<>
 <article><h2>{edit?'ویرایش روتر':'افزودن روتر'}</h2><form onSubmit={save}>
 <label>نام روتر <input required maxLength={100} value={form.label} onChange={e=>field('label',e.target.value)}/></label>
 <label>آدرس IPv4 <input required dir="ltr" value={form.host} onChange={e=>field('host',e.target.value)} placeholder="192.168.1.1"/></label>
 <details open={advanced} onToggle={e=>setAdvanced(e.currentTarget.open)}><summary>تنظیمات پیشرفته اتصال (پورت و نقش)</summary><label>پورت HTTPS <input type="number" required min={1} max={65535} value={form.port} onChange={e=>field('port',Number(e.target.value))}/></label>
 <label>نقش <select value={form.service_role} onChange={e=>field('service_role',e.target.value)}><option value="both">میکروتیک و User Manager</option><option value="nas">میکروتیک / NAS</option><option value="user-manager">User Manager</option></select></label></details>
 <label>نام کاربری API <input required autoComplete="off" value={form.username} onChange={e=>field('username',e.target.value)}/></label>
 <label>رمز عبور API <input type="password" required={!edit} autoComplete="new-password" value={form.password} onChange={e=>field('password',e.target.value)}/></label>
 <details><summary>گواهی خصوصی یا خودامضا (در صورت نیاز)</summary><label>گواهی CA معتبر (PEM، اختیاری) <textarea dir="ltr" rows={5} maxLength={32768} value={form.ca_pem} onChange={e=>field('ca_pem',e.target.value)}/></label>
 <label>بارگذاری گواهی CA <input type="file" accept=".crt,.pem,.cer" onChange={async e=>{const f=e.target.files?.[0];if(f){if(f.size>32768){setError('حجم گواهی بیش از حد مجاز است');return}try{field('ca_pem',await f.text())}catch{setError('خواندن گواهی ممکن نیست')}}}}/></label>
 </details><p>اتصال جدید پیش از ذخیره با HTTPS معتبر بررسی می‌شود. برای گواهی خصوصی، تنظیمات گواهی را باز کنید. راه‌اندازی خودکار API هنوز فعال نیست.</p>
 <button type="button" disabled={busy||!form.host} onClick={preflight}>بررسی امنیت اتصال (بدون رمز عبور)</button>
 <button disabled={busy}>{edit?'ذخیره تغییرات':'بررسی اتصال و ثبت روتر'}</button> <button type="button" disabled={busy} onClick={clear}>پاک کردن فرم</button></form></article>
 <article><h2>روترهای ثبت‌شده در وب</h2><button disabled={busy} onClick={()=>run(()=>refresh())}>به‌روزرسانی</button>
 {rows.length===0&&<p>هنوز روتری از وب اضافه نشده است.</p>}
 {rows.map(r=><div key={r.id}><h3>{r.label}</h3><span>{checks[r.id]?'آخرین تست این نشست: موفق':'وضعیت اتصال: تأیید نشده در این نشست'}</span><p dir="ltr">{r.host}:{r.port} · {r.service_role}</p><button disabled={busy} onClick={()=>test(r)}>تست اتصال</button> <button disabled={busy} onClick={()=>begin(r)}>ویرایش</button> <button disabled={busy} onClick={()=>remove(r)}>حذف</button></div>)}</article>
 {snapshot&&<article><h2>نتیجه تست: {tested}</h2><p>نام روتر: {snapshot.identity.name} · نسخه: {snapshot.resource.version}</p>
 {snapshot.users&&<><h3>مشترکین ({snapshot.users.length})</h3><ul>{snapshot.users.map((u,i)=><li key={i}>{u.name} — {String(u.disabled??'')}</li>)}</ul></>}
 {snapshot.profiles&&<><h3>پروفایل‌ها ({snapshot.profiles.length})</h3><ul>{snapshot.profiles.map((p,i)=><li key={i}>{p.name} — {p.validity}</li>)}</ul></>}</article>}
 </>}
 </section></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
