// Covey Tasks task detail on desktop — BR-20261122-201809-b678.
// The task detail opened on a desktop window must be wide enough to read subtasks comfortably (it was a 360 px phone-size card);
// phones keep the full-width bottom sheet, and narrow windows never overflow.
// Run: node tools/tests/task-detail-width.test.js   (needs Playwright + Chromium; serves the repo locally, Supabase mocked)
const { chromium, devices } = require('playwright');
const http = require('http'), fs = require('fs'), path = require('path');
const ROOT = path.resolve(__dirname, '../..');
const types = { '.html': 'text/html', '.js': 'text/javascript', '.png': 'image/png', '.webmanifest': 'application/manifest+json' };
const srv = http.createServer((q, r) => {
  const p = path.join(ROOT, decodeURIComponent(q.url.split('?')[0]));
  if (!p.startsWith(ROOT) || !fs.existsSync(p) || fs.statSync(p).isDirectory()) { r.writeHead(404); return r.end(); }
  r.writeHead(200, { 'content-type': types[path.extname(p)] || 'application/octet-stream' }); fs.createReadStream(p).pipe(r);
});
let fails = 0; const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) fails++; };
const UID = '00000000-0000-0000-0000-000000000001';
// synthetic subtasks of typical length (40-60 characters)
const SUBS = ['Write a first draft of the study plan for next week', 'Compare three options and pick the cheapest one', 'Call the supplier about the delivery date', 'Review the shared document and leave comments', 'Book the room for the Thursday workshop session', 'Prepare the slides for the quarterly review'];
function state() {
  const subs = SUBS.map((t, i) => ({ id: i + 1, text: t, done: i > 3 }));
  return { al: 0, filter: 'all', showDone: false, view: 'matrix', nid: 3,
    lists: [{ id: 1, name: 'Mis Tareas', icon: '✦', tasks: [{ id: 1, text: 'Task with subtasks for the width test', done: false, star: false, q: 'q1', subs, notes: '' }, { id: 2, text: 'Other', done: false, star: false, q: 'q2', subs: [], notes: '' }] }] };
}
async function open(b, base, ctxOpts) {
  const ctx = await b.newContext(ctxOpts), p = await ctx.newPage(), S = state();
  await p.addInitScript(() => localStorage.setItem('covey-session', JSON.stringify({ access_token: 'test', refresh_token: 'test', expires_at: Date.now() + 864e5, user: { id: '00000000-0000-0000-0000-000000000001', email: 'test@example.com' } })));
  await p.route(/supabase\.co|script\.google\.com/, r => { const u = r.request().url();
    if (/covey_state/.test(u) && r.request().method() === 'GET') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([{ data: S, updated_at: '2026-11-22T10:00:00Z' }]) });
    return r.fulfill({ status: 200, contentType: 'application/json', body: /auth\/v1\/user/.test(u) ? JSON.stringify({ id: UID, email: 'test@example.com' }) : '[]' }); });
  await p.route(/fonts\.(googleapis|gstatic)\.com|cdn/, r => r.abort());
  await p.goto(`${base}/index.html`); await p.waitForSelector('#fbFab', { state: 'attached', timeout: 8000 }); await p.waitForTimeout(800);
  await p.evaluate(() => document.getElementById('tab-matrix').click()); await p.waitForTimeout(300);
  await p.evaluate(() => document.querySelector('.mx-task-item[data-task-id="1"] .mx-task-label').click()); await p.waitForTimeout(400);
  const m = await p.evaluate(() => { const box = document.getElementById('task-detail-box').getBoundingClientRect();
    const subs = [...document.querySelectorAll('.td-sub-display')]; return { w: box.width, left: box.left, right: box.right, h: box.height, vw: innerWidth, vh: innerHeight,
      truncated: subs.filter(e => e.scrollWidth > e.clientWidth + 1).length, n: subs.length }; });
  return { ctx, p, m };
}
(async () => {
  await new Promise(r => srv.listen(0, r)); const base = 'http://127.0.0.1:' + srv.address().port;
  const b = await chromium.launch();
  for (const vp of [{ width: 1278, height: 1270 }, { width: 1440, height: 900 }, { width: 1024, height: 768 }]) {
    const { ctx, m } = await open(b, base, { viewport: vp });
    ok(m.n === SUBS.length, `${vp.width}x${vp.height}: task detail shows the ${SUBS.length} subtasks`);
    ok(m.w >= 560, `${vp.width}x${vp.height}: task detail is desktop width (${Math.round(m.w)} px, needs >= 560)`);
    ok(m.truncated === 0, `${vp.width}x${vp.height}: typical subtasks read in full, none cut with "..." (${m.truncated} cut)`);
    ok(m.left >= 0 && m.right <= m.vw && m.h <= m.vh, `${vp.width}x${vp.height}: task detail fits inside the window`);
    await ctx.close();
  }
  { const { ctx, m } = await open(b, base, { viewport: { width: 700, height: 800 } });
    ok(m.left >= 0 && m.right <= m.vw, `700x800: task detail stays inside a narrow window (${Math.round(m.left)}..${Math.round(m.right)})`); await ctx.close(); }
  { const { ctx, m } = await open(b, base, { ...devices['Pixel 5'], viewport: { width: 360, height: 730 } });
    ok(Math.abs(m.w - 360) < 1, `phone 360x730: task detail stays a full-width bottom sheet (${Math.round(m.w)} px)`); await ctx.close(); }
  await b.close(); srv.close();
  console.log(fails ? `\n${fails} check(s) failed` : '\nAll checks passed'); process.exit(fails ? 1 : 0);
})();
