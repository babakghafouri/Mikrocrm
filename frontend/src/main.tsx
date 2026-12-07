import React, {useEffect,useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
function App(){
 const [status,setStatus]=useState('در حال بررسی');
 useEffect(()=>{fetch('/api/ready').then(r=>setStatus(r.ok?'آماده':'دیتابیس در دسترس نیست')).catch(()=>setStatus('ارتباط برقرار نیست'));},[]);
 return <main><aside><h2>MikroCRM</h2><p>داشبورد</p><p>مشتریان · در دست توسعه</p><p>فروش · در دست توسعه</p><p>میکروتیک · در دست توسعه</p></aside><section><h1>داشبورد مدیریت فروش</h1><article>وضعیت زیرساخت: {status}</article><article>نسخه اولیه — هنوز فروش فعال نیست</article></section></main>;
}
createRoot(document.getElementById('root')!).render(<App/>);
