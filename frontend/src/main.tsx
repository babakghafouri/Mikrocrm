import React, {useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

type Router = {id:string;label:string;host:string;port:number;service_role:string;username:string};
type Form = Omit<Router,'id'> & {password:string;ca_pem:string};
type Snapshot = {identity:{name:string};resource:{version:string};user_manager?:{enabled:string;'use-profiles':string};users?:Record<string,string>[];profiles?:Record<string,string>[];sessions?:Record<string,string>[]};
type Profile = {'.id':string;name:string;'name-for-users'?:string;comment?:string;validity?:string;'starts-when'?:string};
type Limitation = {'.id':string;name:string;comment?:string;'download-limit'?:string;'upload-limit'?:string;'transfer-limit'?:string;'uptime-limit'?:string};
type ProfileLink = {'.id':string;profile:string;limitation:string;weekdays?:string};
type Assignment = {'.id':string;user:string;profile:string;'end-time'?:string;state?:string};
type Customer = {id:number;name:string;phone:string};
type BusinessPlan = {id:number;router_id:string;name:string;profile:string;price:number;duration_days:number;currency:string;is_active:boolean};
type SaleRow = {id:number;customer_id:number;plan_id:number;amount:number;paid:number;status:string;last_error?:string;router_username:string;plan_name:string;currency:string};
type Subscription = {id:number;sale_id:number;router_id:string;router_username:string;profile_name:string;assignment_id:string;state:string;router_end_time:string;customer_name:string;plan_name:string};
type Reseller = {id:number;user_id?:number;name:string;phone:string;commission_bps:number;wallet_currency:string;is_active:boolean;username?:string;balance:number};
type LedgerRow = {id:number;kind?:string;entry_type?:string;delta:number;detail?:string;description?:string;reference?:string;actor?:string;created_by?:string;created_at:string;sale_id?:number;currency?:string};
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
 const [page,setPage]=useState<'dashboard'|'routers'|'profiles'|'customers'|'sales'|'resellers'|'accounting'|'settings'>('dashboard');
 const [checks,setChecks]=useState<Record<string,boolean>>({});
 const [status,setStatus]=useState('در حال بررسی');
 const [token,setToken]=useState('');
 const [role,setRole]=useState('');
 const [username,setUsername]=useState('');
 const [password,setPassword]=useState('');
 const [passwordChange,setPasswordChange]=useState({current_password:'',new_password:'',confirm_password:''});
 const [rows,setRows]=useState<Router[]>([]);
 const [form,setForm]=useState<Form>(blank);
 const [edit,setEdit]=useState('');
 const [error,setError]=useState('');
 const [notice,setNotice]=useState('');
 const [busy,setBusy]=useState(false);
 const [snapshot,setSnapshot]=useState<Snapshot|null>(null);
 const [userStats,setUserStats]=useState<Record<string,string>|null>(null);
 const [tested,setTested]=useState('');
 const [testedId,setTestedId]=useState('');
 const [newUserName,setNewUserName]=useState('');
 const [newUserPassword,setNewUserPassword]=useState('');
 const [newUserGroup,setNewUserGroup]=useState('default');
 const [newUserSharedUsers,setNewUserSharedUsers]=useState(1);
 const [profiles,setProfiles]=useState<Profile[]>([]);
 const [limitations,setLimitations]=useState<Limitation[]>([]);
 const [profileLinks,setProfileLinks]=useState<ProfileLink[]>([]);
 const [assignments,setAssignments]=useState<Assignment[]>([]);
 const [selectedRouterId,setSelectedRouterId]=useState('');
 const [profileDraft,setProfileDraft]=useState({name:'',name_for_users:'',comment:'',validity:'30d',starts_when:'assigned',override_shared_users:'off'});
 const [limitationDraft,setLimitationDraft]=useState({name:'',comment:'',download_limit:0,upload_limit:0,transfer_limit:0,uptime_limit:'00:00:00',rate_limit_rx:'',rate_limit_tx:'',reset_counters_interval:'disabled'});
 const [linkDraft,setLinkDraft]=useState({profile:'',limitation:''});
 const [assignmentDraft,setAssignmentDraft]=useState({username:'',profile:''});
 const [customers,setCustomers]=useState<Customer[]>([]);
 const [businessPlans,setBusinessPlans]=useState<BusinessPlan[]>([]);
 const [businessSales,setBusinessSales]=useState<SaleRow[]>([]);
 const [subscriptions,setSubscriptions]=useState<Subscription[]>([]);
 const [resellers,setResellers]=useState<Reseller[]>([]);
 const [businessProfiles,setBusinessProfiles]=useState<Profile[]>([]);
 const [businessRouterId,setBusinessRouterId]=useState('');
 const [customerDraft,setCustomerDraft]=useState({name:'',phone:''});
 const [planDraft,setPlanDraft]=useState({name:'',profile:'',price:0,duration_days:30,currency:'IRR'});
 const [saleDraft,setSaleDraft]=useState({customer_id:0,plan_id:0,router_username:'',paid:0});
 const [userCreatePlanId,setUserCreatePlanId]=useState(0);
 const [userCreateDraft,setUserCreateDraft]=useState({name:'',password:'',group:'default',shared_users:1});
 const [paymentDraft,setPaymentDraft]=useState({sale_id:0,amount:0,method:'manual',reference:''});
 const [resellerDraft,setResellerDraft]=useState({username:'',password:'',name:'',phone:'',commission_bps:0,wallet_currency:'IRR'});
 const [creditDraft,setCreditDraft]=useState({reseller_id:0,amount:0,description:'شارژ اعتبار نماینده'});
 const [selectedLedger,setSelectedLedger]=useState<LedgerRow[]>([]);
 const [accounting,setAccounting]=useState<any>(null);
 const [accountingLedger,setAccountingLedger]=useState<LedgerRow[]>([]);
 const [salesByPlan,setSalesByPlan]=useState<any[]>([]);
 const [resellerPerformance,setResellerPerformance]=useState<any[]>([]);
 const [renewalDraft,setRenewalDraft]=useState({subscription_id:0,paid:0});
 useEffect(()=>{fetch('/api/ready').then(r=>setStatus(r.ok?'آماده':'دیتابیس در دسترس نیست')).catch(()=>setStatus('ارتباط برقرار نیست'));},[]);
 useEffect(()=>{
   if(!token)return;
   const load=async()=>{
     try{
       if(page==='customers')setCustomers(await api<Customer[]>('/api/crm/customers',token));
       if(page==='sales'){
         const result=await Promise.all([
           api<Customer[]>('/api/crm/customers',token),
           api<BusinessPlan[]>('/api/crm/business/plans',token),
           api<SaleRow[]>('/api/crm/business/sales',token),
           api<Subscription[]>('/api/crm/business/subscriptions',token)
         ]);
         setCustomers(result[0]);setBusinessPlans(result[1]);setBusinessSales(result[2]);setSubscriptions(result[3]);
         if(!businessRouterId&&rows.length)setBusinessRouterId(rows[0].id);
       }
       if(page==='resellers'){
         if(role==='reseller'){
           const mine=await api<Reseller>('/api/crm/business/resellers/me',token);
           setResellers([{...mine,username:username,balance:Number(mine.balance)}]);
         }else setResellers(await api<Reseller[]>('/api/crm/business/resellers',token));
       }
       if(page==='accounting'){
         const result=await Promise.all([
           api<any>('/api/crm/business/accounting/summary',token),
           api<LedgerRow[]>('/api/crm/business/accounting/ledger',token),
           api<any[]>('/api/crm/business/reports/sales-by-plan',token),
           api<any[]>('/api/crm/business/reports/reseller-performance',token)
         ]);
         setAccounting(result[0]);setAccountingLedger(result[1]);setSalesByPlan(result[2]);setResellerPerformance(result[3]);
       }
     }catch(e){setError(e instanceof Error?e.message:'خطا در دریافت اطلاعات صفحه')}
   };
   void load();
 },[token,page,role]);
 useEffect(()=>{
   if(!token||page!=='sales'||!businessRouterId)return;
   api<Profile[]>(base+'/'+businessRouterId+'/profiles',token)
     .then(setBusinessProfiles).catch(e=>setError(e instanceof Error?e.message:'خطا در دریافت پروفایل‌های روتر'));
 },[token,page,businessRouterId]);
 useEffect(()=>{
   if(!token||page!=='profiles'||!selectedRouterId)return;
   Promise.all([
     api<Profile[]>(base+'/'+selectedRouterId+'/profiles',token),
     api<Limitation[]>(base+'/'+selectedRouterId+'/limitations',token),
     api<ProfileLink[]>(base+'/'+selectedRouterId+'/profile-limitations',token)
   ]).then(([p,l,pl])=>{setProfiles(p);setLimitations(l);setProfileLinks(pl);})
     .catch(e=>setError(e instanceof Error?e.message:'خطا در دریافت پروفایل‌ها'));
 },[token,page,selectedRouterId]);
 async function run(task:()=>Promise<void>){
   setBusy(true);setError('');setNotice('');
   try{await task()}catch(e){setError(e instanceof Error?e.message:'خطای نامشخص')}finally{setBusy(false)}
 }
 async function refresh(t=token){setRows(await api<Router[]>(base,t))}
 function field<K extends keyof Form>(key:K,value:Form[K]){setForm(f=>({...f,[key]:value}))}
 function clear(){setForm({...blank});setEdit('');setAdvanced(false)}
 async function loadAssignments(usernameValue=assignmentDraft.username){
   if(!selectedRouterId||!usernameValue)return;
   setAssignments(await api<Assignment[]>(base+'/'+selectedRouterId+'/user-profiles?username='+encodeURIComponent(usernameValue),token));
 }
 async function createProfile(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api(base+'/'+selectedRouterId+'/profiles',token,'POST',profileDraft);
   setProfileDraft({name:'',name_for_users:'',comment:'',validity:'30d',starts_when:'assigned',override_shared_users:'off'});
   const [p,l,pl]=await Promise.all([api<Profile[]>(base+'/'+selectedRouterId+'/profiles',token),api<Limitation[]>(base+'/'+selectedRouterId+'/limitations',token),api<ProfileLink[]>(base+'/'+selectedRouterId+'/profile-limitations',token)]);
   setProfiles(p);setLimitations(l);setProfileLinks(pl);setNotice('پروفایل در User Manager ساخته شد.');
 })}
 async function createLimitation(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api(base+'/'+selectedRouterId+'/limitations',token,'POST',limitationDraft);
   setLimitationDraft({name:'',comment:'',download_limit:0,upload_limit:0,transfer_limit:0,uptime_limit:'00:00:00',rate_limit_rx:'',rate_limit_tx:'',reset_counters_interval:'disabled'});
   setLimitations(await api<Limitation[]>(base+'/'+selectedRouterId+'/limitations',token));setNotice('محدودیت ترافیکی ساخته شد.');
 })}
 async function linkLimitation(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api(base+'/'+selectedRouterId+'/profile-limitations',token,'POST',{...linkDraft});
   setProfileLinks(await api<ProfileLink[]>(base+'/'+selectedRouterId+'/profile-limitations',token));setNotice('محدودیت به پروفایل متصل شد.');
 })}
 async function assignProfile(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api(base+'/'+selectedRouterId+'/users/'+encodeURIComponent(assignmentDraft.username)+'/profiles',token,'POST',{profile:assignmentDraft.profile});
   await loadAssignments();setNotice('پروفایل به کاربر تخصیص داده شد.');
 })}
 async function createCustomer(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/customers',token,'POST',customerDraft);
   setCustomerDraft({name:'',phone:''});setCustomers(await api<Customer[]>('/api/crm/customers',token));setNotice('مشترک ثبت شد.');
 })}
 async function createBusinessPlan(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/plans',token,'POST',{...planDraft,router_id:businessRouterId});
   setBusinessPlans(await api<BusinessPlan[]>('/api/crm/business/plans',token));setNotice('پلن فروش به کاتالوگ اضافه شد.');
 })}
 async function createPlanUser(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/plans/'+userCreatePlanId+'/users',token,'POST',userCreateDraft);
   setSaleDraft(v=>({...v,plan_id:userCreatePlanId,router_username:userCreateDraft.name}));
   setUserCreateDraft({name:'',password:'',group:'default',shared_users:1});
   setNotice('کاربر در User Manager ساخته شد و نام کاربری و پلن در فرم فروش قرار گرفت. رمز عبور در CRM ذخیره نمی‌شود؛ آن را جداگانه در اختیار مشترک قرار دهید.');
 })}
 async function createSale(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/sales',token,'POST',{...saleDraft,idempotency_key:crypto.randomUUID().replace(/-/g,'')});
   const [sales,subs]=await Promise.all([api<SaleRow[]>('/api/crm/business/sales',token),api<Subscription[]>('/api/crm/business/subscriptions',token)]);
   setBusinessSales(sales);setSubscriptions(subs);setNotice('فروش ثبت شد؛ وضعیت تأمین سرویس در فهرست فروش مشخص است.');
 })}
 async function recordPayment(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/sales/'+paymentDraft.sale_id+'/payments',token,'POST',{
     amount:paymentDraft.amount,method:paymentDraft.method,reference:paymentDraft.reference,
     idempotency_key:crypto.randomUUID().replace(/-/g,'')
   });
   const [sales,subs]=await Promise.all([api<SaleRow[]>('/api/crm/business/sales',token),api<Subscription[]>('/api/crm/business/subscriptions',token)]);
   setBusinessSales(sales);setSubscriptions(subs);setPaymentDraft({sale_id:0,amount:0,method:'manual',reference:''});setNotice('دریافت وجه ثبت شد و در صورت تسویه، تأمین سرویس انجام شد.');
 })}
 async function renewSubscription(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/subscriptions/'+renewalDraft.subscription_id+'/renew',token,'POST',{
     paid:renewalDraft.paid,idempotency_key:crypto.randomUUID().replace(/-/g,'')
   });
   const [sales,subs]=await Promise.all([api<SaleRow[]>('/api/crm/business/sales',token),api<Subscription[]>('/api/crm/business/subscriptions',token)]);
   setBusinessSales(sales);setSubscriptions(subs);setNotice('درخواست تمدید ثبت شد.');
 })}
 async function cancelSubscription(id:number){if(!window.confirm('اشتراک و تخصیص پروفایل آن در User Manager لغو شود؟'))return;await run(async()=>{
   await api('/api/crm/business/subscriptions/'+id+'/cancel',token,'POST');
   setSubscriptions(await api<Subscription[]>('/api/crm/business/subscriptions',token));setNotice('اشتراک لغو شد.');
 })}
 async function createReseller(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/resellers',token,'POST',resellerDraft);
   setResellerDraft({username:'',password:'',name:'',phone:'',commission_bps:0,wallet_currency:'IRR'});
   setResellers(await api<Reseller[]>('/api/crm/business/resellers',token));setNotice('حساب نماینده ایجاد شد.');
 })}
 async function creditReseller(e:React.FormEvent){e.preventDefault();await run(async()=>{
   await api('/api/crm/business/resellers/'+creditDraft.reseller_id+'/credit',token,'POST',{
     amount:creditDraft.amount,description:creditDraft.description,idempotency_key:crypto.randomUUID().replace(/-/g,'')
   });
   setResellers(await api<Reseller[]>('/api/crm/business/resellers',token));setNotice('اعتبار نماینده شارژ شد.');
 })}
 async function showResellerLedger(id:number){await run(async()=>{
   setSelectedLedger(await api<LedgerRow[]>('/api/crm/business/resellers/'+id+'/ledger',token));
 })}
 function logout(){setToken('');setRole('');setRows([]);setChecks({});setPage('dashboard');setSnapshot(null);setUserStats(null);setTested('');setTestedId('');clear();setPassword('');setPasswordChange({current_password:'',new_password:'',confirm_password:''});setNotice('');setError('')}
 async function login(e:React.FormEvent){e.preventDefault();await run(async()=>{
   const result=await api<{access_token:string}>('/api/auth/login','','POST',{username,password});
   setPassword('');setToken(result.access_token);const me=await api<{role:string}>('/api/auth/me',result.access_token);setRole(me.role);if(me.role!=='reseller')await refresh(result.access_token);else{setRows([]);setPage('sales');}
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
   await api(base+'/'+testedId+'/users',token,'POST',{name:newUserName,password:newUserPassword,group:newUserGroup,shared_users:newUserSharedUsers});
   setNewUserName('');setNewUserPassword('');setNewUserGroup('default');setNewUserSharedUsers(1);setSnapshot(null);
   const r=rows.find(x=>x.id===testedId);if(r)await test(r);
   setNotice('کاربر در User Manager ایجاد شد.');
 })}
 async function remove(r:Router){
   if(!window.confirm('حذف '+r.label+' فقط از فهرست CRM؟'))return;
   await run(async()=>{await api(base+'/'+r.id,token,'DELETE');if(edit===r.id)clear();setSnapshot(null);setTested('');await refresh();setNotice('از فهرست CRM حذف شد. تنظیمات روتر تغییر نکرد.')});
 }
 return <main dir="rtl"><aside><div className="brand"><span className="brand-mark">M</span><div><h2>MikroCRM</h2><small>NETWORK & SUBSCRIBER MANAGER</small></div></div>{token&&<><div className="side-caption">فضای کاری</div><nav aria-label="منوی اصلی"><button type="button" aria-current={page==='dashboard'?'page':undefined} onClick={()=>setPage('dashboard')}>▦ <span>داشبورد</span></button>{role!=='reseller'&&<button type="button" aria-current={page==='routers'?'page':undefined} onClick={()=>setPage('routers')}>◈ <span>روترها و اتصال</span></button>}<button type="button" aria-current={page==='customers'?'page':undefined} onClick={()=>setPage('customers')}>◎ <span>مشترکین</span></button>{role!=='reseller'&&<button type="button" aria-current={page==='profiles'?'page':undefined} onClick={()=>{setPage('profiles');if(!selectedRouterId&&rows.length)setSelectedRouterId(rows[0].id)}}>▤ <span>پروفایل‌ها</span></button>}<button type="button" aria-current={page==='sales'?'page':undefined} onClick={()=>{setPage('sales');if(!businessRouterId&&rows.length)setBusinessRouterId(rows[0].id)}}>↗ <span>فروش و تمدید</span></button><button type="button" aria-current={page==='resellers'?'page':undefined} onClick={()=>setPage('resellers')}>♙ <span>{role==='reseller'?'حساب نمایندگی':'نمایندگان'}</span></button><div className="side-caption">مدیریت</div>{role!=='reseller'&&<button type="button" aria-current={page==='accounting'?'page':undefined} onClick={()=>setPage('accounting')}>▥ <span>حسابداری</span></button>}<button type="button" aria-current={page==='settings'?'page':undefined} onClick={()=>setPage('settings')}>⚙ <span>تنظیمات</span></button></nav><div className="side-bottom"><span className="online-dot"></span> سرویس CRM فعال<button onClick={logout} disabled={busy}>خروج از حساب</button></div></>}</aside><section className="workspace">
 <header className="topbar"><div><span className="eyebrow">MIKROCRM / CONTROL CENTER</span><h1>{page==='dashboard'?'نمای کلی شبکه':page==='profiles'?'پروفایل‌ها و محدودیت‌ها':page==='customers'?'مدیریت مشترکین':page==='sales'?'فروش و تمدید':page==='resellers'?'مدیریت نمایندگان':page==='accounting'?'گزارش‌ها و حسابداری':'مدیریت روترها'}</h1></div><div className="topbar-meta"><span className="status-pill"><i></i> {status}</span><span className="avatar">{(username||'A').slice(0,1).toUpperCase()}</span></div></header>
 {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {!token?<article><h2>ورود مدیر</h2><form onSubmit={login}><label>نام کاربری <input required autoComplete="username" value={username} onChange={e=>setUsername(e.target.value)}/></label><label>رمز عبور <input required type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)}/></label><button disabled={busy}>ورود</button></form></article>:page==='customers'?<>
 <article><h2>ثبت مشترک جدید</h2><form onSubmit={createCustomer}>
 <label>نام و نام خانوادگی<input required maxLength={150} value={customerDraft.name} onChange={e=>setCustomerDraft(v=>({...v,name:e.target.value}))}/></label>
 <label>شماره تماس<input maxLength={40} value={customerDraft.phone} onChange={e=>setCustomerDraft(v=>({...v,phone:e.target.value}))}/></label>
 <button disabled={busy}>ثبت مشترک</button></form></article>
 <article><h2>فهرست مشترکین ({customers.length})</h2>{customers.map(c=><div key={c.id}><b>{c.name}</b><p>{c.phone||'بدون شماره تماس'} · شناسه: {c.id}</p></div>)}</article>
 </>:page==='sales'?<>
 {role!=='reseller'&&<article><h2>تعریف پلن فروش متصل به User Manager</h2>
 <label>روتر<select value={businessRouterId} onChange={e=>setBusinessRouterId(e.target.value)}><option value="">انتخاب روتر</option>{rows.filter(r=>r.service_role!=='nas').map(r=><option key={r.id} value={r.id}>{r.label} — {r.host}</option>)}</select></label>
 <form onSubmit={createBusinessPlan}>
 <label>نام پلن<input required value={planDraft.name} onChange={e=>setPlanDraft(v=>({...v,name:e.target.value}))}/></label>
 <label>پروفایل User Manager<select required value={planDraft.profile} onChange={e=>setPlanDraft(v=>({...v,profile:e.target.value}))}><option value="">انتخاب پروفایل</option>{businessProfiles.map(p=><option key={p['.id']} value={p.name}>{p.name}</option>)}</select></label>
 <label>قیمت (واحد پول انتخابی)<input type="number" min="0" required value={planDraft.price} onChange={e=>setPlanDraft(v=>({...v,price:Number(e.target.value)}))}/></label>
 <label>مدت پلن (روز)<input type="number" min="1" max="3650" required value={planDraft.duration_days} onChange={e=>setPlanDraft(v=>({...v,duration_days:Number(e.target.value)}))}/></label>
 <label>واحد پول<select value={planDraft.currency} onChange={e=>setPlanDraft(v=>({...v,currency:e.target.value}))}><option value="IRR">IRR</option><option value="IRT">IRT</option><option value="EUR">EUR</option><option value="USD">USD</option></select></label>
 <button disabled={busy||!businessRouterId}>ثبت پلن</button></form>
 <h3>کاتالوگ پلن‌ها</h3>{businessPlans.map(p=><div key={p.id}><b>{p.name}</b><p>{p.profile} · {p.duration_days} روز · {p.price.toLocaleString()} {p.currency} · {p.is_active?'فعال':'غیرفعال'}</p></div>)}
 </article>}
 <article><h2>ایجاد حساب مشترک در User Manager</h2><p>با انتخاب پلن، حساب روی روتر متصل به همان پلن ساخته می‌شود. رمز عبور در CRM نگهداری نمی‌شود.</p><form onSubmit={createPlanUser}>
 <label>پلن و روتر مقصد<select required value={userCreatePlanId||''} onChange={e=>setUserCreatePlanId(Number(e.target.value))}><option value="">انتخاب پلن</option>{businessPlans.filter(p=>p.is_active&&(role!=='reseller'||p.currency===resellers[0]?.wallet_currency)).map(p=><option key={p.id} value={p.id}>{p.name} · {p.profile} · {p.currency}</option>)}</select></label>
 <label>نام کاربری<input required maxLength={128} value={userCreateDraft.name} onChange={e=>setUserCreateDraft(v=>({...v,name:e.target.value}))}/></label>
 <label>رمز عبور اولیه<input required minLength={8} type="password" autoComplete="new-password" value={userCreateDraft.password} onChange={e=>setUserCreateDraft(v=>({...v,password:e.target.value}))}/></label>
 <label>گروه User Manager<input required value={userCreateDraft.group} onChange={e=>setUserCreateDraft(v=>({...v,group:e.target.value}))}/></label>
 <label>تعداد نشست همزمان<input type="number" min="1" max="1000" value={userCreateDraft.shared_users} onChange={e=>setUserCreateDraft(v=>({...v,shared_users:Number(e.target.value)}))}/></label>
 <button disabled={busy||!userCreatePlanId}>ساخت کاربر و آماده‌سازی فروش</button></form></article>
 <article><h2>ثبت فروش و فعال‌سازی اشتراک</h2><form onSubmit={createSale}>
 <label>مشترک<select required value={saleDraft.customer_id||''} onChange={e=>setSaleDraft(v=>({...v,customer_id:Number(e.target.value)}))}><option value="">انتخاب مشترک</option>{customers.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
 <label>پلن<select required value={saleDraft.plan_id||''} onChange={e=>setSaleDraft(v=>({...v,plan_id:Number(e.target.value)}))}><option value="">انتخاب پلن</option>{businessPlans.filter(p=>p.is_active&&(role!=='reseller'||p.currency===resellers[0]?.wallet_currency)).map(p=><option key={p.id} value={p.id}>{p.name} — {p.price.toLocaleString()} {p.currency}</option>)}</select></label>
 <label>نام کاربری User Manager<input required value={saleDraft.router_username} onChange={e=>setSaleDraft(v=>({...v,router_username:e.target.value}))}/></label>
 <label>مبلغ دریافتی اولیه<input type="number" min="0" required value={saleDraft.paid} onChange={e=>setSaleDraft(v=>({...v,paid:Number(e.target.value)}))}/></label>
 <button disabled={busy||!customers.length||!businessPlans.length}>ثبت فروش</button></form>
 <h3>فروش‌ها ({businessSales.length})</h3>{businessSales.map(sale=><div key={sale.id}><b>فروش #{sale.id} — {sale.plan_name}</b><p>مشترک #{sale.customer_id} · کاربر {sale.router_username} · {sale.paid.toLocaleString()} / {sale.amount.toLocaleString()} {sale.currency} · وضعیت: {sale.status}{sale.last_error?' · '+sale.last_error:''}</p><button disabled={busy||sale.status==='active'} onClick={()=>setPaymentDraft({sale_id:sale.id,amount:Math.max(0,sale.amount-sale.paid),method:'manual',reference:''})}>ثبت دریافت وجه</button><button disabled={busy||sale.status==='active'||sale.paid<sale.amount} onClick={()=>run(async()=>{await api('/api/crm/business/sales/'+sale.id+'/provision',token,'POST');const [sales,subs]=await Promise.all([api<SaleRow[]>('/api/crm/business/sales',token),api<Subscription[]>('/api/crm/business/subscriptions',token)]);setBusinessSales(sales);setSubscriptions(subs);setNotice('تلاش مجدد برای تأمین سرویس انجام شد.')})}>تلاش مجدد برای فعال‌سازی</button></div>)}
 </article>
 <article><h2>ثبت دریافت وجه</h2><form onSubmit={recordPayment}>
 <label>فروش<select required value={paymentDraft.sale_id||''} onChange={e=>setPaymentDraft(v=>({...v,sale_id:Number(e.target.value)}))}><option value="">انتخاب فروش</option>{businessSales.filter(x=>x.status!=='active').map(x=><option key={x.id} value={x.id}>#{x.id} — مانده {(x.amount-x.paid).toLocaleString()}</option>)}</select></label>
 <label>مبلغ دریافتی<input type="number" min="1" required value={paymentDraft.amount} onChange={e=>setPaymentDraft(v=>({...v,amount:Number(e.target.value)}))}/></label>
 <label>روش دریافت<select value={paymentDraft.method} onChange={e=>setPaymentDraft(v=>({...v,method:e.target.value}))}><option value="manual">دستی</option><option value="cash">نقدی</option><option value="pos">کارت‌خوان</option><option value="bank_transfer">انتقال بانکی</option></select></label>
 <label>شماره پیگیری<input value={paymentDraft.reference} onChange={e=>setPaymentDraft(v=>({...v,reference:e.target.value}))}/></label>
 <button disabled={busy||!paymentDraft.sale_id}>ثبت پرداخت</button></form>
 </article>
 <article><h2>اشتراک‌های فعال و تمدید</h2>{subscriptions.map(sub=><div key={sub.id}><b>{sub.customer_name} — {sub.plan_name}</b><p>کاربر: {sub.router_username} · وضعیت: {sub.state} · پایان ثبت‌شده در روتر: {sub.router_end_time||'هنوز توسط روتر گزارش نشده'}</p><button disabled={busy} onClick={()=>run(async()=>{const updated=await api<Subscription>('/api/crm/business/subscriptions/'+sub.id+'/sync',token,'POST');setSubscriptions(v=>v.map(x=>x.id===sub.id?{...x,...updated}:x));setNotice('وضعیت اشتراک از User Manager به‌روزرسانی شد.')})}>همگام‌سازی وضعیت</button><button disabled={busy} onClick={()=>setRenewalDraft({subscription_id:sub.id,paid:0})}>آماده‌سازی تمدید</button>{role!=='reseller'&&<button disabled={busy||sub.state==='cancelled'} onClick={()=>cancelSubscription(sub.id)}>لغو اشتراک</button>}</div>)}
 <form onSubmit={renewSubscription}><label>اشتراک برای تمدید<select required value={renewalDraft.subscription_id||''} onChange={e=>setRenewalDraft(v=>({...v,subscription_id:Number(e.target.value)}))}><option value="">انتخاب اشتراک</option>{subscriptions.filter(x=>x.state!=='cancelled').map(x=><option key={x.id} value={x.id}>#{x.id} — {x.customer_name} — {x.plan_name}</option>)}</select></label><label>مبلغ پرداخت تمدید<input type="number" min="0" value={renewalDraft.paid} onChange={e=>setRenewalDraft(v=>({...v,paid:Number(e.target.value)}))}/></label><button disabled={busy||!renewalDraft.subscription_id}>ثبت تمدید</button></form>
 </article>
 </>:page==='resellers'?<>
 {role!=='reseller'&&<article><h2>ایجاد حساب نماینده فروش</h2><form onSubmit={createReseller}>
 <label>نام نماینده<input required value={resellerDraft.name} onChange={e=>setResellerDraft(v=>({...v,name:e.target.value}))}/></label>
 <label>شماره تماس<input value={resellerDraft.phone} onChange={e=>setResellerDraft(v=>({...v,phone:e.target.value}))}/></label>
 <label>نام کاربری ورود<input required minLength={3} value={resellerDraft.username} onChange={e=>setResellerDraft(v=>({...v,username:e.target.value}))}/></label>
 <label>رمز عبور (حداقل ۱۴ نویسه)<input required minLength={14} type="password" value={resellerDraft.password} onChange={e=>setResellerDraft(v=>({...v,password:e.target.value}))}/></label>
 <label>واحد پول کیف اعتبار<select value={resellerDraft.wallet_currency} onChange={e=>setResellerDraft(v=>({...v,wallet_currency:e.target.value}))}><option value="IRR">IRR</option><option value="IRT">IRT</option><option value="EUR">EUR</option><option value="USD">USD</option></select></label>
 <label>کمیسیون (Basis Points؛ ۱۰۰ = ۱٪)<input type="number" min="0" max="5000" value={resellerDraft.commission_bps} onChange={e=>setResellerDraft(v=>({...v,commission_bps:Number(e.target.value)}))}/></label>
 <button disabled={busy}>ساخت حساب نماینده</button></form></article>}
 {role!=='reseller'&&<article><h2>شارژ اعتبار نماینده</h2><form onSubmit={creditReseller}>
 <label>نماینده<select required value={creditDraft.reseller_id||''} onChange={e=>setCreditDraft(v=>({...v,reseller_id:Number(e.target.value)}))}><option value="">انتخاب نماینده</option>{resellers.map(r=><option key={r.id} value={r.id}>{r.name} — مانده {Number(r.balance).toLocaleString()} {r.wallet_currency}</option>)}</select></label>
 <label>مبلغ شارژ<input type="number" min="1" required value={creditDraft.amount} onChange={e=>setCreditDraft(v=>({...v,amount:Number(e.target.value)}))}/></label>
 <label>شرح<input value={creditDraft.description} onChange={e=>setCreditDraft(v=>({...v,description:e.target.value}))}/></label>
 <button disabled={busy||!creditDraft.reseller_id}>ثبت شارژ</button></form></article>}
 <article><h2>{role==='reseller'?'حساب و دفتر اعتبار من':'نمایندگان ('+resellers.length+')'}</h2>{resellers.map(r=><div key={r.id}><b>{r.name} — {r.username}</b><p>اعتبار: {Number(r.balance).toLocaleString()} {r.wallet_currency} · کمیسیون: {(r.commission_bps/100).toFixed(2)}٪ · {r.is_active?'فعال':'غیرفعال'}</p><button disabled={busy} onClick={()=>showResellerLedger(r.id)}>دفتر حساب</button>{role!=='reseller'&&<button disabled={busy} onClick={()=>run(async()=>{await api('/api/crm/business/resellers/'+r.id+'/active?is_active='+String(!r.is_active),token,'PATCH');setResellers(await api<Reseller[]>('/api/crm/business/resellers',token));setNotice('وضعیت حساب نماینده تغییر کرد.')})}>{r.is_active?'غیرفعال‌سازی':'فعال‌سازی'}</button>}</div>)}
 <h3>گردش حساب انتخاب‌شده</h3>{selectedLedger.map(l=><div key={l.id}><b>{l.entry_type||l.kind}</b><p>{l.delta.toLocaleString()} · {l.description||l.detail||''} · {l.created_at}</p></div>)}
 </article>
 </>:page==='accounting'?<>
 <article><h2>خلاصه مالی</h2>{accounting?<><div className="metric-grid"><article className="metric-card"><span>تعداد نمایندگان</span><strong>{accounting.resellers.reseller_count}</strong></article></div><h3>فروش و مطالبات به تفکیک ارز</h3>{accounting.sales.map((v:any)=><p key={v.currency}><b>{v.currency}</b> · فروش: {v.sale_count} · فاکتورها: {Number(v.invoiced).toLocaleString()} · دریافتی: {Number(v.received).toLocaleString()} · مطالبات: {Number(v.receivable).toLocaleString()}</p>)}<h3>دریافتی‌ها به تفکیک ارز</h3>{accounting.payments.map((v:any)=><p key={v.currency}>{v.currency} · {v.payment_count} پرداخت · {Number(v.total).toLocaleString()}</p>)}<h3>کمیسیون نمایندگان</h3>{accounting.reseller_commissions.map((v:any)=><p key={v.currency}>{v.currency} · {Number(v.total).toLocaleString()}</p>)}<h3>مانده کیف پول نمایندگان</h3>{accounting.reseller_wallet_balances.map((v:any)=><p key={v.currency}>{v.currency} · {Number(v.balance).toLocaleString()}</p>)}</>:<p>در حال دریافت اطلاعات حسابداری...</p>}</article>
 <article><h2>دفتر کل و گردش مالی</h2>{accountingLedger.map(l=><div key={l.kind+'-'+l.id}><b>{l.kind} · {l.detail}</b><p>{Number(l.delta).toLocaleString()} {l.currency||''} · {l.actor} · {l.created_at} · فروش #{l.sale_id||'—'}</p></div>)}</article>
 <article><h2>گزارش فروش به تفکیک پلن</h2>{salesByPlan.map(p=><div key={p.plan_id}><b>{p.plan_name}</b><p>فروش: {p.sales} · فاکتور: {Number(p.invoiced).toLocaleString()} · دریافتی: {Number(p.received).toLocaleString()} · مانده: {Number(p.receivable).toLocaleString()} {p.currency}</p></div>)}</article>
 <article><h2>عملکرد نمایندگان</h2>{resellerPerformance.map(r=><div key={r.id}><b>{r.name} — {r.username}</b><p>فروش: {r.sales_count} · مبلغ فروش: {Number(r.sales_amount).toLocaleString()} · کمیسیون: {Number(r.commission_total).toLocaleString()} · اعتبار: {Number(r.wallet_balance).toLocaleString()} {r.wallet_currency}</p></div>)}</article>
 </>:page==='settings'?<>
 <article><h2>امنیت حساب کاربری</h2><p>برای تعویض رمز عبور، رمز فعلی و رمز جدید را وارد کنید. رمز جدید باید حداقل ۱۴ نویسه داشته باشد.</p><form onSubmit={async e=>{e.preventDefault();if(passwordChange.new_password!==passwordChange.confirm_password){setError('تکرار رمز جدید یکسان نیست');return;}await run(async()=>{await api('/api/auth/change-password',token,'POST',{current_password:passwordChange.current_password,new_password:passwordChange.new_password});setPasswordChange({current_password:'',new_password:'',confirm_password:''});setToken('');setRole('');setRows([]);setPage('dashboard');setNotice('رمز عبور تغییر کرد و نشست‌های قبلی باطل شدند. لطفاً دوباره وارد شوید.')})}}>
 <label>رمز عبور فعلی<input required type="password" autoComplete="current-password" value={passwordChange.current_password} onChange={e=>setPasswordChange(v=>({...v,current_password:e.target.value}))}/></label>
 <label>رمز عبور جدید<input required minLength={14} type="password" autoComplete="new-password" value={passwordChange.new_password} onChange={e=>setPasswordChange(v=>({...v,new_password:e.target.value}))}/></label>
 <label>تکرار رمز جدید<input required minLength={14} type="password" autoComplete="new-password" value={passwordChange.confirm_password} onChange={e=>setPasswordChange(v=>({...v,confirm_password:e.target.value}))}/></label>
 <button disabled={busy}>تغییر رمز عبور</button></form></article>
 </>:page==='profiles'?<>
 <article><h2>انتخاب روتر</h2><label>روتر User Manager<select value={selectedRouterId} onChange={e=>setSelectedRouterId(e.target.value)}><option value="">انتخاب روتر</option>{rows.filter(r=>r.service_role!=='nas').map(r=><option key={r.id} value={r.id}>{r.label} — {r.host}</option>)}</select></label></article>
 {selectedRouterId&&<>
 <article><h2>ساخت پروفایل سرویس</h2><form onSubmit={createProfile}>
 <label>نام فنی پروفایل<input required maxLength={128} value={profileDraft.name} onChange={e=>setProfileDraft(v=>({...v,name:e.target.value}))}/></label>
 <label>نام نمایشی<input maxLength={128} value={profileDraft.name_for_users} onChange={e=>setProfileDraft(v=>({...v,name_for_users:e.target.value}))}/></label>
 <label>مدت اعتبار<input required placeholder="30d" value={profileDraft.validity} onChange={e=>setProfileDraft(v=>({...v,validity:e.target.value}))}/></label>
 <label>شروع اعتبار<select value={profileDraft.starts_when} onChange={e=>setProfileDraft(v=>({...v,starts_when:e.target.value}))}><option value="assigned">از زمان تخصیص</option><option value="first-auth">از اولین اتصال</option></select></label>
 <label>تعداد نشست همزمان<select value={profileDraft.override_shared_users} onChange={e=>setProfileDraft(v=>({...v,override_shared_users:e.target.value}))}><option value="off">طبق تنظیم کاربر</option><option value="1">۱</option><option value="2">۲</option><option value="unlimited">نامحدود</option></select></label>
 <label>توضیحات<input maxLength={255} value={profileDraft.comment} onChange={e=>setProfileDraft(v=>({...v,comment:e.target.value}))}/></label>
 <button disabled={busy}>ساخت پروفایل</button></form>
 <h3>پروفایل‌های روتر ({profiles.length})</h3>{profiles.map(p=><div key={p['.id']}><b>{p.name}</b><p>{p['name-for-users']} · اعتبار: {p.validity} · شروع: {p['starts-when']}</p><button disabled={busy} onClick={()=>{const name=window.prompt('نام پروفایل',p.name);if(name!==null&&name.trim())run(async()=>{await api(base+'/'+selectedRouterId+'/profiles/'+encodeURIComponent(p['.id']),token,'PATCH',{name:name.trim()});setProfiles(await api<Profile[]>(base+'/'+selectedRouterId+'/profiles',token));setNotice('پروفایل ویرایش شد.')})}}>ویرایش نام</button><button disabled={busy} onClick={()=>{if(window.confirm('پروفایل حذف شود؟'))run(async()=>{await api(base+'/'+selectedRouterId+'/profiles/'+encodeURIComponent(p['.id']),token,'DELETE');setProfiles(await api<Profile[]>(base+'/'+selectedRouterId+'/profiles',token));setNotice('پروفایل حذف شد.')})}}>حذف پروفایل</button></div>)}
 </article>
 <article><h2>تعریف محدودیت پهنای باند و حجم</h2><form onSubmit={createLimitation}>
 <label>نام محدودیت<input required value={limitationDraft.name} onChange={e=>setLimitationDraft(v=>({...v,name:e.target.value}))}/></label>
 <label>حجم دانلود (Bytes)<input type="number" min="0" value={limitationDraft.download_limit} onChange={e=>setLimitationDraft(v=>({...v,download_limit:Number(e.target.value)}))}/></label>
 <label>حجم آپلود (Bytes)<input type="number" min="0" value={limitationDraft.upload_limit} onChange={e=>setLimitationDraft(v=>({...v,upload_limit:Number(e.target.value)}))}/></label>
 <label>حجم کل (Bytes)<input type="number" min="0" value={limitationDraft.transfer_limit} onChange={e=>setLimitationDraft(v=>({...v,transfer_limit:Number(e.target.value)}))}/></label>
 <label>سقف زمان اتصال<input value={limitationDraft.uptime_limit} onChange={e=>setLimitationDraft(v=>({...v,uptime_limit:e.target.value}))}/></label>
 <label>سرعت آپلود کاربر (RX)<input value={limitationDraft.rate_limit_rx} onChange={e=>setLimitationDraft(v=>({...v,rate_limit_rx:e.target.value}))}/></label>
 <label>سرعت دانلود کاربر (TX)<input value={limitationDraft.rate_limit_tx} onChange={e=>setLimitationDraft(v=>({...v,rate_limit_tx:e.target.value}))}/></label>
 <label>بازه صفرشدن آمار<select value={limitationDraft.reset_counters_interval} onChange={e=>setLimitationDraft(v=>({...v,reset_counters_interval:e.target.value}))}><option value="disabled">غیرفعال</option><option value="daily">روزانه</option><option value="weekly">هفتگی</option><option value="monthly">ماهانه</option><option value="hourly">ساعتی</option></select></label><label>توضیحات<input value={limitationDraft.comment} onChange={e=>setLimitationDraft(v=>({...v,comment:e.target.value}))}/></label>
 <button disabled={busy}>ساخت محدودیت</button></form>
 <h3>محدودیت‌های موجود ({limitations.length})</h3>{limitations.map(l=><div key={l['.id']}><b>{l.name}</b><p>دانلود: {l['download-limit']||'0'} · آپلود: {l['upload-limit']||'0'} · کل: {l['transfer-limit']||'0'}</p><button disabled={busy} onClick={()=>{const name=window.prompt('نام محدودیت',l.name);if(name!==null&&name.trim())run(async()=>{await api(base+'/'+selectedRouterId+'/limitations/'+encodeURIComponent(l['.id']),token,'PATCH',{name:name.trim()});setLimitations(await api<Limitation[]>(base+'/'+selectedRouterId+'/limitations',token));setNotice('محدودیت ویرایش شد.')})}}>ویرایش نام</button><button disabled={busy} onClick={()=>{if(window.confirm('محدودیت حذف شود؟'))run(async()=>{await api(base+'/'+selectedRouterId+'/limitations/'+encodeURIComponent(l['.id']),token,'DELETE');setLimitations(await api<Limitation[]>(base+'/'+selectedRouterId+'/limitations',token));setNotice('محدودیت حذف شد.')})}}>حذف محدودیت</button></div>)}
 </article>
 <article><h2>اتصال محدودیت به پروفایل</h2><form onSubmit={linkLimitation}>
 <label>پروفایل<select required value={linkDraft.profile} onChange={e=>setLinkDraft(v=>({...v,profile:e.target.value}))}><option value="">انتخاب پروفایل</option>{profiles.map(p=><option key={p['.id']} value={p.name}>{p.name}</option>)}</select></label>
 <label>محدودیت<select required value={linkDraft.limitation} onChange={e=>setLinkDraft(v=>({...v,limitation:e.target.value}))}><option value="">انتخاب محدودیت</option>{limitations.map(l=><option key={l['.id']} value={l.name}>{l.name}</option>)}</select></label>
 <button disabled={busy}>اتصال محدودیت</button></form>
 <h3>محدودیت‌های متصل</h3>{profileLinks.map(l=><div key={l['.id']}><b>{l.profile}</b> ← {l.limitation}<button disabled={busy} onClick={()=>run(async()=>{await api(base+'/'+selectedRouterId+'/profile-limitations/'+encodeURIComponent(l['.id']),token,'DELETE');setProfileLinks(await api<ProfileLink[]>(base+'/'+selectedRouterId+'/profile-limitations',token));})}>حذف اتصال</button></div>)}
 </article>
 <article><h2>تخصیص پروفایل به مشترک</h2><form onSubmit={assignProfile}>
 <label>نام کاربری User Manager<input required value={assignmentDraft.username} onChange={e=>setAssignmentDraft(v=>({...v,username:e.target.value}))}/></label>
 <label>پروفایل<select required value={assignmentDraft.profile} onChange={e=>setAssignmentDraft(v=>({...v,profile:e.target.value}))}><option value="">انتخاب پروفایل</option>{profiles.map(p=><option key={p['.id']} value={p.name}>{p.name}</option>)}</select></label>
 <button disabled={busy}>تخصیص پروفایل</button><button type="button" disabled={busy||!assignmentDraft.username} onClick={()=>run(()=>loadAssignments())}>نمایش پروفایل‌های کاربر</button></form>
 {assignments.map(a=><div key={a['.id']}><b>{a.profile}</b> · {a.state||'وضعیت نامشخص'} · {a['end-time']||'بدون تاریخ پایان'} <button disabled={busy} onClick={()=>run(async()=>{await api(base+'/'+selectedRouterId+'/user-profiles/'+encodeURIComponent(a['.id'])+'/activate',token,'POST');await loadAssignments();setNotice('پروفایل فوراً فعال شد.')})}>فعال‌سازی فوری</button><button disabled={busy} onClick={()=>run(async()=>{await api(base+'/'+selectedRouterId+'/user-profiles/'+encodeURIComponent(a['.id']),token,'DELETE');await loadAssignments();setNotice('تخصیص پروفایل حذف شد.')})}>لغو تخصیص</button></div>)}
 </article>
 </>}
 </>:page==='dashboard'?<><div className="metric-grid"><article className="metric-card"><span>کل روترهای ثبت‌شده</span><strong>{rows.length}</strong><small>دستگاه در فضای کاری</small></article><article className="metric-card"><span>اتصال‌های تأییدشده</span><strong>{rows.filter(r=>checks[r.id]).length}</strong><small>در نشست فعلی</small></article><article className="metric-card"><span>مشترکین</span><strong>—</strong><small>پس از فعال‌سازی User Manager</small></article><article className="metric-card"><span>وضعیت سرویس</span><strong className="metric-live">●</strong><small>{status}</small></article></div><article className="panel-card"><div className="panel-heading"><div><span className="eyebrow">GETTING STARTED</span><h2>شروع مدیریت شبکه</h2></div><button onClick={()=>setPage('routers')}>افزودن یا مدیریت روتر <b>←</b></button></div><p>برای شروع، روتر MikroTik خود را ثبت کنید، اتصال امن را بررسی کنید و سپس سرویس User Manager را به فضای کاری متصل کنید.</p><div className="setup-steps"><div><b>01</b><span>ثبت روتر</span></div><div><b>02</b><span>بررسی اتصال امن</span></div><div><b>03</b><span>آماده‌سازی مشترکین</span></div></div></article><article className="panel-card"><div className="panel-heading"><div><span className="eyebrow">YOUR DEVICES</span><h2>روترهای شما</h2></div><button className="subtle-button" onClick={()=>setPage('routers')}>مشاهده همه</button></div>{rows.length===0?<p>هنوز روتری ثبت نشده است.</p>:rows.slice(0,4).map(r=><div className="device-row" key={r.id}><span className="device-icon">⌁</span><div><b>{r.label}</b><small dir="ltr">{r.host}:{r.port}</small></div><span className="status-pill"><i></i>{checks[r.id]?'متصل':'ثبت‌شده'}</span></div>)}</article></>:<>
 <article><h2>{edit?'ویرایش روتر':'افزودن روتر'}</h2><form onSubmit={save}>
 <label>نام روتر <input required maxLength={100} value={form.label} onChange={e=>field('label',e.target.value)}/></label>
 <label>آدرس IPv4 <input required dir="ltr" value={form.host} onChange={e=>field('host',e.target.value)} placeholder="192.168.1.1"/></label>
 <details open={advanced} onToggle={e=>setAdvanced(e.currentTarget.open)}><summary>تنظیمات پیشرفته اتصال (پورت و نقش)</summary><label>پورت HTTPS <input type="number" required min={1} max={65535} value={form.port} onChange={e=>field('port',Number(e.target.value))}/></label>
 <label>نقش <select value={form.service_role} onChange={e=>field('service_role',e.target.value)}><option value="both">میکروتیک و User Manager</option><option value="nas">میکروتیک / NAS</option><option value="user-manager">User Manager</option></select></label></details>
 <label>نام کاربری API <input required autoComplete="off" value={form.username} onChange={e=>field('username',e.target.value)}/></label>
 <label>رمز عبور API <input type="password" minLength={8} required={!edit} autoComplete="new-password" value={form.password} onChange={e=>field('password',e.target.value)}/></label>
 <details><summary>گواهی خصوصی یا خودامضا (در صورت نیاز)</summary><label>گواهی CA معتبر (PEM، اختیاری) <textarea dir="ltr" rows={5} maxLength={32768} value={form.ca_pem} onChange={e=>field('ca_pem',e.target.value)}/></label>
 <label>بارگذاری گواهی CA <input type="file" accept=".crt,.pem,.cer" onChange={async e=>{const f=e.target.files?.[0];if(f){if(f.size>32768){setError('حجم گواهی بیش از حد مجاز است');return}try{field('ca_pem',await f.text())}catch{setError('خواندن گواهی ممکن نیست')}}}}/></label>
 </details><p>اتصال جدید پیش از ذخیره با HTTPS معتبر بررسی می‌شود. برای گواهی خصوصی، تنظیمات گواهی را باز کنید. راه‌اندازی خودکار API هنوز فعال نیست.</p>
 <button type="button" disabled={busy||!form.host} onClick={preflight}>بررسی امنیت اتصال (بدون رمز عبور)</button>
 <button disabled={busy}>{edit?'ذخیره تغییرات':'بررسی اتصال و ثبت روتر'}</button> <button type="button" disabled={busy} onClick={clear}>پاک کردن فرم</button></form></article>
 <article><h2>روترهای ثبت‌شده در وب</h2><button disabled={busy} onClick={()=>run(()=>refresh())}>به‌روزرسانی</button>
 {rows.length===0&&<p>هنوز روتری از وب اضافه نشده است.</p>}
 {rows.map(r=><div key={r.id}><h3>{r.label}</h3><span>{checks[r.id]?'آخرین تست این نشست: موفق':'وضعیت اتصال: تأیید نشده در این نشست'}</span><p dir="ltr">{r.host}:{r.port} · {r.service_role}</p><button disabled={busy} onClick={()=>test(r)}>تست اتصال</button> <button disabled={busy} onClick={()=>begin(r)}>ویرایش</button> <button disabled={busy} onClick={()=>remove(r)}>حذف</button></div>)}</article>
 {snapshot&&<article><h2>نتیجه تست: {tested}</h2><p>نام روتر: {snapshot.identity.name} · نسخه: {snapshot.resource.version}</p><p>User Manager: {snapshot.user_manager?.enabled||'نامشخص'} · استفاده از پروفایل‌ها: {snapshot.user_manager?.['use-profiles']||'نامشخص'}</p>
 {snapshot.users&&<><h3>کاربران User Manager ({snapshot.users.length})</h3><ul>{snapshot.users.map((u,i)=><li key={String(u['.id']??i)}>{u.name} — {['yes','true','1'].includes(String(u.disabled).toLowerCase())?'غیرفعال':'فعال'} <button type="button" disabled={busy} onClick={()=>run(async()=>{const result=await api<Record<string,string>[]>(base+'/'+testedId+'/users/'+encodeURIComponent(String(u.name))+'/monitor',token);setUserStats(result[0]||null);setNotice('آمار مصرف کاربر دریافت شد.')})}>آمار مصرف</button> <button type="button" disabled={busy} onClick={()=>run(async()=>{await api(base+'/'+testedId+'/users/'+encodeURIComponent(String(u['.id'])),token,'PATCH',{disabled:!['yes','true','1'].includes(String(u.disabled).toLowerCase())});const r=rows.find(x=>x.id===testedId);if(r)await test(r);setNotice('وضعیت کاربر تغییر کرد.')})}>{['yes','true','1'].includes(String(u.disabled).toLowerCase())?'فعال‌سازی':'غیرفعال‌سازی'}</button> <button type="button" disabled={busy} onClick={()=>{if(window.confirm('این کاربر از User Manager حذف شود؟'))run(async()=>{await api(base+'/'+testedId+'/users/'+encodeURIComponent(String(u['.id'])),token,'DELETE');const r=rows.find(x=>x.id===testedId);if(r)await test(r);setNotice('کاربر حذف شد.')})}}>حذف</button></li>)}</ul>{userStats&&<p>کاربر: {userStats.name} · پروفایل فعلی: {userStats['actual-profile']||'—'} · آپلود کل: {userStats['total-upload']||'0'} · دانلود کل: {userStats['total-download']||'0'} · زمان کل: {userStats['total-uptime']||'0'} · نشست‌های فعال: {userStats['active-sessions']||'0'}</p>}<form onSubmit={createUser}><label>نام کاربری جدید<input required maxLength={128} value={newUserName} onChange={e=>setNewUserName(e.target.value)}/></label><label>رمز عبور<input required type="password" autoComplete="new-password" value={newUserPassword} onChange={e=>setNewUserPassword(e.target.value)}/></label><label>گروه کاربر<input required value={newUserGroup} onChange={e=>setNewUserGroup(e.target.value)}/></label><label>تعداد نشست همزمان<input type="number" min="1" max="1000" value={newUserSharedUsers} onChange={e=>setNewUserSharedUsers(Number(e.target.value))}/></label><button disabled={busy}>ایجاد کاربر در User Manager</button></form></>}
 {snapshot.profiles&&<><h3>پروفایل‌ها ({snapshot.profiles.length})</h3><ul>{snapshot.profiles.map((p,i)=><li key={i}>{p.name} — {p.validity}</li>)}</ul></>}
 {snapshot.sessions&&<><h3>نشست‌های ثبت‌شده ({snapshot.sessions.length})</h3><ul>{snapshot.sessions.map((session,i)=><li key={String(session['.id']??i)}>{session.user} · {session.active==='yes'?'فعال':'پایان‌یافته'} · دانلود {Number(session.download||0).toLocaleString()} بایت · آپلود {Number(session.upload||0).toLocaleString()} بایت · {session.uptime||'—'}</li>)}</ul></>}
 </article>}
 </>}
 </section></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
