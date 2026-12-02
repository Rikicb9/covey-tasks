// Notas: the middle note list follows the note you open — BR-20261201-102004-fb2e.
// Opening a note from the Inbox block in the sidebar while another folder was selected left the middle list (and the
// sidebar highlight) on the old folder, so the user couldn't tell where the open note lives.
// Run: node tools/tests/note-list-follows-open-note.test.js   (needs Playwright + Chromium; serves the repo locally, Supabase mocked)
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
const FP = '00000000-0000-0000-0000-0000000000f1', FC = '00000000-0000-0000-0000-0000000000f2';
// synthetic folders and notes (generic names, not user content)
const FOLDERS = [{ id: FP, parent_id: null, name: 'Parent', sort_order: 0, icon: null, color: null },
                 { id: FC, parent_id: FP, name: 'Child', sort_order: 0, icon: null, color: null }];
const note = (id, folder_id, title) => ({ id, folder_id, title, body: '<p>text</p>', tags: [], version: 1, updated_at: '2026-11-30T09:00:00Z', title_sep: true, pinned: false });
const INB = '00000000-0000-0000-0000-0000000000a1', CH = '00000000-0000-0000-0000-0000000000a2';
const NOTES = [note(INB, null, 'Inbox note'), note('00000000-0000-0000-0000-0000000000a3', null, 'Inbox other'),
               note(CH, FC, 'Child note'), note('00000000-0000-0000-0000-0000000000a4', FC, 'Child other')];

async function page(b, base) {
  const ctx = await b.newContext({ viewport: { width: 1872, height: 914 } });
  const p = await ctx.newPage();
  await p.addInitScript(() => localStorage.setItem('covey-session', JSON.stringify({ access_token: 'test', refresh_token: 'test', expires_at: Date.now() + 864e5, user: { id: '00000000-0000-0000-0000-000000000001', email: 'test@example.com' } })));
  await p.route(/supabase\.co|script\.google\.com/, r => {
    const u = r.request().url(), m = r.request().method();
    if (/\/auth\/v1\/user/.test(u)) return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ id: UID, email: 'test@example.com' }) });
    if (/\/rest\/v1\/folders/.test(u) && m === 'GET') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(FOLDERS) });
    if (/\/rest\/v1\/notes/.test(u) && m === 'GET') return r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(NOTES) });
    return r.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });
  await p.route(/fonts\.(googleapis|gstatic)\.com|cdn/, r => r.abort());
  await p.goto(`${base}/notebook.html`);
  await p.waitForSelector('#inl li', { state: 'attached', timeout: 8000 });
  await p.waitForTimeout(300);
  return { ctx, p };
}
const state = p => p.evaluate(() => ({
  title: document.getElementById('ltitle').textContent,
  list: [...document.querySelectorAll('#notes li.nc .t')].map(e => e.textContent),
  on: [...document.querySelectorAll('#notes li.nc.on .t')].map(e => e.textContent),
  inboxOn: !!document.querySelector('#inboxbox .frow.on'),
  treeOn: [...document.querySelectorAll('#tree .frow.on .nm')].map(e => e.textContent),
  editor: document.getElementById('ttl') && (document.getElementById('ttl').value ?? document.getElementById('ttl').textContent),
}));
const clickFolder = (p, name) => p.evaluate(n => [...document.querySelectorAll('#tree .frow')].find(r => r.querySelector('.nm').textContent === n).click(), name).then(() => p.waitForTimeout(300));
const clickInboxNote = (p, t) => p.evaluate(t => [...document.querySelectorAll('#inl li')].find(li => li.textContent.includes(t)).click(), t).then(() => p.waitForTimeout(400));
const clickListNote = (p, t) => p.evaluate(t => [...document.querySelectorAll('#notes li.nc')].find(li => li.textContent.includes(t)).click(), t).then(() => p.waitForTimeout(400));

(async () => {
  await new Promise(r => srv.listen(0, r)); const base = 'http://127.0.0.1:' + srv.address().port;
  const b = await chromium.launch();
  const { ctx, p } = await page(b, base);
  // 1. the report's path: a subfolder is selected, then a note is opened from the Inbox block in the sidebar
  await clickFolder(p, 'Child');
  await clickListNote(p, 'Child note');
  let s = await state(p);
  ok(s.title === 'Child' && s.on.includes('Child note'), `setup: Child folder shown with its note open (list "${s.title}")`);
  await clickInboxNote(p, 'Inbox note');
  s = await state(p);
  ok(/Inbox note/.test(s.editor || ''), `Inbox note opens in the editor`);
  ok(s.title !== 'Child' && s.list.includes('Inbox note'), `middle list switches to the Inbox (shows "${s.title}": ${s.list.join(', ')})`);
  ok(s.on.includes('Inbox note'), `the open note is highlighted in the middle list`);
  ok(s.inboxOn && !s.treeOn.includes('Child'), `sidebar highlights the Inbox, not the old folder (tree on: ${s.treeOn.join(',') || 'none'})`);
  // 2. opening a note from the current list keeps the folder (no change in normal use)
  await clickFolder(p, 'Child');
  await clickListNote(p, 'Child other');
  s = await state(p);
  ok(s.title === 'Child' && s.on.includes('Child other'), `opening a note from the current folder keeps that folder ("${s.title}")`);
  // 3. a search across all notes keeps its results while a result is opened
  await p.evaluate(() => { const q = document.getElementById('q'); q.value = 'Inbox'; q.dispatchEvent(new Event('input', { bubbles: true })); });
  await p.waitForTimeout(300);
  const before = await state(p);
  if (before.list.includes('Inbox note')) {
    await clickListNote(p, 'Inbox note');
    s = await state(p);
    ok(s.title === before.title && s.list.length === before.list.length, `search results stay in place when a result is opened ("${s.title}")`);
  } else ok(true, `search scope is this folder only; result check skipped`);
  await ctx.close(); await b.close(); srv.close();
  console.log(fails ? `\n${fails} check(s) failed` : '\nAll checks passed'); process.exit(fails ? 1 : 0);
})();
