const VERSION="wt-shell-5";
const ASSETS=["/m","/manifest.webmanifest","/mobile-assets/app.css","/mobile-assets/app.js","/mobile-assets/onboarding.js","/mobile-assets/calling-codes.generated.js","/mobile-assets/language-region.js","/mobile-assets/language-region.css","/mobile-assets/icon-192.png","/mobile-assets/icon-512.png"];
// Claim only after every static shell asset has been cached; never cache API calls.
self.addEventListener("install",e=>e.waitUntil(caches.open(VERSION).then(c=>c.addAll(ASSETS)).then(()=>self.skipWaiting())));
self.addEventListener("activate",e=>e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith("wt-shell-")&&k!==VERSION).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));
self.addEventListener("fetch",e=>{const url=new URL(e.request.url);if(e.request.method!=="GET"||url.origin!==location.origin||url.search||!ASSETS.includes(url.pathname))return;e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)))});
