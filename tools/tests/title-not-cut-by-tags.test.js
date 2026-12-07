// Notas: the folder chip and tags never cut the note title — BR-20261207-121733-a895.
// With the window at half a 2560 px screen (1278 px), the folder chip + tags sat on the title line and squeezed the
// title input to ~210 px, so the title was cut mid-word. They now sit on the "Editada…" line; the title has the full width.
// Run: node tools/tests/title-not-cut-by-tags.test.js   (needs Playwright + Chromium; serves the repo locally, Supabase mocked)
const { chromium } = require('playwright');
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
const FP = '00000000-0000-0000-0000-0000000000f1', FC = '00000000-0000-0000-0000-0000000000f2', N = '00000000-0000-0000-0000-0000000000a1';
// synthetic data (generic names, not user content): a long two-level folder path and a tag, like the report
const FOLDERS = [{ id: FP, parent_id: null, name: 'Long parent folder name', sort_order: 0, icon: null, color: null },
                 { id: FC, parent_id: FP, name: 'Long child folder name', sort_order: 0, icon: null, color: null }];
const LONGBODY = '<p>text</p>' + Array.from({ length: 80 }, (_, i) => `<p>line ${i}</p>`).join('');
const NOTES = [{ id: N, folder_id: FC, title: 'A fairly long note title for testing', body: LONGBODY, tags: ['tagone'], version: 1, updated_at: '2026-12-07T09:00:00Z', title_sep: true, pinned: false }];

async function open(b, base, vp) {
  const ctx = await b.newContext(vp);
  const p = await ctx.newPage();
  await p.addInitScript(() => localStorage.setItem('covey-session', JSON.stringify({ access_token: 'test', refresh_token: 'test', expires_at: Date.now() + 864e5, user: { id: '00000000-0000-0000-0000-000000000001', email: 'test@example.com' } })));
  await p.route(/supabase\.co|script\.google\.com/, r => {
    const u = r.request().url(), m = r.request().method();
    if (/\/auth\/v1\/user/.test(u)) return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ id: UID, email: 'test@example.com' }) });
    if (/\/rest\/v1\/folders/.test(u) && m === 'GET') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(FOLDERS) });
    if (/\/rest\/v1\/notes/.test(u) && m === 'GET') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(NOTES) });
    if (/\/rest\/v1\/notes/.test(u) && m === 'PATCH') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([{ ...NOTES[0], ...JSON.parse(r.request().postData() || '{}'), version: 2 }]) });
    return r.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });
  await p.route(/fonts\.(googleapis|gstatic)\.com|cdn/, r => r.abort());
  await p.goto(`${base}/notebook.html`);
  await p.waitForSelector('#tree .frow, .fcard', { state: 'attached', timeout: 8000 });
  await p.waitForTimeout(300);
  return { ctx, p };
}
const openNote = async (p, phone) => {
  if (phone) { // folders screen: tap the parent card, then the child folder inside it
    await p.evaluate(() => [...document.querySelectorAll('.fcard')].find(x => /parent/.test(x.textContent)).click()); await p.waitForTimeout(400);
    await p.evaluate(() => [...document.querySelectorAll('#listp li, #listp button')].find(x => /child folder/.test(x.textContent) && !x.classList.contains('nc')).click()); await p.waitForTimeout(400);
  }
  else await p.evaluate(() => [...document.querySelectorAll('#tree .frow')].find(x => /child/.test(x.textContent)).click());
  await p.waitForTimeout(300);
  await p.evaluate(() => document.querySelector('#notes li.nc').click());
  await p.waitForTimeout(500);
};
const box = (p, sel) => p.evaluate(s => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, vis: r.width > 0 && r.height > 0 }; }, sel);
const vOverlap = (a, b) => Math.min(a.b, b.b) - Math.max(a.t, b.t) > 2;
const hOverlap = (a, b) => Math.min(a.r, b.r) - Math.max(a.l, b.l) > 2;

