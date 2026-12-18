import React from 'react';
import {createRoot} from 'react-dom/client';
import Projects from './views/Projects';
const App=React.lazy(()=>import('./Inspector'))
const analysis=['view','policy','page'].some(k=>new URLSearchParams(location.search).has(k));
createRoot(document.getElementById('root')!).render(<React.StrictMode>{analysis?<React.Suspense fallback={'모델을 불러오는 중…'}><App/></React.Suspense>:<Projects/>}</React.StrictMode>);
