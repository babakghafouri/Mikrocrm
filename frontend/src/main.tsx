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
 const [testedId,setTestedId]=useState('');
 const [newUserName,setNewUserName]=useState('');
 const [newUserPassword,setNewUserPassword]=useState('');
 const [newUserCustomer,setNewUserCustomer]=useState('admin');
 useEffect(()=>{fetch('/api/ready').then(r=>setStatus(r.ok?'آماده':'دیتابیس در دسترس نیست')).catch(()=>setStatus('ارتباط برقرار نیست'));},[]);
 async function run(task:()=>Promise<void>){
   setBusy(true);setError('');setNotice('');
   try{await task()}catch(e){setError(e instanceof Error?e.message:'خطای نامشخص')}finally{setBusy(false)}
 }
 async function refresh(t=token){setRows(await api<Router[]>(base,t))}
 function field<K extends keyof Form>(key:K,value:Form[K]){setForm(f=>({...f,[key]:value}))}
 function clear(){setForm({...blank});setEdit('');setAdvanced(false)}
 function logout(){setToken('');setRows([]);setChecks({});setPage('dashboard');setSnapshot(null);setTested('');setTestedId('');clear();setPassword('');setNotice('');setError('')}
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
   setSnapshot(data);setTested(r.label);setTestedId(r.id);setChecks(c=>({...c,[r.id]:true}));setNotice('ارتباط امن و احراز هویت موفق بود.');
 })}
 async function createUser(e:React.FormEvent){e.preventDefault();if(!testedId)return;await run(async()=>{
   await api(base+'/'+testedId+'/users',token,'POST',{name:newUserName,password:newUserPassword,customer:newUserCustomer});
   setNewUserName('');setNewUserPassword('');setSnapshot(null);
   const r=rows.find(x=>x.id===testedId);if(r)await test(r);
   setNotice('کاربر در User Manager ایجاد شد.');
 })}
 async function remove(r:Router){
   if(!window.confirm('حذف '+r.label+' فقط از فهرست CRM؟'))return;
   await run(async()=>{await api(base+'/'+r.id,token,'DELETE');if(edit===r.id)clear();setSnapshot(null);setTested('');await refresh();setNotice('از فهرست CRM حذف شد. تنظیمات روتر تغییر نکرد.')});
 }
 return <main dir="rtl"><aside><div className="brand"><span className="brand-mark">M</span><div><h2>MikroCRM</h2><small>NETWORK & SUBSCRIBER MANAGER</small></div></div>{token&&<><div className="side-caption">فضای کاری</div><nav aria-label="منوی اصلی"><button type="button" aria-current={page==='dashboard'?'page':undefined} onClick={()=>setPage('dashboard')}>▦ <span>داشبورد</span></button><button type="button" aria-current={page==='routers'?'page':undefined} onClick={()=>setPage('routers')}>◈ <span>روترها و اتصال</span></button><button type="button" disabled>◎ <span>مشترکین</span><em>به‌زودی</em></button><button type="button" disabled>▤ <span>پروفایل‌ها</span><em>به‌زودی</em></button><button type="button" disabled>↗ <span>فروش و تمدید</span><em>به‌زودی</em></button><button type="button" disabled>♙ <span>نمایندگان</span><em>به‌زودی</em></button><div className="side-caption">مدیریت</div><button type="button" disabled>⚙ <span>تنظیمات</span></button></nav><div className="side-bottom"><span className="online-dot"></span> سرویس CRM فعال<button onClick={logout} disabled={busy}>خروج از حساب</button></div></>}</aside><section className="workspace">
 <header className="topbar"><div><span className="eyebrow">MIKROCRM / CONTROL CENTER</span><h1>{token&&page==='dashboard'?'نمای کلی شبکه':'مدیریت روترها'}</h1></div><div className="topbar-meta"><span className="status-pill"><i></i> {status}</span><span className="avatar">{(username||'A').slice(0,1).toUpperCase()}</span></div></header>
 {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {!token?<article><h2>ورود مدیر</h2><form onSubmit={login}><label>نام کاربری <input required autoComplete="username" value={username} onChange={e=>setUsername(e.target.value)}/></label><label>رمز عبور <input required type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)}/></label><button disabled={busy}>ورود</button></form></article>:page==='dashboard'?<><div className="metric-grid"><article className="metric-card"><span>کل روترهای ثبت‌شده</span><strong>{rows.length}</strong><small>دستگاه در فضای کاری</small></article><article className="metric-card"><span>اتصال‌های تأییدشده</span><strong>{rows.filter(r=>checks[r.id]).length}</strong><small>در نشست فعلی</small></article><article className="metric-card"><span>مشترکین</span><strong>—</strong><small>پس از فعال‌سازی User Manager</small></article><article className="metric-card"><span>وضعیت سرویس</span><strong className="metric-live">●</strong><small>{status}</small></article></div><article className="panel-card"><div className="panel-heading"><div><span className="eyebrow">GETTING STARTED</span><h2>شروع مدیریت شبکه</h2></div><button onClick={()=>setPage('routers')}>افزودن یا مدیریت روتر <b>←</b></button></div><p>برای شروع، روتر MikroTik خود را ثبت کنید، اتصال امن را بررسی کنید و سپس سرویس User Manager را به فضای کاری متصل کنید.</p><div className="setup-steps"><div><b>01</b><span>ثبت روتر</span></div><div><b>02</b><span>بررسی اتصال امن</span></div><div><b>03</b><span>آماده‌سازی مشترکین</span></div></div></article><article className="panel-card"><div className="panel-heading"><div><span className="eyebrow">YOUR DEVICES</span><h2>روترهای شما</h2></div><button className="subtle-button" onClick={()=>setPage('routers')}>مشاهده همه</button></div>{rows.length===0?<p>هنوز روتری ثبت نشده است.</p>:rows.slice(0,4).map(r=><div className="device-row" key={r.id}><span className="device-icon">⌁</span><div><b>{r.label}</b><small dir="ltr">{r.host}:{r.port}</small></div><span className="status-pill"><i></i>{checks[r.id]?'متصل':'ثبت‌شده'}</span></div>)}</article></>:<>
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
 {snapshot.users&&<><h3>کاربران User Manager ({snapshot.users.length})</h3><ul>{snapshot.users.map((u,i)=><li key={String(u['.id']??i)}>{u.name} — {u.disabled?'غیرفعال':'فعال'} <button type="button" disabled={busy} onClick={()=>run(async()=>{await api(base+'/'+testedId+'/users/'+encodeURIComponent(String(u['.id'])),token,'PATCH',{disabled:!u.disabled});const r=rows.find(x=>x.id===testedId);if(r)await test(r);setNotice('وضعیت کاربر تغییر کرد.')})}>{u.disabled?'فعال‌سازی':'غیرفعال‌سازی'}</button> <button type="button" disabled={busy} onClick={()=>{if(window.confirm('این کاربر از User Manager حذف شود؟'))run(async()=>{await api(base+'/'+testedId+'/users/'+encodeURIComponent(String(u['.id'])),token,'DELETE');const r=rows.find(x=>x.id===testedId);if(r)await test(r);setNotice('کاربر حذف شد.')})}}>حذف</button></li>)}</ul><form onSubmit={createUser}><label>نام کاربری جدید<input required maxLength={128} value={newUserName} onChange={e=>setNewUserName(e.target.value)}/></label><label>رمز عبور<input required type="password" autoComplete="new-password" value={newUserPassword} onChange={e=>setNewUserPassword(e.target.value)}/></label><label>Customer<input required value={newUserCustomer} onChange={e=>setNewUserCustomer(e.target.value)}/></label><button disabled={busy}>ایجاد کاربر در User Manager</button></form></>}
 {snapshot.profiles&&<><h3>پروفایل‌ها ({snapshot.profiles.length})</h3><ul>{snapshot.profiles.map((p,i)=><li key={i}>{p.name} — {p.validity}</li>)}</ul></>}</article>}
 </>}
 </section></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