(async () => {
  await new Promise(r => srv.listen(0, r)); const base = 'http://127.0.0.1:' + srv.address().port;
  const b = await chromium.launch();
  // desktop: the report's 1278 px window, plus a narrower and two wider ones
  for (const [w, h] of [[1278, 1270], [1100, 900], [1440, 900], [1920, 1000]]) {
    const { ctx, p } = await open(b, base, { viewport: { width: w, height: h } });
    const tagsBefore = await box(p, '#tagbox');
    ok(!tagsBefore || !tagsBefore.vis, `${w}px: no folder chip or tags shown before a note is open`);
    await openNote(p, false);
    const ttl = await box(p, '#ttl'), tags = await box(p, '#tagbox'), head = await box(p, '#ehead'), fbar = await box(p, '#fbar'), edited = await box(p, '#edited');
    const fit = await p.evaluate(() => { const t = document.getElementById('ttl'); return { sw: t.scrollWidth, cw: t.clientWidth }; });
    ok(!(vOverlap(ttl, tags) && hOverlap(ttl, tags)) && tags.t >= ttl.b - 1, `${w}px: tags sit below the title, never on its line (title ${Math.round(ttl.t)}-${Math.round(ttl.b)}, tags ${Math.round(tags.t)}-${Math.round(tags.b)})`);
    ok(ttl.w >= fbar.w - 2, `${w}px: the title input uses the full header width (${Math.round(ttl.w)} of ${Math.round(fbar.w)} px)`);
    if (w >= 1278) ok(fit.sw <= fit.cw + 1, `${w}px: the whole title is visible, not cut (${fit.sw} px text in ${fit.cw} px)`);
    ok(vOverlap(edited, tags), `${w}px: folder chip + tags are on the "Editada…" line`);
    ok(tags.r <= fbar.r + 1 && tags.t < fbar.t, `${w}px: tags stay inside the header, above the toolbar`);
    // condensed header on a long note: only the toolbar, tags hidden with the title
    await p.evaluate(() => { const e = document.getElementById('ebody'); e.scrollTop = 1500; e.dispatchEvent(new Event('scroll')); });
    await p.waitForTimeout(300);
    const st = await p.evaluate(() => ({ stuck: document.getElementById('ehead').classList.contains('stuck'), meta: getComputedStyle(document.getElementById('emeta')).display }));
    ok(!st.stuck || st.meta === 'none', `${w}px: condensed header still shows only the toolbar (stuck ${st.stuck}, meta ${st.meta})`);
    await ctx.close();
  }
  // desktop: adding a tag still works from its new place
  {
    const { ctx, p } = await open(b, base, { viewport: { width: 1278, height: 1270 } });
    await openNote(p, false);
    await p.click('#addtag');
    const vis = await p.evaluate(() => getComputedStyle(document.getElementById('tagin')).display !== 'none' && document.activeElement.id === 'tagin');
    ok(vis, `1278px: "Etiqueta" opens the tag input with focus`);
    await p.keyboard.type('nueva'); await p.keyboard.press('Enter'); await p.waitForTimeout(300);
    const chips = await p.evaluate(() => [...document.querySelectorAll('#chips .chip')].map(c => c.textContent));
    ok(chips.some(c => /#nueva/.test(c)), `1278px: the new tag appears as a chip (${chips.join(' ')})`);
    const ttl = await box(p, '#ttl'), tags = await box(p, '#tagbox');
    ok(tags.t >= ttl.b - 1, `1278px: with two tags they still stay off the title line`);
    await ctx.close();
  }
  // phone: title, then its own tags row, then "Editada…" — same order as before
  {
    const { ctx, p } = await open(b, base, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    await openNote(p, true);
    const ttl = await box(p, '#ttl'), tags = await box(p, '#tagbox'), edited = await box(p, '#edited');
    ok(ttl && tags && tags.vis && tags.t >= ttl.b - 1, `phone: tags row below the title`);
    ok(edited && edited.vis && edited.t >= tags.b - 1, `phone: "Editada…" below the tags row`);
    ok(tags.w >= ttl.w - 2, `phone: tags row is full width (${Math.round(tags.w)} px)`);
    await ctx.close();
  }
  await b.close(); srv.close();
  console.log(fails ? `\n${fails} check(s) failed` : '\nAll checks passed'); process.exit(fails ? 1 : 0);
})();
