const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const handlers = {}, steps = [], origin = "https://test.invalid";
const self = {
  addEventListener: (name, cb) => handlers[name] = cb,
  skipWaiting: async () => steps.push("skipWaiting"),
  clients: {claim: async () => steps.push("claim")}
};
const caches = {
  open: async name => ({addAll: async assets => {
    assert.equal(name, "wt-shell-5");
    assert.equal(assets.length, 10);
    assert(assets.every(url => !url.startsWith("/api/")));
    steps.push("static cached");
  }}),
  keys: async () => ["unrelated-cache", "wt-shell-2", "wt-shell-5"],
  delete: async name => { assert.equal(name, "wt-shell-2"); steps.push("stale deleted"); },
  match: async request => ({cached: request.url})
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,"sw.js"),"utf8"),{self,caches,location:{origin},URL, fetch: async () => {throw Error("offline")}});
(async () => {
  let wait; const event = {waitUntil(p){wait=p}};
  handlers.install(event); await wait;
  handlers.activate(event); await wait;
  assert.deepEqual(steps,["static cached","skipWaiting","stale deleted","claim"]);
  let response; const dispatch=(url,method="GET")=>{
    response=undefined; handlers.fetch({request:{url:origin+url,method},respondWith(p){response=p}});
    return response;
  };
  assert.equal((await dispatch("/m")).cached,origin+"/m");
  for(const [url,method] of [["/api/translate","POST"],["/api/languages","GET"],["/m?text=private","GET"],["/m","POST"]])assert.equal(dispatch(url,method),undefined);
  console.log("PASS: static install precedes activation/claim; static offline shell only");
})().catch(error=>{console.error(error);process.exitCode=1});
