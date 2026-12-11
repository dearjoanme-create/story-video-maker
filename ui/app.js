/* Story Video Maker 介面
 * 首頁（拖入旁白，或貼上稿件 AI 配音 → 新影片設定）→ 影片頁：上方步驟列 ① 旁白 ② 字幕 ③ 場景 ④ 圖片 ⑤ 影片 ⑥ 上架，
 * 每一步的工具都直接放在該頁上。後端方法都在 engine/gui_api.py 的 Api 類別。所有上傳檔案的地方都可以直接拖曳。 */
'use strict';

const S = { st: null, projects: [], proj: null, cues: [], cuesEdit: null, cuesDirty: false, est: null, fonts: null,
            view: 'home', step: 'voice', imgMode: null, vidTab: 'fx', boardTodo: false, pv: { t: 0, playing: false }, sel: 0, picked: new Set(),
            job: null, jobSince: 0, jobRev: -1, lastPrompt: 0, poll: null, menu: false, logLines: [], logFrom: 0,
            dropZone: null, wave: null, story: null, cueFind: '', glossary: null };

const $ = (q, el = document) => el.querySelector(q);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = t => { if (t == null || t === '') return ''; t = Number(t); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = Math.floor(t % 60);
  return (h ? h + ':' + String(m).padStart(2, '0') : String(m).padStart(2, '0')) + ':' + String(s).padStart(2, '0'); };
const hex = c => '#' + (c || [255, 255, 255]).map(v => Number(v).toString(16).padStart(2, '0')).join('');
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const ext = p => (p.match(/\.[^.\\/]+$/) || [''])[0].toLowerCase();
const AUDIO = ['.wav', '.mp3', '.m4a', '.flac', '.aac', '.ogg'], IMAGES = ['.png', '.jpg', '.jpeg', '.webp'], FONTS = ['.ttf', '.otf', '.ttc'];
const ACT_COLORS = ['#F2B864', '#8FB8F2', '#8FE0C0', '#E7A1D0', '#C7A6F5', '#F2A0A0', '#B9D97A', '#7FD6E0'];
const actColor = n => n ? ACT_COLORS[(n - 1) % ACT_COLORS.length] : 'var(--line2)';

async function call(method, ...args) {
  const r = await window.pywebview.api[method](...args);
  if (r && r.ok === false) {
    if (r.license) licenseDialog(r.error); else toast(r.error, 'err');
    throw new Error(r.error);
  }
  return r;
}

function toast(msg, kind = '') {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast ' + kind;
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.add('hidden'), kind === 'err' ? 6000 : 3000);
}

const ICON = {
  plus: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
  back: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>',
  next: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>',
  play: '<svg class="icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M7 4l13 8-13 8z"/></svg>',
  gear: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/></svg>',
  sliders: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>',
  upload: '<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#F2B864" stroke-width="1.8" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M4 20h16"/></svg>',
  more: '<svg class="icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg>',
  wand: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M15 4V2M15 10V8M11 6h2M17 6h2M4 20l10-10"/></svg>',
  x: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  check: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>',
  folder: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>',
  copy: '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 012-2h10"/></svg>',
};
const logo = (h = 30) => `<img src="icon.png" alt="" width="${h}" height="${h}" style="display:block">`;

/* ---------- 步驟 ---------- */
const STEPS = [['voice', '旁白'], ['subs', '字幕'], ['scenes', '場景'], ['images', '圖片'], ['video', '影片'], ['publish', '上架']];
const STEP_OF_NEXT = { import_audio: 'voice', transcribe: 'subs', scenes: 'scenes', describe: 'scenes', samples: 'images',
  images: 'images', fetch: 'images', compose: 'video', youtube: 'publish', done: 'publish' };

function stepDone(k) {
  const s = S.proj.status;
  return { voice: !!s.audio, subs: s.srt, scenes: s.scenes > 0 && !s.prompts_missing,
    images: s.scenes > 0 && s.images_have >= s.scenes, video: s.video, publish: s.youtube || !!(S.proj.publish && S.proj.publish.final && S.proj.publish.final.edited) }[k];
}

/* ---------- 啟動 ---------- */
window.addEventListener('pywebviewready', async () => {
  await refreshState();
  if (S.st.busy) startPolling();
  await refreshProjects();
  render();
});

async function refreshState() { S.st = await call('state'); }
async function refreshProjects() { S.projects = (await call('projects')).projects; }
async function refreshEstimate() { try { S.est = await call('estimate', S.proj ? S.proj.name : null); } catch (e) { S.est = null; } }
async function refreshProject(full = false) {
  if (!S.proj) return;
  S.proj = await call('project', S.proj.name);
  if (full) {
    try { S.cues = (await call('cues', S.proj.name)).cues; } catch (e) { S.cues = []; }
    S.imgMode = null; S.boardTodo = false; S.cuesEdit = null; S.cuesDirty = false; S.story = null; S.wave = null; S.music = null; S.thumb = null; S.thumbLabel = null;
  }
  await refreshEstimate();
}

async function go(view, name, step) {
  S.menu = false;
  if (view === 'home') { S.proj = null; await call('close_project'); await refreshState(); await refreshProjects(); }
  if (view === 'project') {
    S.proj = { name }; await refreshProject(true); await refreshState();
    S.step = step || STEP_OF_NEXT[S.proj.next] || 'voice';
    S.sel = Math.min(S.sel, Math.max(0, S.proj.scenes.length - 1)); S.picked.clear();
  }
  S.view = view; render(); loadStepData();
}

async function setStep(k) {
  if (S.cuesDirty && S.step === 'subs' && k !== 'subs' && !(await confirmDialog('字幕有修改還沒儲存，要放棄這些修改嗎？'))) return;
  if (k !== 'subs') { S.cuesEdit = null; S.cuesDirty = false; }
  if (k === 'images' && S.step !== 'images') { S.imgMode = null; S.boardTodo = false; }
  S.step = k; S.menu = false; render(); loadStepData();
  const pg = $('.page'); if (pg) pg.scrollTop = 0;
}

async function loadStepData() {
  if (S.view !== 'project') return;
  try {
    if (S.step === 'voice' && S.proj.status.audio && !S.wave) { S.wave = await call('waveform', S.proj.name); render(); }
    if (S.step === 'subs' && S.glossary == null) { S.glossary = (await call('glossary')).text; render(); }
    if (S.step === 'scenes' && !S.story && S.proj.status.story) { S.story = (await call('story', S.proj.name)).story; render(); }
    if ((S.step === 'video' || S.step === 'publish') && !S.fonts) { S.fonts = (await call('fonts')).fonts; render(); }
    if (S.step === 'publish' && S.proj.youtube && !S.thumb) { S.thumbBase = (await call('thumb_settings')).thumb; S.thumb = styleFor(curThumbNo()); S.thumbDirty = false; render(); thumbPreview(); }
  } catch (e) { }
}

function render() {
  const app = $('#app');
  const keep = [...document.querySelectorAll('[data-keep-scroll]')].map(el => [el.dataset.keepScroll, el.scrollTop]);
  const focus = document.activeElement && document.activeElement.id;
  app.innerHTML = S.view === 'home' ? homeView() : projectView();
  bind();
  keep.forEach(([k, y]) => { const el = document.querySelector(`[data-keep-scroll="${k}"]`); if (el) el.scrollTop = y; });
  if (focus && document.getElementById(focus) && document.getElementById(focus).tagName === 'INPUT') document.getElementById(focus).focus();
  sizeOverlay(); drawWave(); pvSetup();
  if (S.view === 'project' && S.step === 'publish' && $('#tp-img')) thumbPreview(0);
}

/* ---------- 金額 ---------- */
function money() { return (S.proj && S.proj.money) || S.st.money; }
function fm(usd, m = money(), digits) {
  if (usd == null) return '未知';
  const v = usd * m.rate;
  if (digits == null) digits = v >= 100 || ['JPY', 'KRW'].includes(m.currency) ? 0 : v >= 10 ? 1 : 2;
  return m.symbol + v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
function plannedUsd() { const e = S.est; return e && e.each_usd != null && e.count != null ? e.each_usd * e.count : null; }

/* ---------- 共用元件 ---------- */
function keyPill() {
  const g = (S.st.providers || []).find(p => p.id === 'gemini');
  return g && g.key_set ? '' : `<button type="button" class="pill warn" data-act="settings" style="border:0;cursor:pointer"><span class="dot"></span>尚未設定 API 金鑰</button>`;
}

function styleCard(s, cur, small) {
  const del = !s.builtin ? `<span class="del" role="button" tabindex="0" data-del-style="${esc(s.id)}" aria-label="刪除 ${esc(s.name_zh)}" title="刪除這個風格">${ICON.x}</span>` : '';
  return `<button type="button" class="style-card ${cur === s.id ? 'on' : ''} ${small ? 'small' : ''}" data-style="${esc(s.id)}" title="${esc(s.desc)}">
    <span class="sthumb-img" style="${s.thumb ? `background-image:url('${s.thumb}')` : ''}">${s.thumb ? '' : '無縮圖'}</span>
    <span class="nm">${esc(s.name_zh)}${small ? '' : `<small>${esc(s.name_en)}</small>`}</span>${del}</button>`;
}

function fromImageCard(small) {
  return `<button type="button" class="style-card add ${small ? 'small' : ''}" data-act="style-from-image" data-drop="styleimg">
    <span class="sthumb-img add">${ICON.wand}<span>拖曳圖片或點這裡</span></span>
    <span class="nm">從圖片建立風格${small ? '' : '<small>AI 自動寫出風格描述</small>'}</span></button>`;
}

/* ---------- 首頁 ---------- */
function homeView() {
  const st = S.st, cur = st.style.name;
  const styles = st.styles.map(s => styleCard(s, cur, false)).join('') + fromImageCard(false);
  const projs = S.projects.length ? S.projects.map(p => {
    const s = p.status; const lab = s.video ? ['完成', 'var(--ok)'] : s.images_running ? ['批次生成中', 'var(--accent)'] :
      s.scenes ? [`圖片 ${s.images_done} / ${s.scenes}`, 'var(--accent)'] : s.srt ? ['已有字幕', 'var(--muted)'] : s.audio ? ['已匯入旁白', 'var(--muted)'] : ['新影片', 'var(--muted)'];
    return `<div class="pwrap"><button type="button" class="pcard" data-open="${esc(p.name)}">
      <span class="thumb" style="${p.thumb ? `background-image:url('${p.thumb}')` : ''}">${p.thumb ? '' : '還沒有圖片'}</span>
      <span class="meta"><strong>${esc(p.name)}</strong><span class="row sm"><span class="muted">${s.duration ? fmt(s.duration) : '—'}</span><span class="grow"></span><span style="color:${lab[1]}">${lab[0]}</span></span></span></button>
      <button type="button" class="pdel" data-del="${esc(p.name)}" aria-label="刪除 ${esc(p.name)}" title="刪除這支影片">刪除</button></div>`;
  }).join('') : `<p class="muted">還沒有影片。把旁白音檔拖到上面，建立第一支影片吧。</p>`;
  return `<header class="topbar"><div class="brand">${logo()}<span>Story Video Maker</span></div><span class="grow"></span>${keyPill()}
    <button type="button" class="btn ghost sm" data-act="settings">${ICON.gear}設定</button></header>
    <main class="home">
    ${licenseBar(st)}
    ${st.cjk_font === false ? `<div class="warnbar">這台電腦找不到可以顯示中文的字型，字幕和首圖的中文會顯示不出來。請到 Windows「設定 → 時間與語言 → 語言與地區」新增「中文（台灣）」，或把中文字型檔（.ttf／.otf）拖到「⑤ 影片」的字幕設定。</div>` : ''}
    <section class="hero" aria-label="建立新影片">
      <div class="drop" data-drop="new">
        ${ICON.upload}
        <h1>把旁白或 Podcast 音檔拖到這裡</h1>
        <p class="muted" style="margin:0">WAV、MP3、M4A。放進來後會先問你內容類型、插畫風格、圖片模型與預算，再開始製作。</p>
        <div class="row" style="justify-content:center"><button type="button" class="btn primary" data-act="new-project">選擇旁白音檔</button>
          <button type="button" class="btn" data-act="new-dub">${ICON.wand}貼上稿件 AI 配音</button></div>
      </div>
      <div class="side">
        <h3>六個步驟</h3>
        ${STEPS.map(([k, l], i) => `<div class="step-i"><b>${i + 1}</b><span>${l}${{ voice: '：匯入、整理錄音', subs: '：語音辨識或匯入 SRT', scenes: '：切分場景、寫畫面描述',
          images: '：樣張確認畫風 → 生成全部', video: '：字幕、配樂、合成', publish: '：標題、說明欄、首圖' }[k]}</span></div>`).join('')}
        ${(st.providers || []).some(p => p.id === 'gemini' && p.key_set) ? '' : `<button type="button" class="btn primary" data-act="settings">先設定 Gemini API 金鑰</button>`}
      </div>
    </section>
    <section class="col" aria-label="預設插畫風格">
      <div class="row"><h2>預設插畫風格</h2><span class="muted sm">新影片預設會用這個畫風（每支影片仍可在「④ 圖片」另外換）</span></div>
      <div class="grid styles">${styles}</div>
    </section>
    <section class="col" aria-label="最近的影片">
      <h2>最近的影片</h2><div class="grid projects">${projs}</div>
    </section></main>`;
}

/* ---------- 影片頁 ---------- */
function stepbar() {
  const now = STEP_OF_NEXT[S.proj.next];
  return `<nav class="stepbar" aria-label="步驟">${STEPS.map(([k, l], i) => {
    const ok = stepDone(k), cls = [S.step === k ? 'cur' : '', ok ? 'ok' : '', now === k && !ok ? 'now' : ''].join(' ');
    return `${i ? '<span class="sline" aria-hidden="true"></span>' : ''}<button type="button" class="sbtn ${cls}" data-step="${k}" ${S.step === k ? 'aria-current="step"' : ''}>
      <span class="num">${ok ? ICON.check : i + 1}</span>${l}</button>`;
  }).join('')}</nav>`;
}

function budgetPill() {
  const m = money(), over = m.spent_usd > m.budget_usd + 1e-9;
  return `<button type="button" class="pill money ${over ? 'warn' : ''}" data-act="video-settings" title="按這裡調整這支影片的預算">
    已花 ${fm(m.spent_usd || 0)} ／ 上限 ${fm(m.budget_usd)}</button>`;
}

function menuHtml() {
  if (!S.menu) return '';
  const items = [['folder', '打開影片資料夾'], ['open-images', '打開圖片資料夾'], ['edit-scenes', '用文字檔修改場景清單'], ['sync-txt', '讀取 scenes.txt 的修改'],
    ['open-story', '用文字檔修改內容設定'], ['restore', '還原到某個版本'], ['logs', '打開紀錄資料夾'], ['del-project', '刪除這支影片']];
  return `<div class="menu-pop" role="menu">${items.map(([k, l]) => `<button type="button" role="menuitem" data-act="${k}">${l}</button>`).join('')}</div>`;
}

function projectView() {
  const p = S.proj;
  const head = `<header class="topbar">
    <button type="button" class="btn ghost sm" data-act="home">${ICON.back}所有影片</button>
    <div class="col" style="gap:0;min-width:0"><strong class="pname">${esc(p.name)}</strong>
      <span class="muted sm">${p.status.duration ? fmt(p.status.duration) + ' 旁白 · ' : ''}${p.scenes.length} 個場景</span></div>
    ${stepbar()}<span class="grow"></span>${keyPill()}${budgetPill()}
    <button type="button" class="btn sm" data-act="video-settings">${ICON.sliders}影片設定</button>
    <div class="menu"><button type="button" class="btn sm icon-only" data-act="menu" aria-haspopup="menu" aria-label="更多">${ICON.more}</button>${menuHtml()}</div>
  </header>`;
  const page = { voice: pageVoice, subs: pageSubs, scenes: pageScenes, images: pageImages, video: pageVideo, publish: pagePublish }[S.step]();
  return `<div class="studio">${head}<div class="page" data-keep-scroll="page">${page}</div></div>`;
}

function pageHead(n, title, desc, actions = '') {
  return `<div class="phead"><div class="grow"><h1><span class="pn">${n}</span>${esc(title)}</h1><p class="muted">${desc}</p></div><div class="row">${actions}</div></div>`;
}

function nextFoot(k) {
  const i = STEPS.findIndex(s => s[0] === k);
  if (i < 0 || i === STEPS.length - 1 || !stepDone(k)) return '';
  const [nk, nl] = STEPS[i + 1];
  return `<div class="nextfoot"><span class="muted">這一步完成了。</span><button type="button" class="btn primary" data-step="${nk}">下一步：${i + 2} ${nl}${ICON.next}</button></div>`;
}

const busy = () => S.job && !S.job.done;
const running = step => busy() && S.job.step === step;

/* ① 旁白 */
function pageVoice() {
  const p = S.proj, s = p.status, a = S.st.audio_prep || {};
  const left = s.audio ? `<section class="panel" data-drop="audio">
      <div class="row"><h3>${esc(s.audio)}</h3>${s.audio_prepped ? '<span class="badge ok">已整理</span>' : ''}<span class="grow"></span>
        <span class="muted sm">${s.duration ? '長度 ' + fmt(s.duration) : ''}</span>
        <button type="button" class="btn sm" data-act="import-audio">更換音檔</button></div>
      <div class="wave" id="wave" aria-label="音檔波形，點一下跳到該位置">${S.wave ? '' : '<span class="muted sm">讀取波形中…</span>'}<span class="playhead" id="playhead"></span></div>
      <audio id="aud" src="${p.audio_url || ''}" controls preload="metadata" style="width:100%"></audio>
      <span class="help">也可以直接把新的音檔拖到這裡更換。更換後需要重新產生字幕與場景（舊檔會保存在 history）。</span></section>`
    : p.dub ? dubPanel(p.dub)
    : `<section class="drop big" data-drop="audio">${ICON.upload}<h2>把旁白音檔拖到這裡</h2><p class="muted" style="margin:0">WAV、MP3、M4A</p>
        <button type="button" class="btn primary" data-act="import-audio">選擇音檔</button></section>`;
  const right = `<section class="panel"><h3>整理音檔</h3><span class="help">自己錄的旁白可以先整理；AI 配音或已經後製好的音檔（例如 Podcast 成品）通常不需要。</span>
      <div class="field"><label for="ap-preset">音色處理</label><select id="ap-preset" data-prep="preset">${(a.presets || []).map(x =>
        `<option ${x === a.preset ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select></div>
      <div class="toggle"><span>去除換氣聲</span><input type="checkbox" data-prep="breath_remove" ${a.breath_remove ? 'checked' : ''} aria-label="去除換氣聲"></div>
      <div class="toggle"><span>縮短過長的停頓</span><input type="checkbox" data-prep="shorten_pauses" ${a.shorten_pauses ? 'checked' : ''} aria-label="縮短停頓"></div>
      ${a.shorten_pauses ? `<div class="field"><label for="ap-mp">超過 <span data-val-for="ap-mp">${a.max_pause_sec}</span> 秒的停頓縮短</label>
        <input type="range" id="ap-mp" min="1" max="5" step="0.5" value="${a.max_pause_sec}" data-prep="max_pause_sec" data-num="1"></div>` : ''}
      <div class="toggle"><span>剪掉唸錯的地方<br><span class="help">唸錯時說「${esc((a.retake_words || ['重來']).join('、'))}」再重唸一次</span></span>
        <input type="checkbox" data-prep="retake_cut" ${a.retake_cut ? 'checked' : ''} aria-label="剪掉唸錯處"></div>
      <div class="field"><label for="ap-l">音量標準化 <span data-val-for="ap-l">${a.target_lufs}</span> LUFS</label>
        <input type="range" id="ap-l" min="-24" max="-12" step="1" value="${a.target_lufs}" data-prep="target_lufs" data-num="1"><span class="help">YouTube 建議 -14 ～ -16。</span></div>
      <button type="button" class="btn primary" data-run="audioprep" ${!s.audio || busy() ? 'disabled' : ''}>整理音檔（可先試聽 30 秒）</button></section>`;
  return pageHead(1, '旁白', '匯入旁白錄音。想讓錄音更乾淨，可以先用右邊的「整理音檔」。') +
    `<div class="cols"><div class="lcol wide">${left}</div><div class="rcol">${right}</div></div>` + nextFoot('voice');
}

function drawWave() {
  const el = $('#wave');
  if (!el || !S.wave || el.querySelector('svg')) return;
  const pk = S.wave.peaks, w = pk.length;
  el.insertAdjacentHTML('afterbegin', `<svg viewBox="0 0 ${w} 100" preserveAspectRatio="none" aria-hidden="true">${pk.map((v, i) => {
    const h = Math.max(1, v * 96); return `<rect x="${i}" y="${50 - h / 2}" width="0.7" height="${h}"/>`; }).join('')}</svg>`);
  const aud = $('#aud');
  if (aud) aud.ontimeupdate = () => { const ph = $('#playhead'); if (ph && S.wave.duration) ph.style.left = (100 * aud.currentTime / S.wave.duration) + '%'; };
  el.onclick = ev => { const r = el.getBoundingClientRect(); if (aud && S.wave.duration) { aud.currentTime = (ev.clientX - r.left) / r.width * S.wave.duration; aud.play(); } };
}

/* ② 字幕 */
function pageSubs() {
  const p = S.proj, s = p.status, src = p.subtitle_source;
  const cards = `<div class="bigcards">
    <button type="button" class="bigcard ${s.srt && src !== 'imported_srt' ? 'on' : ''}" data-run="transcribe" ${!s.audio || busy() ? 'disabled' : ''}>
      <strong>語音辨識</strong><span class="muted">用旁白自動產生字幕，在你的電腦上執行（時間依電腦速度與音檔長度而定）。</span>
      ${s.srt && src !== 'imported_srt' ? '<span class="badge ok">目前使用</span>' : ''}</button>
    <button type="button" class="bigcard ${src === 'imported_srt' ? 'on' : ''}" data-act="import-srt" data-drop="srt">
      <strong>匯入 SRT 字幕檔</strong><span class="muted">已經有字幕檔（例如 AI 配音時一起產生的），拖到這裡或點一下選擇。</span>
      ${src === 'imported_srt' ? '<span class="badge ok">目前使用</span>' : ''}</button></div>`;
  let list = '';
  if (S.cues.length) {
    if (!S.cuesEdit) S.cuesEdit = S.cues.map(q => ({ ...q }));
    const f = S.cueFind.trim();
    const rows = S.cuesEdit.map((q, i) => (!f || q.text.includes(f)) ? `<div class="cue">
        <button type="button" class="btn ghost sm icon-only" data-cue-play="${i}" aria-label="播放第 ${i + 1} 句">${ICON.play}</button>
        <span class="t">${fmt(q.start)}</span><input type="text" value="${esc(q.text)}" data-cue="${i}" aria-label="第 ${i + 1} 句字幕"></div>` : '').join('');
    list = `<section class="panel"><div class="row"><h3>字幕內容</h3><span class="muted sm">${S.cuesEdit.length} 句 · 可以直接修改文字</span><span class="grow"></span>
        <input type="text" class="inp" id="cue-find" placeholder="搜尋" value="${esc(S.cueFind)}" style="width:150px">
        <input type="text" class="inp" id="cue-rep" placeholder="取代為" style="width:150px">
        <button type="button" class="btn sm" data-act="cue-replace">全部取代</button>
        <button type="button" class="btn primary sm" data-act="cue-save" id="cue-save" ${S.cuesDirty ? '' : 'disabled'}>儲存修改</button></div>
      <audio id="aud" src="${p.audio_url || ''}" preload="metadata" style="display:none"></audio>
      <div class="cues" data-keep-scroll="cues">${rows || '<p class="muted">找不到符合的字幕。</p>'}</div>
      ${s.scenes ? '<span class="help">只改文字不會影響已切好的場景；字幕燒進影片時會用修改後的文字。</span>' : ''}</section>`;
  }
  const right = `<section class="panel"><h3>常錯字對照表</h3>
      <span class="help">語音辨識常聽錯的字，每行一筆「錯字=正確」。下次語音辨識時自動修正。</span>
      <textarea id="gloss" class="inp" style="min-height:260px" placeholder="例如：小胡狸=小狐狸">${esc(S.glossary || '')}</textarea>
      <button type="button" class="btn sm" data-act="save-gloss">儲存對照表</button></section>`;
  return pageHead(2, '字幕', '選一種方式產生字幕，產生後可以直接在下面修改。') +
    `<div class="cols"><div class="lcol wide">${cards}${list}</div><div class="rcol">${right}</div></div>` + nextFoot('subs');
}

/* ③ 場景 */
function pageScenes() {
  const p = S.proj, s = p.status;
  const acts = {}; (p.acts || []).forEach(a => acts[a.no] = a.title);
  const acts_ = p.scenes.length ? `${running('describe') ? '<span class="pill now"><span class="spin"></span>撰寫中 · 3 批同時進行</span>' : ''}
      <button type="button" class="btn" data-run="describe" ${busy() ? 'disabled' : ''}>${s.prompts_missing ? `撰寫畫面描述（${s.prompts_missing} 個空白）` : '補寫空白的描述'}</button>
      <button type="button" class="btn ghost sm" data-act="describe-all" ${busy() ? 'disabled' : ''}>全部重寫</button>
      <button type="button" class="btn ghost sm" data-act="rescene" ${busy() ? 'disabled' : ''}>重新切分</button>` : '';
  if (!s.srt) return pageHead(3, '場景', '依字幕把影片切成場景，每個場景一張圖。') + `<div class="empty-card">請先完成「② 字幕」。<button type="button" class="btn" data-step="subs">到 ② 字幕</button></div>`;
  if (!p.scenes.length) return pageHead(3, '場景', '依字幕把影片切成場景，每個場景一張圖。') +
    `<div class="empty-card"><strong>還沒有場景</strong><span class="muted">會依句子與停頓切分，按下後可以選每張圖大約顯示幾秒。</span>
      <button type="button" class="btn primary" data-act="split" ${busy() ? 'disabled' : ''}>切分場景（每張約 ${(S.st.scenes_cfg || {}).target_sec || 15} 秒）</button></div>`;
  const st = S.story;
  const storyPanel = !s.story ? `<section class="panel"><h3>內容設定</h3><span class="help">AI 會讀完整段內容，整理出摘要、分段與角色外觀，讓每張圖的環境、配色、角色保持一致。按「撰寫畫面描述」時會自動產生，也可以先產生來修改。</span>
      <button type="button" class="btn" data-run="story" ${busy() ? 'disabled' : ''}>產生內容設定</button></section>`
    : !st ? '<section class="panel"><span class="muted">讀取內容設定中…</span></section>' : `<section class="panel story" id="story">
      <div class="row"><h3>內容設定</h3><span class="badge">${esc(S.st.content.label)}</span><span class="grow"></span><button type="button" class="btn ghost sm" data-act="regen-story" ${busy() ? 'disabled' : ''}>重新產生</button></div>
      <div class="field"><label for="st-sum">內容摘要</label><textarea id="st-sum" class="inp" style="min-height:70px">${esc(st.summary)}</textarea></div>
      <span class="lab">角色外觀</span>
      ${(st.characters || []).map((c, i) => `<div class="char"><input type="text" class="inp" data-ch-name="${i}" value="${esc(c.name)}" aria-label="角色名稱" style="width:90px">
        <textarea class="inp" data-ch-desc="${i}" aria-label="${esc(c.name)} 外觀">${esc(c.description)}</textarea></div>`).join('')}
      <button type="button" class="btn ghost sm" data-act="add-char">${ICON.plus}加角色</button>
      <span class="lab">分段</span>
      ${(st.acts || []).map((a, i) => `<div class="act" style="--ac:${actColor(a.no)}"><div class="row"><span class="adot"></span><input type="text" class="inp" data-act-title="${i}" value="${esc(a.title)}" aria-label="段落名稱" style="flex:1">
          <input type="text" class="inp" data-act-range="${i}" value="${esc(a.range)}" aria-label="範圍" style="width:120px"></div>
        <input type="text" class="inp" data-act-setting="${i}" value="${esc(a.setting)}" placeholder="地點" aria-label="地點">
        <input type="text" class="inp" data-act-palette="${i}" value="${esc(a.palette)}" placeholder="配色與光線" aria-label="配色與光線"></div>`).join('')}
      <button type="button" class="btn sm" data-act="save-story">儲存內容設定</button>
      <span class="help">改了分段或角色後，已生成的圖會標記為「用舊設定」，生成全部時可以選擇一起重生。</span></section>`;
  const rows = p.scenes.map((x, i) => `<div class="srow" style="--ac:${actColor(x.act)}">
      <div class="sid"><strong>${esc(x.id)}</strong><span class="muted sm">${fmt(x.start)}</span>${x.act ? `<span class="sm" style="color:${actColor(x.act)}">段${x.act}</span>` : ''}</div>
      <div class="grow col" style="gap:6px"><p class="narr">${esc(x.text)}</p>
        <textarea class="inp" data-prompt="${esc(x.id)}" aria-label="${esc(x.id)} 畫面描述" placeholder="${running('describe') ? '撰寫中…' : '還沒有畫面描述'}">${esc(x.prompt)}</textarea></div></div>`).join('');
  return pageHead(3, '場景', `共 ${p.scenes.length} 個場景。畫面描述可以直接修改，離開欄位就會自動儲存。`, acts_) +
    `<div class="cols"><div class="rcol left">${storyPanel}</div><div class="lcol wide"><section class="panel scenes">${rows}</section></div></div>` + nextFoot('scenes');
}

/* ④ 圖片 */
function budgetBar() {
  const m = money(), spent = m.spent_usd || 0, plan = plannedUsd(), b = m.budget_usd || 1;
  const pct = v => Math.max(0, Math.min(100, v / b * 100));
  const over = plan != null && spent + plan > b + 1e-9;
  return `<div class="budget"><div class="row sm"><strong>預算</strong><span class="grow"></span><span>已花 ${fm(spent)}${plan != null ? ` ＋ 剩餘預估 ${fm(plan)}` : ''} ／ 上限 ${fm(b)}</span></div>
    <div class="bar"><span class="sp" style="width:${pct(spent)}%"></span>${plan != null ? `<span class="pl ${over ? 'over' : ''}" style="width:${pct(plan)}%"></span>` : ''}</div>
    ${over ? `<span class="help warnline">預估會超過預算上限。<button type="button" class="linkbtn" data-act="video-settings">調整預算</button></span>` : ''}</div>`;
}

function imgSide() {
  const st = S.st, im = st.image, e = S.est || {}, cur = st.style.name, curS = st.styles.find(s => s.id === cur);
  const provLabel = Object.fromEntries((st.providers || []).map(p => [p.id, p]));
  const groups = {};
  st.models.image.forEach(m => (groups[m.provider || 'gemini'] = groups[m.provider || 'gemini'] || []).push(m));
  const curM = st.models.image.find(m => m.id === im.model) || {};
  const opts = Object.entries(groups).map(([pid, ms]) => `<optgroup label="${esc((provLabel[pid] || {}).label || pid)}${(provLabel[pid] || {}).key_set ? '' : '（尚未設定金鑰）'}">${ms.map(m =>
    `<option value="${esc(m.id)}" ${m.id === im.model ? 'selected' : ''}>${esc(m.label || m.id)}</option>`).join('')}</optgroup>`).join('');
  const refs = st.references || [];
  return `<section class="panel"><h3>插畫風格</h3>
      <div class="mini-styles">${st.styles.map(s => styleCard(s, cur, true)).join('')}${fromImageCard(true)}</div>
      ${curS ? `<p class="help" style="margin:0">${esc(curS.desc)}</p>` : cur === 'custom' ? '<p class="help" style="margin:0">目前使用自訂畫風文字。</p>' : ''}
      <button type="button" class="btn ghost sm" data-act="avoid">自訂畫風文字與「不要出現」清單</button></section>
    <section class="panel" data-drop="reference"><div class="row"><h3>風格參考圖</h3><span class="grow"></span><button type="button" class="btn sm" data-act="add-ref">${ICON.plus}加入</button></div>
      <span class="help">每張圖都會附上這些參考圖，讓畫風更一致（建議 1–3 張，所有影片共用）。可以直接拖曳圖片到這裡。</span>
      ${refs.length ? `<div class="refs">${refs.map(r => `<div class="ref" style="background-image:url('${r.url}')"><button type="button" class="ref-del" data-del-ref="${esc(r.name)}" aria-label="刪除 ${esc(r.name)}">${ICON.x}</button></div>`).join('')}</div>` : ''}</section>
    <section class="panel"><h3>圖片模型</h3>
      <div class="field" style="margin:0"><label for="im">型號</label><select id="im" data-model="image">${opts}</select></div>
      ${e.key_set === false ? `<p class="help warnline" style="margin:0">這個模型需要 ${esc((provLabel[e.provider] || {}).label || e.provider)} 的金鑰。<button type="button" class="linkbtn" data-act="settings">到設定貼上</button></p>` : ''}
      ${e.refs === false ? '<p class="help" style="margin:0">這個模型不使用風格參考圖，只用文字描述畫風。</p>' : ''}
      <div class="row"><div class="field grow" style="margin:0"><label for="ir">解析度</label><select id="ir" data-model="resolution">${(curM.resolutions || ['1K']).map(r =>
        `<option ${r === im.resolution ? 'selected' : ''}>${r}</option>`).join('')}</select></div>
      ${e.batch_ok ? `<div class="field grow" style="margin:0"><span class="lab">生成全部時</span><div class="seg" role="group" aria-label="生成方式">
        <button type="button" class="${im.bulk_mode === 'batch' ? 'on' : ''}" data-bulk="batch">批次（較慢）</button>
        <button type="button" class="${im.bulk_mode !== 'batch' ? 'on' : ''}" data-bulk="realtime">即時</button></div></div>` : ''}</div>
      <p class="help" style="margin:0">每張約 <strong>${esc(e.each_text || '未知')}</strong>${e.live ? '（fal 即時價格）' : e.checked ? `（價格表 ${esc(e.checked)}）` : ''}
        ${e.pricing_url ? `<button type="button" class="linkbtn" data-url="${esc(e.pricing_url)}">官網價格</button>` : ''}${e.each_usd == null && e.note ? '<br>' + esc(e.note) : ''}</p>
      ${budgetBar()}
      <div class="toggle" style="margin:0"><span>跳過樣張，直接生成全部</span><input type="checkbox" data-image="skip_samples" ${im.skip_samples ? 'checked' : ''} aria-label="跳過樣張"></div>
      <button type="button" class="btn sm" data-run="compare" ${busy() || !S.proj.scenes.length ? 'disabled' : ''}>比較圖片模型（各出 2 張）</button></section>`;
}

function sampleCard(x, approved) {
  const failed = !x.img && (x.status === '失敗' || x.error);
  return `<article class="smp ${failed ? 'bad' : ''}" data-drop="own:${esc(x.id)}">
    <div class="im" style="${x.img ? `background-image:url('${x.img}')` : ''}" ${x.img ? `data-zoom="${x.img}"` : ''}>
      ${x.img ? '' : failed ? `<span class="fail"><strong>生成失敗</strong><span>${esc(failReason(x.error))}</span></span>` : running('samples') ? '<span class="spin"></span>' : '<span class="muted sm">待生成</span>'}
      <span class="lbl">${esc(x.id)}${x.act ? ` · 段${x.act}` : ''}</span></div>
    <div class="bd"><textarea class="inp" data-prompt="${esc(x.id)}" aria-label="${esc(x.id)} 畫面描述">${esc(x.prompt)}</textarea>
      <div class="row"><span class="grow"></span><button type="button" class="btn sm ${failed ? 'primary' : ''}" data-regen-edit="${esc(x.id)}" ${busy() ? 'disabled' : ''}>${failed ? '改描述重生' : '重生這張'}</button></div></div></article>`;
}

function failReason(err) {
  const e = String(err || '');
  if (/PROHIBITED|SAFETY|safety|blocked|policy/i.test(e)) return '被安全過濾擋下。把描述改得溫和一點（避免受傷、武器、恐怖、人物特寫等字眼）再重生。';
  if (/quota|429|RESOURCE_EXHAUSTED/i.test(e)) return '用量超過上限，稍等幾分鐘再試，或檢查帳戶額度。';
  if (/key|401|403|PERMISSION/i.test(e)) return 'API 金鑰有問題，請到設定確認。';
  return e.slice(0, 160) || '原因不明，可以再試一次。';
}

function staleBanner() {
  const st = S.proj.status.stale || [];
  if (!st.length || busy()) return '';
  return `<div class="next warnbox"><div class="grow"><strong>${st.length} 張圖片的描述改過了，圖片還是舊的</strong>
      <p>${esc(st.slice(0, 12).join('、'))}${st.length > 12 ? ' …' : ''}。合成影片時會先用舊圖；想照新描述重畫就按「重生」，覺得舊圖可以就按「保留舊圖」。</p></div>
    <button type="button" class="btn" data-act="show-stale">在分鏡牆查看</button>
    <button type="button" class="btn" data-act="keep-stale">保留舊圖</button>
    <button type="button" class="btn primary" data-act="regen-stale">重生這 ${st.length} 張</button></div>`;
}

/* 樣張還沒完成 → 樣張審核；樣張確認過（或已在生成全部／都完成）→ 分鏡牆。自己切換過就照自己選的。 */
function imgMode() {
  if (S.imgMode) return S.imgMode;
  const p = S.proj, s = p.status;
  const done = p.samples.approved || p.batch_pending || s.images_running || (s.scenes && s.images_have >= s.scenes);
  return done ? 'board' : 'samples';
}

function batchBanner() {
  const p = S.proj;
  if (!p.batch_pending) return '';
  return `<div class="next"><div class="grow"><strong>批次生成進行中（${p.batch_pending} 批）</strong><p>Google 通常幾十分鐘到幾小時完成（最長 24 小時）。可以關掉工具，之後回來按「取回批次結果」。</p></div>
      <button type="button" class="btn primary" data-run="fetch" ${busy() ? 'disabled' : ''}>取回批次結果</button></div>`;
}

function samplesMain() {
  const p = S.proj, s = p.status, e = S.est || {}, sm = p.samples, byId = Object.fromEntries(p.scenes.map(x => [x.id, x]));
  let out = staleBanner() + batchBanner();
  if (s.prompts_missing && !s.images_done) return out + `<div class="empty-card">還有 ${s.prompts_missing} 個場景沒有畫面描述。<button type="button" class="btn" data-step="scenes">到 ③ 場景</button></div>`;
  const remaining = e.count, cost = e.total_text;
  if (!sm.ids.length) {
    if (s.images_have >= s.scenes && s.scenes) return out + `<div class="empty-card"><strong>圖片都完成了</strong><span class="muted">要重生個別圖片，切到「分鏡牆」勾選。</span>
      <button type="button" class="btn primary" data-step="video">下一步：5 影片${ICON.next}</button></div>`;
    return out + `<div class="empty-card"><strong>先生成幾張樣張確認畫風</strong>
      <span class="muted">每一段挑 1–2 個場景先畫（約 5 張），滿意了再一次生成全部${remaining != null ? `（${remaining} 張，約 ${esc(cost)}）` : ''}。</span>
      <div class="row" style="justify-content:center"><button type="button" class="btn" data-run="bulk" ${busy() ? 'disabled' : ''}>跳過，直接生成全部</button>
      <button type="button" class="btn primary" data-run="samples" ${busy() ? 'disabled' : ''}>生成樣張</button></div></div>`;
  }
  const cards = sm.ids.map(id => byId[id]).filter(Boolean).map(x => sampleCard(x, sm.approved)).join('');
  const done = s.images_have >= s.scenes;
  out += `<div class="row"><h3>樣張審核</h3><span class="muted sm">${esc(sm.time)} · ${esc(sm.model)}${sm.approved ? ' · 已確認' : ''}</span><span class="grow"></span>
      <span class="muted sm">點圖片可以放大；描述改完按「重生這張」</span></div>
    <div class="smps">${cards}</div>
    ${done ? `<div class="empty-card"><strong>圖片都完成了</strong><button type="button" class="btn primary" data-step="video">下一步：5 影片${ICON.next}</button></div>` :
    `<div class="approve"><button type="button" class="btn" data-act="retry-style">換個風格再試</button><span class="grow"></span>
      <span class="muted">${remaining != null ? `剩 ${remaining} 張，約 ${esc(cost)}` : ''}</span>
      <button type="button" class="btn primary" data-run="approve_bulk" ${busy() ? 'disabled' : ''}>${ICON.check}畫風 OK，生成全部</button></div>`}`;
  if (p.compare) out += compareBlock();
  return out;
}

function compareBlock() {
  const c = S.proj.compare, models = Object.fromEntries(S.st.models.image.map(m => [m.id, m.label || m.id]));
  return `<section class="panel"><div class="row"><h3>圖片模型比較</h3><span class="muted sm">${esc(c.time)}</span></div>
    ${c.models.map(m => `<div class="cmp"><div class="row"><strong>${esc(models[m] || m)}</strong><span class="grow"></span>
      ${S.st.image.model === m ? '<span class="badge ok">目前使用</span>' : `<button type="button" class="btn sm" data-use-model="${esc(m)}">用這個模型</button>`}</div>
      <div class="cmprow">${c.results.filter(r => r.model === m).map(r => r.img ? `<div class="im" style="background-image:url('${r.img}')" data-zoom="${r.img}"><span class="lbl">${esc(r.scene_id)}</span></div>`
        : `<div class="im"><span class="fail"><span>${esc(failReason(r.error))}</span></span></div>`).join('')}</div></div>`).join('')}</section>`;
}

function statusBadge(x) {
  if (x.own) return '<span class="badge own">我的圖片</span>';
  if (x.stale) return '<span class="badge bad">描述已改，圖是舊的</span>';
  if (x.status === '已完成') return '<span class="badge ok">已完成</span>';
  if (x.status === '生成中') return '<span class="badge">生成中</span>';
  if (x.status === '失敗' || x.status === '需重生') return `<span class="badge bad">${esc(x.status)}</span>`;
  return `<span class="badge">${x.prompt ? '待生成' : '無描述'}</span>`;
}

function fxSelect(x, kind) {
  const v = S.st.video, list = kind === 'motion' ? v.motions : v.transitions;
  const cur = kind === 'motion' ? x.fx_motion : x.fx_transition, eff = kind === 'motion' ? x.eff_motion : x.eff_transition;
  const lab = id => ((list.find(m => m.id === id) || {}).label || id);
  return `<label class="fxsel"><span>${kind === 'motion' ? '運鏡' : '轉場'}</span><select class="inp" data-scenefx="${kind}|${esc(x.id)}">
    <option value="" ${cur ? '' : 'selected'}>自動（${esc(lab(eff))}）</option>${list.map(m => `<option value="${m.id}" ${cur === m.id ? 'selected' : ''}>${esc(m.label)}</option>`).join('')}</select></label>`;
}

function boardMain() {
  const p = S.proj;
  if (!p.scenes.length) return '<p class="muted">還沒有場景。</p>';
  const n = S.picked.size;
  const todo = x => !x.own && (!x.img || x.stale || x.status === '失敗');
  const list = S.boardTodo ? p.scenes.filter(todo) : p.scenes;
  return staleBanner() + batchBanner() + `<div class="toolbar"><div class="seg" role="group" aria-label="篩選"><button type="button" class="${S.boardTodo ? '' : 'on'}" data-todo="0">全部 ${p.scenes.length}</button>
      <button type="button" class="${S.boardTodo ? 'on' : ''}" data-todo="1">需要處理 ${p.scenes.filter(todo).length}</button></div>
      <span class="muted sm">可以把自己的圖片拖到卡片上換圖</span><span class="grow"></span>
      <button type="button" class="btn sm" data-act="pick-all">${n === p.scenes.length ? '取消全選' : '全選'}</button>
      <button type="button" class="btn sm" data-act="pick-bad">選取失敗／待重生</button>
      <button type="button" class="btn sm" data-act="own-multi">${ICON.plus}放入多張我的圖</button>
      ${n ? `<select class="inp sm-sel" data-bulkfx="motion" aria-label="把選取的場景設為某個運鏡"><option value="__">選取的場景：運鏡…</option><option value="">自動</option>${S.st.video.motions.map(m => `<option value="${m.id}">${esc(m.label)}</option>`).join('')}</select>
        <select class="inp sm-sel" data-bulkfx="transition" aria-label="把選取的場景設為某個轉場"><option value="__">選取的場景：轉場…</option><option value="">自動</option>${S.st.video.transitions.map(m => `<option value="${m.id}">${esc(m.label)}</option>`).join('')}</select>` : ''}
      <button type="button" class="btn primary sm" data-act="regen-picked" ${n && !busy() ? '' : 'disabled'}>${n ? `重生選取的 ${n} 張` : '重生選取的圖片'}</button>
      ${p.status.images_have < p.status.scenes && p.status.scenes ? `<button type="button" class="btn sm" data-run="bulk" ${busy() ? 'disabled' : ''}>生成其餘圖片</button>` : ''}</div>
    <div class="board">${list.length ? '' : '<p class="muted">沒有需要處理的圖片。</p>'}${list.map(x => `<article class="scard ${S.picked.has(x.id) ? 'picked' : ''}" data-drop="own:${esc(x.id)}">
      <div class="im" style="${x.img ? `background-image:url('${x.img}')` : ''}" ${x.img ? `data-zoom="${x.img}"` : ''}>${x.img ? '' : (x.error ? `<span class="fail"><span>${esc(failReason(x.error))}</span></span>` : x.prompt ? '待生成' : '無描述')}
        <label><input type="checkbox" data-pick="${esc(x.id)}" ${S.picked.has(x.id) ? 'checked' : ''} ${x.own ? 'disabled' : ''}>${esc(x.id)}</label></div>
      <div class="bd"><div class="row sm"><span class="muted">${fmt(x.start)} – ${fmt(x.end)}</span><span class="grow"></span>${statusBadge(x)}</div>
        <p>${esc(x.text)}</p>
        <textarea class="inp" aria-label="${esc(x.id)} 畫面描述" data-prompt="${esc(x.id)}">${esc(x.prompt)}</textarea>
        <div class="fxrow">${fxSelect(x, 'motion')}${fxSelect(x, 'transition')}</div>
        <div class="row"><span class="grow"></span>
          ${x.own ? `<button type="button" class="btn sm" data-clear-own="${esc(x.id)}">改回 AI 圖</button>` : `<button type="button" class="btn sm" data-own="${esc(x.id)}">換成我的圖</button>`}</div></div></article>`).join('')}</div>`;
}

function pageImages() {
  const p = S.proj, s = p.status;
  if (!p.scenes.length) return pageHead(4, '圖片', '選畫風與圖片模型，先看樣張再生成全部。') + `<div class="cols"><div class="rcol left">${imgSide()}</div>
    <div class="lcol wide"><div class="empty-card">請先完成「③ 場景」。<button type="button" class="btn" data-step="scenes">到 ③ 場景</button></div></div></div>`;
  const m = imgMode(), sm = p.samples;
  const tabs = `<div class="bigtabs" role="tablist" aria-label="檢視">
    <button type="button" role="tab" aria-selected="${m === 'samples'}" class="${m === 'samples' ? 'on' : ''}" data-imgmode="samples"><strong>樣張審核</strong><span>${sm.approved ? '已確認畫風' : sm.ids.length ? `${sm.ids.length} 張樣張，先確認畫風` : '先生成幾張確認畫風'}</span></button>
    <button type="button" role="tab" aria-selected="${m === 'board'}" class="${m === 'board' ? 'on' : ''}" data-imgmode="board"><strong>分鏡牆</strong><span>${s.images_have} / ${s.scenes} 張，逐張檢查與重生${p.batch_pending ? ' · 批次生成中' : ''}</span></button></div>`;
  return pageHead(4, '圖片', `圖片 ${s.images_have} / ${s.scenes}${s.stale && s.stale.length ? `（其中 ${s.stale.length} 張描述已修改）` : ''}${s.images_running ? '（批次生成中）' : ''}。先看樣張確認畫風，再生成全部。`,
      `<button type="button" class="btn ghost sm" data-act="open-images">${ICON.folder}圖片資料夾</button>`) +
    `<div class="cols"><div class="rcol left">${imgSide()}</div><div class="lcol wide col">${tabs}${m === 'board' ? boardMain() : samplesMain()}</div></div>` + nextFoot('images');
}

/* ⑤ 影片 */
function cueFor(sc) {
  if (!sc) return null;
  const t = Number(sc.start || 0);
  return S.cues.find(q => q.end > t + 0.05 && q.start < Number(sc.end || t + 999)) || null;
}

function subOverlay(text, id) {
  const s = S.st.subtitle;
  if (!text) return '';
  const pos = s.position === 'top' ? `top:${s.margin}%` : s.position === 'middle' ? 'top:50%;transform:translate(-50%,-50%)' : `bottom:${s.margin}%`;
  const box = s.box ? `background:rgba(${s.box_color.join(',')},${s.box_opacity / 100});padding:.25em .7em;border-radius:.3em;` : '';
  const fam = s.font_name ? `'${String(s.font_name).replace(/'/g, '')}',` : '';
  return `<span class="suby" ${id ? `id="${id}"` : ''} style="${pos};font-family:${fam}'Microsoft JhengHei','Noto Sans TC',sans-serif;color:${hex(s.color)};
    --sz:${s.size};--ow:${s.outline_width};-webkit-text-stroke-color:${hex(s.outline_color)};max-width:${s.max_width}%;${box}">${esc(text)}</span>`;
}

function sizeOverlay() {
  document.querySelectorAll('.preview').forEach(pv => pv.style.setProperty('--short', Math.min(pv.clientWidth, pv.clientHeight) + 'px'));
}
window.addEventListener('resize', sizeOverlay);

function fontSelect(s) {
  if (!S.fonts) return `<select id="sf" disabled><option>讀取電腦裡的字型中…</option></select>`;
  const opt = f => `<option value="${esc(f.path)}" ${f.path === s.font_path ? 'selected' : ''}>${esc(f.family)}${f.style && !['Regular', 'Normal'].includes(f.style) ? ' ' + esc(f.style) : ''}</option>`;
  const cjk = S.fonts.filter(f => f.cjk), other = S.fonts.filter(f => !f.cjk);
  return `<select id="sf" data-font="1"><option value="" ${!s.font_path ? 'selected' : ''}>預設（系統中文字型）</option>
    <optgroup label="可以顯示中文">${cjk.map(opt).join('')}</optgroup><optgroup label="其他字型（只有英文）">${other.map(opt).join('')}</optgroup></select>`;
}

function tabSub() {
  const s = S.st.subtitle;
  return `<div class="toggle"><span><strong>字幕燒進影片</strong><br><span class="help">開啟後，左邊的預覽會即時顯示字幕效果。關閉時只輸出 .srt。</span></span>
      <input type="checkbox" data-sub="enabled" ${s.enabled ? 'checked' : ''} aria-label="字幕燒進影片"></div>
    <div class="field" data-drop="font"><label for="sf">字型</label>${fontSelect(s)}
      <details class="adv"><summary>使用沒有安裝的字型檔</summary><div class="row" style="margin-top:8px"><button type="button" class="btn sm" data-act="pick-font">選擇字型檔</button>
      <span class="help">${s.font_path ? esc(s.font_path) : '也可以把 .ttf／.otf 拖到這裡'}</span></div></details></div>
    <div class="field"><label for="ss">大小　<span class="muted"><span data-val-for="ss">${s.size}</span>%</span></label><input type="range" id="ss" min="2" max="12" step="0.5" value="${s.size}" data-sub="size" data-num="1"></div>
    <div class="row" style="margin-bottom:14px"><div class="field" style="margin:0"><span class="lab">文字</span><input type="color" value="${hex(s.color)}" data-sub="color" data-color="1" aria-label="文字顏色"></div>
      <div class="field" style="margin:0"><span class="lab">外框</span><input type="color" value="${hex(s.outline_color)}" data-sub="outline_color" data-color="1" aria-label="外框顏色"></div>
      <div class="field" style="margin:0;flex:1"><label for="ow">外框粗細 <span data-val-for="ow">${s.outline_width}</span></label><input type="range" id="ow" min="0" max="12" value="${s.outline_width}" data-sub="outline_width" data-num="1"></div></div>
    <div class="toggle"><span>背景底框</span><input type="checkbox" data-sub="box" ${s.box ? 'checked' : ''} aria-label="背景底框"></div>
    ${s.box ? `<div class="row" style="margin-bottom:14px"><div class="field" style="margin:0"><span class="lab">底框</span><input type="color" value="${hex(s.box_color)}" data-sub="box_color" data-color="1" aria-label="底框顏色"></div>
      <div class="field" style="margin:0;flex:1"><label for="bo">不透明度 <span data-val-for="bo">${s.box_opacity}</span>%</label><input type="range" id="bo" min="0" max="100" value="${s.box_opacity}" data-sub="box_opacity" data-num="1"></div></div>` : ''}
    <div class="field"><span class="lab">位置</span><div class="seg" role="group" aria-label="位置">${[['bottom', '下方'], ['middle', '中間'], ['top', '上方']].map(([k, l]) =>
      `<button type="button" class="${s.position === k ? 'on' : ''}" data-subpos="${k}">${l}</button>`).join('')}</div></div>
    <div class="field"><label for="mg">與邊緣距離 <span data-val-for="mg">${s.margin}</span>%</label><input type="range" id="mg" min="0" max="30" value="${s.margin}" data-sub="margin" data-num="1"></div>
    <button type="button" class="btn sm" data-act="sub-precise">精確預覽（用實際合成程式畫在這個場景上）</button>
    <div class="row" style="margin-top:14px;flex-wrap:wrap"><span class="help grow">修改會自動儲存到這支影片。</span>
      <button type="button" class="btn" data-act="sub-default">儲存為預設字幕樣式</button></div>`;
}

function tabMusic() {
  const m = S.st.music;
  return `<div class="toggle"><span><strong>背景配樂</strong><br><span class="help">自動循環到影片結束。</span></span>
      <input type="checkbox" data-music="enabled" ${m.enabled ? 'checked' : ''} aria-label="背景配樂"></div>
    <div class="field"><label for="mv">音量 <span data-val-for="mv">${m.volume_db}</span> dB</label><input type="range" id="mv" min="-40" max="0" value="${m.volume_db}" data-music="volume_db" data-num="1">
      <span class="help">建議 -15（明顯）～ -24（很淡）。</span></div>
    <div class="toggle"><span>旁白說話時自動壓低配樂</span><input type="checkbox" data-music="duck" ${m.duck ? 'checked' : ''} aria-label="自動壓低"></div>
    <div class="row" style="margin-bottom:14px"><div class="field" style="margin:0;flex:1"><label for="fi">淡入秒數</label><input type="number" id="fi" min="0" max="30" value="${m.fade_in_sec}" data-music="fade_in_sec" data-num="1"></div>
      <div class="field" style="margin:0;flex:1"><label for="fo">淡出秒數</label><input type="number" id="fo" min="0" max="60" value="${m.fade_out_sec}" data-music="fade_out_sec" data-num="1"></div></div>
    ${musicBox('project_music', '這支影片的配樂', '只用在這支影片，有的話會取代共用配樂。')}
    ${musicBox('shared_music', '共用配樂', '每支影片都可以用（這支影片沒有專用配樂時使用）。')}
    <p class="help">請只使用你有權使用的音樂。多首會依檔名順序播放。</p>`;
}

function musicBox(kind, title, desc) {
  const files = (S.music || {})[kind];
  if (!files) { loadMusic(); }
  const list = (files || []).map((f, i, a) => `<div class="trk"><span class="grow">${i + 1}. ${esc(f.name.replace(/^\d{2}_/, ''))}</span>
      <button type="button" class="btn ghost sm icon-only" data-mus-up="${kind}|${i}" ${i ? '' : 'disabled'} aria-label="上移">↑</button>
      <button type="button" class="btn ghost sm icon-only" data-mus-down="${kind}|${i}" ${i < a.length - 1 ? '' : 'disabled'} aria-label="下移">↓</button>
      <button type="button" class="btn ghost sm icon-only" data-mus-del="${kind}|${esc(f.name)}" aria-label="刪除">${ICON.x}</button></div>`).join('');
  return `<div class="panel dropzone" data-drop="${kind}" style="margin-top:10px"><div class="row"><strong>${title}</strong><span class="grow"></span>
      <button type="button" class="btn sm" data-mus-add="${kind}">${ICON.plus}選擇音樂檔</button></div>
    <span class="help">${desc}可以一次選多首，或直接拖曳到這裡；依清單順序播放。</span>
    ${files ? (list || '<span class="muted sm">還沒有音樂</span>') : '<span class="muted sm">讀取中…</span>'}</div>`;
}

async function loadMusic() {
  if (S._musLoading) return; S._musLoading = true;
  try { const n = S.proj && S.proj.name;
    S.music = { project_music: n ? (await call('music_list', 'project_music', n)).files : [], shared_music: (await call('music_list', 'shared_music', n)).files };
  } catch (e) { S.music = { project_music: [], shared_music: [] }; }
  S._musLoading = false; render();
}

function tabOut() {
  const v = S.st.video;
  return `<div class="field"><span class="lab">畫面比例</span><div class="seg" role="group" aria-label="畫面比例">${[['16:9', '16:9 橫式'], ['9:16', '9:16 直式'], ['1:1', '1:1 方形']].map(([k, l]) =>
      `<button type="button" class="${v.aspect === k ? 'on' : ''}" data-aspect="${k}">${l}</button>`).join('')}</div>
      <span class="help">生圖比例會跟著改。已生成的圖片會自動裁切填滿。</span></div>
    <div class="field"><span class="lab">解析度</span><div class="seg" role="group" aria-label="解析度">${['1080p', '4K'].map(k =>
      `<button type="button" class="${v.resolution === k ? 'on' : ''}" data-res="${k}">${k}</button>`).join('')}</div>
      <span class="help">4K 輸出較慢，建議圖片解析度選 2K 以上。</span></div>
    <div class="toggle"><span>結尾畫面漸暗</span><input type="checkbox" data-video="fade_out_enabled" ${v.fade_out_enabled ? 'checked' : ''} aria-label="結尾漸暗"></div>
`;
}

function tabFx() {
  const v = S.st.video, m = v.motion, t = v.transition;
  const spd = Number(m.speed || 1), spdLab = spd < 0.8 ? '慢' : spd > 1.3 ? '快' : '中';
  const picks = new Set(m.pick || []), mix = new Set(t.mix || []);
  return `<div class="field"><span class="lab">運鏡方式</span><div class="seg" role="group" aria-label="運鏡方式">${[['legacy', '原本三種'], ['cycle', '自動輪流'], ['random', '隨機']].map(([k, l]) =>
      `<button type="button" class="${m.mode === k ? 'on' : ''}" data-fxmode="${k}">${l}</button>`).join('')}</div>
      <span class="help">${m.mode === 'legacy' ? '推近、拉遠、左右平移輪流（之前的做法）。' : m.mode === 'cycle' ? '依下面勾選的方向輪流，相鄰兩張不會一樣。' : '從勾選的方向隨機挑，相鄰兩張不會一樣。'}</span></div>
    ${m.mode !== 'legacy' ? `<div class="field"><span class="lab">使用的方向</span><div class="checks">${v.motions.map(x =>
      `<label><input type="checkbox" data-fxpick="${x.id}" ${picks.has(x.id) ? 'checked' : ''}>${esc(x.label)}</label>`).join('')}</div></div>` : ''}
    <div class="field"><label for="fxs">移動速度 <span data-val-for="fxs">${spd}</span> 倍（<span id="fxs-lab">${spdLab}</span>）</label>
      <input type="range" id="fxs" min="0.4" max="2" step="0.1" value="${spd}" data-fxspeed="1"><span class="help">越快，推拉與平移的幅度越大。助眠、說故事建議 0.6～1；Podcast、知識講解可以 1～1.4。</span></div>
    <div class="field"><span class="lab">轉場</span><div class="seg wrap" role="group" aria-label="轉場">${v.transitions.map(x =>
      `<button type="button" class="${t.type === x.id ? 'on' : ''}" data-fxtrans="${x.id}">${esc(x.label)}</button>`).join('')}
      <button type="button" class="${t.type === 'mix' ? 'on' : ''}" data-fxtrans="mix">混合</button></div>
      ${t.type === 'mix' ? `<div class="checks">${v.transitions.map(x => `<label><input type="checkbox" data-fxmix="${x.id}" ${mix.has(x.id) ? 'checked' : ''}>${esc(x.label)}</label>`).join('')}</div>
        <span class="help">依序輪流使用勾選的轉場。</span>` : ''}</div>
    <div class="field"><label for="fxt">轉場秒數 <span data-val-for="fxt">${v.crossfade_sec}</span> 秒</label>
      <input type="range" id="fxt" min="0.3" max="3" step="0.1" value="${v.crossfade_sec}" data-fxsec="1"><span class="help">翻頁建議 1.2 秒以上，看起來比較柔和。</span></div>
    <p class="help">想替個別場景指定方向或轉場：到「④ 圖片」→ 分鏡牆，每張卡片下面都可以選。改完按 ▶ 預覽就看得到。</p>`;
}

function pageVideo() {
  const p = S.proj, s = p.status, sc = p.scenes[S.sel];
  const ratio = S.st.video.aspect === '9:16' ? 'r916' : S.st.video.aspect === '1:1' ? 'r11' : '';
  const ready = s.scenes && s.images_have >= s.scenes;
  const actions = `${p.video ? `<button type="button" class="btn" data-act="open-video">${ICON.play}播放完成的影片</button><button type="button" class="btn" data-act="video-loc">${ICON.folder}開啟檔案位置</button><button type="button" class="btn" data-act="export">匯出到…</button>` : ''}
    <button type="button" class="btn primary" data-run="compose" ${busy() || !s.scenes ? 'disabled' : ''}>${p.video ? '重新合成' : '合成影片'}</button>`;
  const dur = s.duration || (p.scenes.length ? Number(p.scenes[p.scenes.length - 1].end || 0) : 0);
  const prev = p.scenes.length ? `<div class="pvwrap" id="pvWrap"><div class="preview pv ${ratio}" id="pv">
      <div class="pvimg" id="pvB"></div><div class="pvimg" id="pvA"></div><div class="pvfade" id="pvF"></div>
      <span class="tag" id="pvTag"></span>${S.st.subtitle.enabled ? subOverlay(' ', 'pvSub') : `<span class="tag r">字幕不燒進影片</span>`}
      ${p.audio_url ? '' : '<span class="empty">沒有旁白音檔，無法播放預覽</span>'}</div>
    <div class="pvbar"><button type="button" class="btn primary sm icon-only" data-act="pv-play" id="pvBtn" aria-label="播放或暫停" ${p.audio_url ? '' : 'disabled'}>${ICON.play}</button>
      <span class="t" id="pvTime">00:00 / ${fmt(dur)}</span>
      <input type="range" id="pvSeek" min="0" max="${dur}" step="0.1" value="0" aria-label="播放位置">
      <button type="button" class="btn ghost sm" data-act="pv-scene">從選取的場景播放</button>
      <button type="button" class="btn ghost sm icon-only" data-act="pv-full" id="pvFullBtn" aria-label="全螢幕（F）" title="全螢幕（F）">${PV_FULL_ICON}</button></div></div>
    <audio id="pvAud" src="${p.audio_url || ''}" preload="auto"></audio>
    <span class="help">即時預覽：用畫面模擬運鏡、轉場、字幕與配樂，不用等合成。和最後的影片可能有些微差異（例如字體邊緣），想看實際效果可以用字幕設定裡的「精確預覽」。</span>`
    : `<div class="preview"><span class="empty">還沒有場景。</span></div>`;
  const strip = p.scenes.length ? `<div class="strip" data-keep-scroll="strip">${p.scenes.map((x, i) => `<button type="button" class="sthumb ${i === S.sel ? 'on' : ''}" data-sel="${i}" data-drop="own:${esc(x.id)}">
      <span class="im" style="${x.img ? `background-image:url('${x.img}')` : ''}">${x.img ? '' : (x.prompt ? '待生成' : '無描述')}</span>
      <small>${esc(x.id)} · ${fmt(x.start)}</small></button>`).join('')}</div>` : '';

  const tabs = [['fx', '運鏡轉場'], ['sub', '字幕'], ['music', '配樂'], ['out', '輸出']];
  const side = `<section class="panel"><div class="tabs" role="tablist">${tabs.map(([k, l]) => `<button type="button" role="tab" class="${S.vidTab === k ? 'on' : ''}" data-vtab="${k}">${l}</button>`).join('')}</div>
    ${({ fx: tabFx, sub: tabSub, music: tabMusic, out: tabOut })[S.vidTab]()}</section>`;
  return pageHead(5, '影片', ready ? '圖片都齊了。先按 ▶ 預覽，調好字幕與配樂後再按「合成影片」。' : `還有 ${Math.max(0, s.scenes - s.images_have)} 張圖片沒完成，沒有圖的場景會用前一張圖。`, actions) +
    `<div class="cols"><div class="lcol wide col">${prev}${strip}</div><div class="rcol">${side}</div></div>` + nextFoot('video');
}

/* ---------- 即時預覽播放器 ---------- */
const PV_FULL_ICON = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>';
const PV_EXIT_ICON = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>';

function pvFull() {
  const w = $('#pvWrap'); if (!w) return;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => { });
  else (w.requestFullscreen ? w.requestFullscreen() : Promise.reject()).catch(() => toast('這台電腦不支援全螢幕預覽', 'err'));
}

let pvIdle = 0;
function pvWake() {
  const w = $('#pvWrap'); if (!w) return;
  w.classList.remove('idle'); clearTimeout(pvIdle);
  if (document.fullscreenElement === w) pvIdle = setTimeout(() => w.classList.add('idle'), 2500);
}
document.addEventListener('fullscreenchange', () => {
  const full = !!document.fullscreenElement, b = $('#pvFullBtn');
  if (b) { b.innerHTML = full ? PV_EXIT_ICON : PV_FULL_ICON; b.setAttribute('aria-label', full ? '離開全螢幕（Esc）' : '全螢幕（F）'); }
  setTimeout(sizeOverlay, 50); pvWake();
});
document.addEventListener('mousemove', () => { if (document.fullscreenElement) pvWake(); });
document.addEventListener('dblclick', e => { if (e.target.closest && e.target.closest('#pv')) pvFull(); });
document.addEventListener('keydown', e => {
  if (S.view !== 'project' || S.step !== 'video' || !$('#pvWrap')) return;
  if (!$('#modal').classList.contains('hidden')) return;
  const t = e.target, typing = t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName)) && !(t.id === 'pvSeek');
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === 'f' || e.key === 'F') { e.preventDefault(); pvFull(); }
  else if (e.key === ' ' && (document.fullscreenElement || t === document.body)) { e.preventDefault(); pvToggle(); pvWake(); }
});
const PV = { raf: 0, mus: [], musIdx: 0, gain: 0, lastA: null, lastB: null };

function pvScenes() {   // 沒有圖的場景沿用前一張圖（跟合成時一樣）
  let last = null;
  return S.proj.scenes.map(x => { if (x.img) last = x.img; return { ...x, src: x.img || last, s: Number(x.start || 0), e: Number(x.end || 0) }; });
}

function pvSetup() {
  cancelAnimationFrame(PV.raf);
  PV.mus.forEach(a => { a.pause(); a.src = ''; }); PV.mus = [];
  const aud = $('#pvAud');
  if (!aud || S.view !== 'project' || S.step !== 'video') { S.pv.playing = false; return; }
  PV.sc = pvScenes(); PV.lastA = PV.lastB = null;
  const cfg = S.proj.preview || {}, mc = cfg.music || {};
  if (mc.enabled && (cfg.music_urls || []).length) {
    PV.mus = cfg.music_urls.map(u => { const a = new Audio(u); a.preload = 'auto'; a.volume = 0; return a; });
    PV.mus.forEach((a, i) => a.onended = () => { if (!S.pv.playing) return; PV.musIdx = (i + 1) % PV.mus.length; PV.mus[PV.musIdx].currentTime = 0; PV.mus[PV.musIdx].play().catch(() => {}); });
  }
  aud.currentTime = S.pv.t || 0;
  aud.onended = () => { S.pv.playing = false; pvMusicPause(); pvButton(); };
  $('#pvSeek').oninput = ev => pvSeek(Number(ev.target.value));
  pvDraw(S.pv.t || 0);
  if (S.pv.playing) { aud.play().then(() => pvMusicSync(aud.currentTime, true)).catch(() => { S.pv.playing = false; pvButton(); }); }
  pvButton();
  PV.raf = requestAnimationFrame(pvTick);
}

function pvButton() {
  const b = $('#pvBtn'); if (!b) return;
  b.innerHTML = S.pv.playing ? '<svg class="icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 4h4v16H6zM14 4h4v16h-4z"/></svg>' : ICON.play;
}

function pvToggle() {
  const aud = $('#pvAud'); if (!aud) return;
  if (S.pv.playing) { aud.pause(); pvMusicPause(); S.pv.playing = false; }
  else { S.pv.playing = true; aud.play().then(() => pvMusicSync(aud.currentTime, true)).catch(() => { S.pv.playing = false; pvButton(); toast('無法播放旁白音檔', 'err'); }); }
  pvButton();
}

function pvSeek(t) {
  const aud = $('#pvAud'); if (!aud) return;
  S.pv.t = t; aud.currentTime = t; pvDraw(t);
  if (S.pv.playing) pvMusicSync(t, true);
}

function pvMusicPause() { PV.mus.forEach(a => a.pause()); }

function pvMusicSync(t, force) {   // 配樂從影片開頭循環播放：算出 t 秒時該播哪一首的哪個位置
  if (!PV.mus.length) return;
  const durs = PV.mus.map(a => isFinite(a.duration) && a.duration > 0 ? a.duration : 0);
  const total = durs.reduce((x, y) => x + y, 0);
  let idx = 0, off = t;
  if (total > 0) { off = t % total; while (idx < durs.length - 1 && off >= durs[idx]) { off -= durs[idx]; idx++; } }
  PV.mus.forEach((a, i) => { if (i !== idx) a.pause(); });
  const a = PV.mus[idx]; PV.musIdx = idx;
  if (force || Math.abs(a.currentTime - off) > 0.6) a.currentTime = off;
  if (a.paused) a.play().catch(() => {});
}

function pvTick() {
  const aud = $('#pvAud');
  if (!aud) return;
  if (S.pv.playing) { S.pv.t = aud.currentTime; pvDraw(S.pv.t); }
  PV.raf = requestAnimationFrame(pvTick);
}

const PV_MOTIONS = {   // 跟合成程式（compose.py 的 MOTIONS）一樣的運鏡
  zoom_in: [1, 'Z', [0, 0], [0, 0]], zoom_out: ['Z', 1, [0, 0], [0, 0]],
  zoom_in_tl: [1, 'Z', [0, 0], [-1, -1]], zoom_in_tr: [1, 'Z', [0, 0], [1, -1]], zoom_in_bl: [1, 'Z', [0, 0], [-1, 1]], zoom_in_br: [1, 'Z', [0, 0], [1, 1]],
  pan_left: ['P', 'P', [1, 0], [-1, 0]], pan_right: ['P', 'P', [-1, 0], [1, 0]], pan_up: ['P', 'P', [0, 1], [0, -1]], pan_down: ['P', 'P', [0, -1], [0, 1]],
  diag_up: ['P', 'P', [-1, 1], [1, -1]], diag_down: ['P', 'P', [-1, -1], [1, 1]], static: [1, 1, [0, 0], [0, 0]],
};

function pvDraw(t) {
  const sc = PV.sc || pvScenes(), cfg = S.proj.preview || {}, A = $('#pvA'), B = $('#pvB');
  if (!A || !sc.length) return;
  let i = sc.findIndex(x => t < x.e); if (i < 0) i = sc.length - 1;
  const cur = sc[i], xf = Number(cfg.crossfade_sec || 0), sp = Number(cfg.speed || 1);
  const Z = 1 + (Number(cfg.max_zoom || 1.12) - 1) * sp, P = 1 + (Number(cfg.pan_zoom || 1.1) - 1) * sp;
  const kb = (x, tt) => {   // 運鏡（緩起緩停）；平移量 = (縮放 - 1) / 2 / 縮放 的比例
    const s0 = sc.indexOf(x) > 0 ? x.s - xf : x.s;   // 合成時下一張的運鏡從轉場開始就在動
    const p = Math.min(1, Math.max(0, (tt - s0) / Math.max(0.1, x.e - s0))), e = 0.5 - 0.5 * Math.cos(Math.PI * p);
    const d = PV_MOTIONS[x.eff_motion] || PV_MOTIONS.zoom_in, val = z => z === 'Z' ? Z : z === 'P' ? P : z;
    const z = val(d[0]) + (val(d[1]) - val(d[0])) * e;
    const fx = d[2][0] + (d[3][0] - d[2][0]) * e, fy = d[2][1] + (d[3][1] - d[2][1]) * e;
    const room = (z - 1) / 2 / z * 100;
    return `scale(${z}) translate(${-fx * room}%, ${-fy * room}%)`;
  };
  if (PV.lastA !== cur.src) { A.style.backgroundImage = cur.src ? `url('${cur.src}')` : 'none'; PV.lastA = cur.src; }
  // 轉場發生在這個場景的最後 xf 秒（跟合成程式一樣）
  const nxt = sc[i + 1], outT = nxt && xf > 0 && cur.e - t < xf && nxt.src !== cur.src;
  let from = null, to = null, a = 0, kind = 'crossfade';
  if (outT) { from = cur; to = nxt; a = 1 - (cur.e - t) / xf; kind = cur.eff_transition; }
  A.style.filter = B.style.filter = ''; A.style.zIndex = 1; B.style.zIndex = 0; B.style.transformOrigin = A.style.transformOrigin = 'center';
  const F = $('#pvF'); let black = 0;
  if (from) {
    // B = 舊的那張，A = 新的那張
    if (PV.lastA !== to.src) { A.style.backgroundImage = `url('${to.src}')`; PV.lastA = to.src; }
    if (PV.lastB !== from.src) { B.style.backgroundImage = from.src ? `url('${from.src}')` : 'none'; PV.lastB = from.src; }
    A.style.transform = kb(to, t); B.style.transform = kb(from, t);
    a = Math.min(1, Math.max(0, a));
    if (kind === 'black') { B.style.opacity = a < 0.5 ? 1 : 0; A.style.opacity = a < 0.5 ? 0 : 1; black = a < 0.5 ? 2 * a : 2 - 2 * a; }
    else if (kind === 'blur') { const b = Math.sin(Math.PI * a) * 14; B.style.opacity = 1; A.style.opacity = a; A.style.filter = B.style.filter = `blur(${b}px)`; }
    else if (kind === 'pageturn') { const e = 0.5 - 0.5 * Math.cos(Math.PI * a); A.style.opacity = 1; B.style.opacity = 1; B.style.zIndex = 2;
      B.style.transformOrigin = 'left center'; B.style.transform = `perspective(1400px) rotateY(${-e * 90}deg)`; B.style.filter = `brightness(${1 - 0.45 * Math.sin(e * Math.PI / 2)})`; }
    else if (kind === 'cut') { A.style.opacity = a < 0.5 ? 0 : 1; B.style.opacity = 1; }
    else { A.style.opacity = a; B.style.opacity = 1; }
  } else { A.style.transform = kb(cur, t); A.style.opacity = 1; B.style.opacity = 0; }
  const dur = S.proj.status.duration || sc[sc.length - 1].e, fo = Number(cfg.fade_out || 0);
  F.style.opacity = Math.max(black, fo > 0 && t > dur - fo ? Math.min(1, (t - (dur - fo)) / fo) : 0);
  $('#pvTag').textContent = `${cur.id} · ${fmt(cur.s)} – ${fmt(cur.e)}`;
  const q = S.cues.find(c => t >= c.start && t < c.end), sub = $('#pvSub');
  if (sub) { sub.textContent = q ? q.text : ''; sub.style.visibility = q ? 'visible' : 'hidden'; }
  $('#pvTime').textContent = `${fmt(t)} / ${fmt(dur)}`;
  const sk = $('#pvSeek'); if (sk && document.activeElement !== sk) sk.value = t;
  if (S.sel !== i && S.pv.playing) { S.sel = i; markStrip(); }
  if (PV.mus.length && S.pv.playing) {
    const mc = cfg.music || {}, base = Math.pow(10, Number(mc.volume_db ?? -18) / 20);
    let g = base * (mc.duck && q ? 0.35 : 1);
    if (mc.fade_in_sec > 0) g *= Math.min(1, t / mc.fade_in_sec);
    if (mc.fade_out_sec > 0 && t > dur - mc.fade_out_sec) g *= Math.max(0, (dur - t) / mc.fade_out_sec);
    PV.gain += (g - PV.gain) * 0.08;
    const am = PV.mus[PV.musIdx]; if (am) am.volume = Math.min(1, Math.max(0, PV.gain));
  }
}

function markStrip() {
  document.querySelectorAll('.sthumb').forEach((b, k) => b.classList.toggle('on', k === S.sel));
  const on = document.querySelector('.sthumb.on'), st = $('.strip');
  if (on && st) { const l = on.offsetLeft - st.offsetLeft; if (l < st.scrollLeft || l > st.scrollLeft + st.clientWidth - on.clientWidth) st.scrollLeft = l - 40; }
}

/* ⑥ 上架：首圖文字樣式 */
function fontOpts(cur, emptyLabel) {
  const opt = f => `<option value="${esc(f.path)}" ${f.path === cur ? 'selected' : ''}>${esc(f.family)}${f.style && !['Regular', 'Normal'].includes(f.style) ? ' ' + esc(f.style) : ''}</option>`;
  const fs = S.fonts || [];
  return `<option value="" ${!cur ? 'selected' : ''}>${emptyLabel}</option><optgroup label="可以顯示中文">${fs.filter(f => f.cjk).map(opt).join('')}</optgroup>
    <optgroup label="其他字型（只有英文）">${fs.filter(f => !f.cjk).map(opt).join('')}</optgroup>`;
}

function thumbStylePanel() {
  const t = S.thumb, y = S.proj.youtube;
  if (!t) return '<section class="panel"><span class="muted">讀取首圖設定中…</span></section>';
  const no = S.thumbNo || ((y.thumbs.find(x => x.chosen) || y.thumbs.find(x => x.img) || {}).no || 1);
  const rng = (k, lab, min, max, step, val, unit = '') => `<div class="field" style="margin:0"><label for="tp-${k}">${lab} <span data-val-for="tp-${k}">${val}</span>${unit}</label>
    <input type="range" id="tp-${k}" min="${min}" max="${max}" step="${step}" value="${val}" data-tp="${k}" data-num="1"></div>`;
  const col = (k, lab) => `<div class="field" style="margin:0"><span class="lab">${lab}</span><input type="color" value="${hex(t[k])}" data-tp="${k}" data-color="1" aria-label="${lab}"></div>`;
  const autoSize = !t.text_size, autoL = !t.label_size;
  return `<section class="panel" id="tstyle"><div class="row"><h3>首圖文字樣式</h3><span class="grow"></span>
      ${S.thumbDirty ? '<span class="badge">有修改還沒套用</span>' : ''}
      <div class="seg" role="group" aria-label="預覽哪一張">${y.thumbs.filter(x => x.img).map(x => `<button type="button" class="${x.no === no ? 'on' : ''}" data-tpno="${x.no}">首圖 ${x.no}</button>`).join('')}</div></div>
    <div class="tstyle">
      <div class="tprev"><img id="tp-img" alt="首圖預覽" src=""><span class="muted sm" id="tp-msg">產生預覽中…</span></div>
      <div class="col" style="gap:14px">
        <div class="tgroup"><strong>大字（標語）</strong>
          <div class="field" style="margin:0"><label for="tp-font">字型</label><select id="tp-font" data-tp="font_path">${fontOpts(t.font_path, t.font_name ? `預設（${esc(t.font_name)}）` : '預設（系統中文字型）')}</select></div>
          <label class="row sm"><input type="checkbox" data-tpauto="text_size" ${autoSize ? 'checked' : ''}> 大小自動（放得下的最大字）</label>
          ${autoSize ? '' : rng('text_size', '大小', 40, 240, 2, t.text_size, ' px')}
          ${rng('line_gap', '行距', 0.9, 1.8, 0.05, t.line_gap ?? 1.15, ' 倍')}
          <div class="field" style="margin:0"><label for="tp-align">文字位置</label><select id="tp-align" data-tp="align">
            ${[['left', '靠左'], ['center', '置中'], ['right', '靠右']].map(([v, l]) => `<option value="${v}" ${(t.align || 'left') === v ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
          ${rng('pos_y', '上下位置', 10, 90, 1, t.pos_y ?? 50, '%（50 = 正中間）')}
          ${rng('margin', '與邊緣距離', 16, 400, 4, t.margin ?? 64, ' px')}
          <div class="row" style="gap:14px;align-items:flex-end">${col('text_color', '文字')}${col('stroke_color', '外框')}
            <div class="grow">${rng('stroke_width', '外框粗細', 0, 16, 1, t.stroke_width ?? 8)}</div></div></div>
        <div class="tgroup"><strong>小字</strong>
          <div class="field" style="margin:0"><label for="yt-label">內容（例如節目名稱、集數；可以空白）</label><input type="text" class="inp" id="yt-label" value="${esc(S.thumbLabel ?? y.label)}" data-tplabel="1"></div>
          <div class="field" style="margin:0"><label for="tp-lfont">字型</label><select id="tp-lfont" data-tp="label_font_path">${fontOpts(t.label_font_path, '跟大字一樣')}</select></div>
          <label class="row sm"><input type="checkbox" data-tpauto="label_size" ${autoL ? 'checked' : ''}> 大小自動（大字的 0.42 倍）</label>
          ${autoL ? '' : rng('label_size', '大小', 20, 140, 2, t.label_size, ' px')}
          <div class="row" style="gap:14px;align-items:flex-end">${col('label_color', '文字')}
            <div class="toggle grow" style="margin:0"><span>底框</span><input type="checkbox" data-tp="label_box" ${t.label_box !== false ? 'checked' : ''} aria-label="小字底框"></div></div>
          ${t.label_box !== false ? `<div class="row" style="gap:14px;align-items:flex-end">${col('label_box_color', '底框')}<div class="grow">${rng('label_box_opacity', '底框不透明度', 0, 100, 1, t.label_box_opacity ?? 59, '%')}</div></div>` : ''}</div>
        <div class="row" style="flex-wrap:wrap"><button type="button" class="btn" data-act="tp-default">儲存為預設樣式</button><span class="grow"></span>
          <button type="button" class="btn" data-act="yt-relayout">套用到所有首圖</button>
          <button type="button" class="btn primary" data-act="tp-one">套用到首圖 ${no}</button></div>
        <span class="help">「套用到首圖 ${no}」只改這一張，其他張不動；「套用到所有首圖」3 張一起改；「儲存為預設樣式」只存設定（之後新影片都用這組字型、顏色、位置），不改任何圖。都不花錢。</span>
      </div></div></section>`;
}

let _tpTimer = 0, _tpSeq = 0;
function thumbPreview(delay = 250) {
  clearTimeout(_tpTimer);
  _tpTimer = setTimeout(async () => {
    const y = S.proj && S.proj.youtube; if (!y || !S.thumb || !$('#tp-img')) return;
    const no = S.thumbNo || ((y.thumbs.find(x => x.chosen) || y.thumbs.find(x => x.img) || {}).no || 1);
    const hookEl = document.querySelector(`[data-hook="${no}"]`), th = y.thumbs.find(x => x.no === no) || {};
    const label = $('#yt-label') ? $('#yt-label').value : y.label, seq = ++_tpSeq;
    try {
      const r = await window.pywebview.api.thumb_preview(S.proj.name, no, hookEl ? hookEl.value : th.hook, label, S.thumb);
      if (seq !== _tpSeq || !$('#tp-img')) return;
      if (r.ok === false) { $('#tp-msg').textContent = r.error; return; }
      $('#tp-img').src = r.url + '&r=' + seq;
      $('#tp-msg').textContent = r.missing ? `字型沒有這些字，已用正黑體補：${r.missing}` : '';
    } catch (e) { }
  }, delay);
}

/* ⑥ 上架：標題、說明欄、標籤、首圖 */
function publishPanel() {
  const pb = S.proj.publish;
  if (!pb) return `<section class="panel"><div class="row"><h3>標題與說明欄</h3><span class="grow"></span>
      <button type="button" class="btn primary sm" data-act="pub-gen" ${busy() ? 'disabled' : ''}>AI 寫標題與說明欄</button></div>
      <span class="help">AI 依稿件（或字幕）寫 6 個標題、6 組首圖大字、說明欄（內文＋章節時間＋hashtag）和標籤。只用文字模型，幾乎不花錢。</span></section>`;
  const f = pb.final || {};
  const titles = pb.titles.map((t, i) => `<button type="button" class="opt ${t === f.title ? 'on' : ''}" data-pub-title="${i}"><span class="badge">${i + 1}</span><span>${esc(t)}</span></button>`).join('');
  return `<section class="panel"><div class="row"><h3>標題（${pb.titles.length} 個選項）</h3><span class="muted sm">點一個帶到下面，也可以直接改</span><span class="grow"></span>
      <button type="button" class="btn ghost sm" data-act="pub-gen" ${busy() ? 'disabled' : ''}>重新產生</button></div>
      <div class="col" style="gap:6px">${titles}</div>
      ${hookOptions()}
      <div class="field"><label for="pub-title">上架標題</label><div class="row"><input type="text" id="pub-title" class="inp grow" maxlength="100" value="${esc(f.title || '')}">
        <button type="button" class="btn ghost sm" data-act="pub-copy-title">${ICON.copy}複製</button></div></div>
      <div class="field"><label for="pub-desc">說明欄${pb.chapters && pb.chapters.length ? `（已接上 ${pb.chapters.length} 個章節時間）` : ''}</label>
        <textarea id="pub-desc" class="inp" rows="12">${esc(f.description || '')}</textarea>
        <div class="row"><span class="help grow">章節時間是配音時記下的，已換算成最後的速度。YouTube 要 3 個以上章節、第一個是 00:00 才會顯示。</span><button type="button" class="btn ghost sm" data-act="pub-copy-desc">${ICON.copy}複製</button></div></div>
      <div class="field"><label for="pub-tags">標籤（用逗號分開）</label><textarea id="pub-tags" class="inp" rows="3">${esc((f.tags || []).join(', '))}</textarea>
        <div class="row"><span class="help grow">YouTube 標籤合計最多 500 個字元。</span><button type="button" class="btn ghost sm" data-act="pub-copy-tags">${ICON.copy}複製</button></div></div>
      <div class="row" style="justify-content:flex-end">${f.edited ? `<span class="badge ok">已確認 ${esc(f.saved_at || '')}</span>` : '<span class="muted sm">還沒確認</span>'}
        <button type="button" class="btn primary" data-act="pub-save">確認上架資料</button></div>
      <span class="help">確認後會存成影片資料夾 youtube 裡的「上架資料.txt」。</span></section>
    ${uploadPanel()}`;
}

function nextSlot() {
  const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(20, 0, 0, 0);
  const z = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${z(d.getMonth() + 1)}-${z(d.getDate())}T20:00`;
}

function uploadPanel() {
  const p = S.proj, pb = p.publish, up = pb.upload, y = S.ytAuth;
  if (y === undefined) { call('yt_status').then(r => { S.ytAuth = r; render(); }).catch(() => { }); }
  const hasThumb = p.youtube && p.youtube.thumbs.some(t => t.chosen);
  const need = [!p.status.video && '影片還沒合成（⑤ 影片）', !(y && y.logged_in) && 'YouTube 還沒登入'].filter(Boolean);
  const done = up ? `<div class="okbar"><strong>已上傳</strong> ${esc(up.uploaded_at)}${up.publish_at ? ' · 排程公開 ' + esc(up.publish_at) : ''}
      <button type="button" class="linkbtn" data-url="${esc(up.studio)}">打開 YouTube 工作室</button>${up.locked ? `<br><span class="warn sm">${esc(up.locked)}</span>` : ''}${up.note ? `<br><span class="muted sm">${esc(up.note)}</span>` : ''}</div>` : '';
  const rej = pb.rejected ? `<div class="warnbar">已退回（${esc(pb.rejected.time)}）：${esc(pb.rejected.reason || '沒有寫原因')}</div>` : '';
  return `<section class="panel"><div class="row"><h3>上傳到 YouTube</h3><span class="grow"></span>
      ${y ? (y.logged_in ? `<span class="pill ok">${esc(y.channel || '已登入')}</span>` : '<span class="pill">尚未登入</span>') : ''}
      <button type="button" class="btn ghost sm" data-act="yt-auth">YouTube 登入設定</button></div>
    ${done}${rej}
    <div class="row" style="gap:12px;align-items:flex-end">
      <div class="field" style="margin:0"><label for="up-priv">公開方式</label><select id="up-priv">
        <option value="schedule">排程公開</option><option value="private">私人</option><option value="unlisted">不公開</option><option value="public">立即公開</option></select></div>
      <div class="field" style="margin:0"><label for="up-when">排程時間</label><input type="datetime-local" id="up-when" value="${esc(S._upWhen || nextSlot())}"></div>
      <span class="grow"></span>
      <button type="button" class="btn" data-act="pub-reject" ${busy() ? 'disabled' : ''}>退回</button>
      <button type="button" class="btn primary" data-act="pub-upload" ${busy() || need.length ? 'disabled' : ''}>${ICON.check}通過並上傳</button></div>
    <span class="help">${need.length ? '還不能上傳：' + need.join('、') + '。' : `會用上面的標題、說明欄、標籤和${hasThumb ? '選好的首圖' : '（還沒選首圖，YouTube 會自動擷取畫面）'}上傳。`}
      API 專案還沒通過 Google 審核時，影片會被鎖成「私人」，需要到 YouTube 工作室手動設定排程。</span></section>`;
}

async function uploadNow() {
  const priv = $('#up-priv').value, when = $('#up-when').value;
  if (priv === 'schedule' && !when) return toast('請設定排程時間', 'err');
  S._upWhen = when;
  const msg = priv === 'schedule' ? `確定通過並上傳嗎？會排程在 ${when.replace('T', ' ')} 公開。` : '確定通過並上傳嗎？';
  if (!(await confirmDialog(msg))) return;
  startRun('upload', { title: $('#pub-title').value, description: $('#pub-desc').value, tags: $('#pub-tags').value, privacy: priv, publish_at: when });
}

async function rejectNow() {
  openModal(`<h3>退回這支影片</h3><div class="field"><label for="rj-why">退回原因（例如：第 3 章圖片要換、標題太長）</label><textarea id="rj-why" rows="3"></textarea></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="rj-x">取消</button><button type="button" class="btn primary" id="rj-ok">退回</button></div>`);
  $('#rj-x').onclick = closeModal;
  $('#rj-ok').onclick = async () => { try { await call('publish_reject', S.proj.name, $('#rj-why').value); closeModal(); await refreshProject(); toast('已退回'); render(); } catch (e) { } };
}

async function ytAuthDialog() {
  let y; try { y = await call('yt_status'); } catch (e) { return; }
  S.ytAuth = y;
  openModal(`<h3>YouTube 上傳設定</h3>
    <div class="field"><span class="lab">1. client_secret.json</span><div class="row">${y.client ? '<span class="pill ok">已設定</span>' : '<span class="pill">尚未設定</span>'}<span class="grow"></span>
      <button type="button" class="btn sm" id="ya-client">選擇 client_secret.json</button></div>
      <span class="help">可以直接用可可餅乾熊工具資料夾裡的那一份。沒有的話：Google Cloud → API 和服務 → 啟用 YouTube Data API v3 → 憑證 → 建立「OAuth 用戶端 ID」（電腦版應用程式）→ 下載 JSON。</span></div>
    <div class="field"><span class="lab">2. 登入頻道</span><div class="row">${y.logged_in ? `<span class="pill ok">${esc(y.channel || '已登入')}</span>` : '<span class="pill">尚未登入</span>'}<span class="grow"></span>
      ${y.logged_in ? '<button type="button" class="btn ghost sm" id="ya-out">登出</button>' : ''}<button type="button" class="btn sm" id="ya-in" ${y.client ? '' : 'disabled'}>${y.logged_in ? '換個頻道重新登入' : '登入 YouTube'}</button></div>
      <span class="help">會打開瀏覽器：選要上傳的頻道（例如 goodnightstory.co）。出現「Google 尚未驗證這個應用程式」是正常的，按「進階」→「前往…」→ 允許。</span></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="ya-x">關閉</button></div>`, true);
  const again = () => ytAuthDialog().then(render);
  $('#ya-x').onclick = () => { closeModal(); render(); };
  $('#ya-client').onclick = async () => { try { const r = await call('pick_file', 'json'); if (!r.path) return; await call('yt_set_client', r.path); toast('已設定 client_secret.json', 'ok'); again(); } catch (e) { } };
  if ($('#ya-out')) $('#ya-out').onclick = async () => { try { await call('yt_logout'); again(); } catch (e) { } };
  $('#ya-in').onclick = async () => { toast('請在瀏覽器裡完成登入…'); try { const r = await call('yt_login'); toast(`已登入：${r.channel || 'YouTube'}`, 'ok'); again(); } catch (e) { } };
}

function pagePublish() {
  const p = S.proj, y = p.youtube;
  const n = y ? y.thumbs.length : 3;
  const gen = `<button type="button" class="btn ${y ? '' : 'primary'}" data-act="${y ? 'yt-gen' : 'yt-gen5'}" ${busy() ? 'disabled' : ''}>${y ? '重新產生首圖畫面' : '產生 3 張首圖'}</button>`;
  if (!y) return pageHead(6, '上架', '挑標題、確認說明欄與標籤，再選一張首圖。', gen) + `<div class="col">${publishPanel()}
    <div class="empty-card"><strong>還沒有首圖</strong><span class="muted">會生成 3 張首圖畫面（花 3 張圖的生圖費用），再從下面的大字選項挑一個放上去。</span>${gen}</div></div>`;
  const thumbs = y.thumbs.map(t => `<div class="yth ${t.chosen ? 'on' : ''}">
      ${t.img ? `<button type="button" class="im" style="background-image:url('${t.img}')" data-yt-thumb="${t.no}" aria-label="選擇首圖 ${t.no}"></button>` : `<div class="im"><span class="fail"><span>${esc(t.error || '生成失敗')}</span></span></div>`}
      <div class="row"><span class="badge ${t.chosen ? 'ok' : ''}">${t.chosen ? '已選擇' : '首圖 ' + t.no}</span><input type="text" class="inp grow" data-hook="${t.no}" value="${esc(t.hook)}" aria-label="首圖 ${t.no} 標語"></div></div>`).join('');
  return pageHead(6, '上架', `挑標題、確認說明欄與標籤，再點一張首圖（共 ${n} 張）。選好的首圖存成影片資料夾 youtube 裡的「首圖.jpg」。`,
      `<button type="button" class="btn ghost sm" data-act="open-yt">${ICON.folder}打開資料夾</button><button type="button" class="btn ghost sm" data-act="export">匯出到…</button>${gen}`) +
    `<div class="col">
      ${publishPanel()}
      <section class="panel"><div class="row"><h3>選一張首圖</h3><span class="muted sm">標語想自己換行就打「/」；改完在下面預覽，按「套用到所有首圖」（不花錢）</span></div>
        <div class="yths">${thumbs}</div></section>
      ${finalThumbPanel()}
      ${thumbStylePanel()}</div>`;
}

function curThumbNo() {
  const y = S.proj && S.proj.youtube; if (!y) return 1;
  return S.thumbNo || ((y.thumbs.find(x => x.chosen) || y.thumbs.find(x => x.img) || {}).no || 1);
}

function styleFor(no) {
  const y = S.proj && S.proj.youtube, th = y && y.thumbs.find(x => x.no === no);
  return { ...(S.thumbBase || {}), ...((th && th.style) || {}) };
}

function finalThumbPanel() {
  const y = S.proj.youtube;
  if (!y || !y.final) return '';
  const ch = y.thumbs.find(t => t.chosen), conf = y.confirmed;
  const dirty = S.thumbDirty && ch && curThumbNo() === ch.no;
  return `<section class="panel"><div class="row"><h3>最終首圖${ch ? `（首圖 ${ch.no}）` : ''}</h3><span class="grow"></span>
      ${dirty ? '<span class="badge">有修改還沒套用</span>' : conf ? `<span class="badge ok">已確認 ${esc(conf.time)}</span>` : '<span class="muted sm">還沒確認</span>'}</div>
    <div class="finalthumb"><img src="${y.final}?t=${Date.now()}" alt="最終首圖"></div>
    <div class="row" style="justify-content:flex-end;flex-wrap:wrap">
      <button type="button" class="btn ghost sm" data-act="thumb-loc">${ICON.folder}開啟檔案位置</button>
      <button type="button" class="btn" data-act="thumb-saveas">另存首圖…</button>
      <button type="button" class="btn primary" data-act="thumb-confirm" ${dirty ? 'disabled' : ''}>${ICON.check}確認這張首圖</button></div>
    <span class="help">這就是影片資料夾 youtube 裡的「首圖.jpg」，上傳 YouTube 會用這張。點上面另一張就會換成那張。</span></section>`;
}

function hookOptions() {
  const hs = (S.proj.publish && S.proj.publish.hooks) || [];
  if (!hs.length) return '';
  const y = S.proj.youtube, pk = S.proj.publish.hook_pick;
  const cur = y ? (y.thumbs.find(t => t.chosen) || {}).hook : (pk != null ? hs[pk] : null);
  return `<div class="row" style="margin-top:12px"><h3 style="margin:0">圖上的字（${hs.length} 個選項）</h3><span class="muted sm">${y ? '點一個，換到「已選擇」的那張首圖上（不花錢）' : '先點一個，產生首圖時 3 張都會用這句；沒選就依序用前 3 個'}</span></div>
    <div class="hookopts">${hs.map((h, i) => `<button type="button" class="opt ${h === cur ? 'on' : ''}" data-hookopt="${i}"><span class="badge">${i + 1}</span><span>${esc(h)}</span></button>`).join('')}</div>`;
}

async function applyHook(i) {
  const y = S.proj.youtube, h = S.proj.publish.hooks[i];
  try { await call('publish_pick_hook', S.proj.name, i); } catch (e) { return; }
  if (!y) { await refreshProject(); toast(`產生首圖時會用「${h.replace(/\//g, ' ')}」`, 'ok'); return render(); }
  const ch = y.thumbs.find(t => t.chosen) || y.thumbs.find(t => t.img);
  if (!ch) return toast('先選一張首圖', 'err');
  const hooks = y.thumbs.map(t => { if (t.no === ch.no) return h; const el = document.querySelector(`[data-hook="${t.no}"]`); return el ? el.value : t.hook; });
  try {
    const r = await call('youtube_relayout', S.proj.name, hooks, $('#yt-label') ? $('#yt-label').value : y.label);
    await refreshProject(); toast(`已換上「${h.replace(/\//g, ' ')}」` + (r.missing ? `（手寫字體沒有這些字，已用正黑體補：${r.missing}）` : ''), 'ok'); render();
  } catch (e) { }
}

async function deleteProject(name) {
  if (!(await confirmDialog(`確定要刪除「${name}」嗎？\n整個影片資料夾（音檔、字幕、圖片、影片）會移到資源回收筒，需要時可以從回收筒還原。`))) return;
  let r; try { r = await call('delete_project', name); } catch (e) { return; }
  toast(`已刪除「${name}」（移到${r.where === '資源回收筒' || r.where === '垃圾桶' ? r.where : '：' + r.where}）`, 'ok');
  if (S.view === 'project') return go('home');
  await refreshProjects(); render();
}

async function publishSave() {
  try {
    await call('publish_save', S.proj.name, $('#pub-title').value, $('#pub-desc').value, $('#pub-tags').value);
    await refreshProject(); toast('已確認上架資料', 'ok'); render();
  } catch (e) { }
}

/* ① 旁白：貼稿配音的影片（還沒有音檔） */
function dubPanel(d) {
  const run = running('dub');
  const chap = d.chapters.length ? `<ol class="sm" style="margin:6px 0 0 18px">${d.chapters.map(c => `<li>${esc(c)}</li>`).join('')}</ol>` : '<span class="muted sm">（稿件沒有【】章節標題）</span>';
  return `<section class="panel"><div class="row"><h3>AI 配音</h3><span class="grow"></span>
      ${run ? '<span class="badge">配音中</span>' : d.pending ? '<span class="badge">Kaggle 上有未取回的配音</span>' : ''}</div>
    <p class="muted" style="margin:0">稿件 ${d.chars} 字，預計 Kaggle 約 ${d.minutes} 分鐘。【】標題不念，只記成章節：</p>${chap}
    <div class="row" style="margin-top:10px"><button type="button" class="btn primary" data-act="dub-run" ${busy() ? 'disabled' : ''}>${d.pending ? '取回配音結果' : '開始 AI 配音'}</button>
      <button type="button" class="btn ghost sm" data-act="import-audio">改用自己的音檔</button></div>
    <span class="help">完成後會自動匯入音檔與字幕、切分場景，寫好 6 個標題、6 組首圖大字、說明欄、標籤並產生 3 張首圖，然後跳到「⑥ 上架」讓你審核。</span></section>`;
}

/* 貼稿配音：先確認設定，再開新影片視窗 */
async function dubStart() {
  let t; try { t = await call('tts_status'); } catch (e) { return; }
  if (!t.ready) { toast('先設定 Kaggle 金鑰與配音的參考音', 'err'); return ttsDialog(true); }
  return newVideoDialog(null, true);
}

/* 設定 → AI 配音 */
async function ttsDialog(thenDub) {
  let t; try { t = await call('tts_status'); } catch (e) { return; }
  openModal(`<h3>AI 配音設定（Kaggle 免費 GPU）</h3>
    <div class="field"><span class="lab">1. Kaggle 帳號</span>
      <div class="row">${t.key_set ? `<span class="pill ok">${esc(t.kaggle_user)} · ${esc(t.key_mask)}</span>` : '<span class="pill">尚未設定</span>'}<span class="grow"></span>
        <button type="button" class="linkbtn" id="tt-url">取得 kaggle.json</button><button type="button" class="btn sm" id="tt-json">選擇 kaggle.json</button></div>
      <div class="row" style="margin-top:6px"><input type="text" id="tt-user" class="inp" style="width:150px" placeholder="Kaggle 使用者名稱" value="${esc(t.kaggle_user)}" aria-label="Kaggle 使用者名稱">
        <input type="password" id="tt-token" class="inp grow" placeholder="或貼上 API Token（KGAT_ 開頭）" aria-label="Kaggle API Token"><button type="button" class="btn sm" id="tt-tok">保存 Token</button></div>
      <span class="help">兩種都可以：Kaggle → 右上角頭像 → Settings → API Tokens，按「Generate New Token」複製貼到上面；或按「Create Legacy API Key」下載 kaggle.json 再選擇。金鑰會加密保存在這台電腦。<br>帳號需要先做手機驗證才能用 GPU；配音時 Kaggle 網頁上不要開著另一個 GPU 筆記本。</span></div>
    <div class="field"><span class="lab">2. 聲音（參考音）</span>
      <div class="row">${t.ref_audio ? `<span class="pill ok">${esc(t.ref_audio)}</span>` : '<span class="pill">尚未選擇</span>'}<span class="grow"></span><button type="button" class="btn sm" id="tt-voice">選擇參考音</button></div>
      <label for="tt-text" class="sm">參考音裡念的文字（要一字不差）</label>
      <textarea id="tt-text" rows="3">${esc(t.ref_text)}</textarea>
      <span class="help">每一篇都會複製這段參考音的聲音，所以聲音固定。參考音 5～15 秒、清楚沒有背景音最好。</span></div>
    <div class="row" style="gap:14px;align-items:flex-start">
      <div class="field" style="margin:0;width:150px"><label for="tt-speed">語速（倍）</label><input type="number" id="tt-speed" step="0.05" min="0.7" max="1.6" value="${t.speed}"></div>
      <div class="field grow" style="margin:0"><label for="tt-fix">讀音修正（每行「原字=念法」，只影響配音、不影響字幕）</label><textarea id="tt-fix" rows="4">${esc(t.reading_fix)}</textarea></div></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="tt-x">關閉</button><button type="button" class="btn primary" id="tt-save">儲存</button></div>`, true);
  const reopen = async () => { await ttsDialog(thenDub); };
  $('#tt-x').onclick = closeModal;
  $('#tt-url').onclick = () => call('open_url', 'https://www.kaggle.com/settings');
  $('#tt-json').onclick = async () => { try { const r = await call('pick_file', 'json'); if (!r.path) return; await call('tts_set_kaggle', r.path); toast('已保存 Kaggle 金鑰', 'ok'); reopen(); } catch (e) { } };
  $('#tt-tok').onclick = async () => { try { await call('tts_set_token', $('#tt-user').value, $('#tt-token').value); toast('已保存 Kaggle 金鑰', 'ok'); reopen(); } catch (e) { } };
  $('#tt-voice').onclick = async () => { try { const r = await call('pick_file', 'audio'); if (!r.path) return; await call('tts_set_voice', r.path, $('#tt-text').value); toast('已設定參考音', 'ok'); reopen(); } catch (e) { } };
  $('#tt-save').onclick = async () => {
    try {
      const r = await call('tts_save', { ref_text: $('#tt-text').value.trim(), speed: Number($('#tt-speed').value) || 1.2, reading_fix: $('#tt-fix').value });
      toast('已儲存 AI 配音設定', 'ok');
      if (thenDub && r.ready) return newVideoDialog(null, true);
      closeModal();
    } catch (e) { }
  };
}

/* ---------- 事件 ---------- */
function bind() {
  const app = $('#app');
  app.onclick = onClick;
  app.oninput = onInput;
  app.onchange = onChange;
  app.addEventListener('focusout', onBlur, true);
}

async function onClick(e) {
  const b = e.target.closest('button, [data-open], [data-del-style], [data-zoom]');
  if (!b) { if (S.menu && !e.target.closest('.menu')) { S.menu = false; render(); } return; }
  const d = b.dataset;
  if (S.menu && !b.closest('.menu-pop') && d.act !== 'menu') S.menu = false;
  try {
    if (d.delStyle) { e.stopPropagation(); if (await confirmDialog('確定刪除這個自訂風格？')) { await call('delete_style', d.delStyle); await refreshState(); render(); } return; }
    if (d.zoom && b.tagName !== 'BUTTON') return zoom(d.zoom);
    if (d.open) return go('project', d.open);
    if (d.step) return setStep(d.step);
    if (d.imgmode) { S.imgMode = d.imgmode; return render(); }
    if (d.todo != null) { S.boardTodo = d.todo === '1'; S.picked.clear(); return render(); }
    if (d.vtab) { S.vidTab = d.vtab; return render(); }
    if (d.sel != null) { S.sel = Number(d.sel); if (S.step === 'video' && $('#pvAud')) { const sc = S.proj.scenes[S.sel]; pvSeek(Number(sc.start || 0)); markStrip(); return; } return render(); }
    if (d.run === 'compose') return composeFlow();
    if (d.run) return startRun(d.run);
    if (d.url) return call('open_url', d.url);
    if (d.style) { await call('save_settings', 'style', { preset: d.style, custom_prompt: '', custom_negative: '' }); await refreshState(); if (S.proj) await refreshProject(); toast('已更換插畫風格'); return render(); }
    if (d.aspect) return saveAndRefresh('video', { aspect: d.aspect });
    if (d.res) return saveAndRefresh('video', { resolution: d.res });
    if (d.bulk) return saveAndRefresh('image', { bulk_mode: d.bulk });
    if (d.subpos) return saveAndRefresh('subtitle', { position: d.subpos });
    if (d.own) { const r = await call('pick_file', 'image'); if (r.path) await setOwn(d.own, r.path); return; }
    if (d.clearOwn) { await call('clear_own_image', S.proj.name, d.clearOwn); await refreshProject(); render(); return; }
    if (d.regenEdit) { await savePromptFromDom(d.regenEdit); return startRun('regen', { ids: [d.regenEdit] }); }
    if (d.fxmode) return saveFx('motion', { mode: d.fxmode });
    if (d.fxtrans) return saveFx('transition', { type: d.fxtrans });
    if (d.musAdd) { const r = await call('pick_files', 'audio'); if (r.paths.length) await addFiles(d.musAdd, r.paths); return; }
    if (d.musDel) { const [k, f] = d.musDel.split('|'); if (await confirmDialog(`確定移除「${f}」？`)) { await call('music_delete', k, f, S.proj && S.proj.name); S.music = null; await refreshProject(); render(); } return; }
    if (d.musUp || d.musDown) { const [k, i] = (d.musUp || d.musDown).split('|'), a = S.music[k].map(f => f.name), j = Number(i), to = d.musUp ? j - 1 : j + 1;
      [a[j], a[to]] = [a[to], a[j]]; await call('music_order', k, a, S.proj && S.proj.name); S.music = null; await refreshProject(); return render(); }
    if (d.useModel) { await call('use_model', d.useModel); await refreshState(); await refreshProject(); toast('已更換圖片模型，建議再生成一次樣張確認'); return render(); }
    if (d.delRef) { await call('delete_reference', d.delRef); await refreshState(); render(); return; }
    if (d.cuePlay != null) return playCue(Number(d.cuePlay));
    if (d.tpno) {
      if (S.thumbDirty && !(await confirmDialog('目前這張的文字樣式有修改還沒套用，切換後會放棄這些修改。確定嗎？'))) return;
      S.thumbNo = Number(d.tpno); S.thumb = styleFor(S.thumbNo); S.thumbDirty = false; render(); return thumbPreview(0); }
    if (d.del) return deleteProject(d.del);
    if (d.hookopt != null) return applyHook(Number(d.hookopt));
    if (d.pubTitle != null) { $('#pub-title').value = S.proj.publish.titles[Number(d.pubTitle)]; document.querySelectorAll('[data-pub-title]').forEach(x => x.classList.toggle('on', x === b)); return; }
    if (d.ytThumb) { await call('youtube_pick', S.proj.name, Number(d.ytThumb)); await refreshProject(); toast('已選擇首圖'); return render(); }
    if (d.copy != null) return copyText(d.copy);
    if (d.copyEl) return copyText($('#' + d.copyEl).value);
    switch (d.act) {
      case 'home': return go('home');
      case 'menu': S.menu = !S.menu; return render();
      case 'settings': return settingsDialog();
      case 'video-settings': return videoSettingsDialog();
      case 'new-project': { const r = await call('pick_file', 'audio'); if (r.path) await newVideoDialog(r.path); return; }
      case 'new-dub': return dubStart();
      case 'dub-run': return startRun('dub', { samples: false });
      case 'pub-gen': return startRun('publish');
      case 'pub-save': return publishSave();
      case 'pub-upload': return uploadNow();
      case 'del-project': S.menu = false; return deleteProject(S.proj.name);
      case 'pub-reject': return rejectNow();
      case 'yt-auth': return ytAuthDialog();
      case 'pub-copy-title': return copyText($('#pub-title').value);
      case 'pub-copy-desc': return copyText($('#pub-desc').value);
      case 'pub-copy-tags': return copyText($('#pub-tags').value);
      case 'yt-gen5': return startRun('youtube', { mode: 'all', variants: 3 });
      case 'import-audio': return importAudio();
      case 'import-srt': return importSrt();
      case 'style-from-image': { const r = await call('pick_file', 'image'); if (r.path) await styleFromImage(r.path); return; }
      case 'avoid': return customStyleDialog();
      case 'add-ref': { const r = await call('pick_files', 'image'); if (r.paths.length) await addFiles('reference', r.paths); return; }
      case 'pick-font': { const r = await call('pick_file', 'font'); if (r.path) await saveAndRefresh('subtitle', { font_path: r.path, font_name: '' }); return; }
      case 'sub-precise': return precisePreview();
      case 'open-shared-music': return call('open', 'shared_music');
      case 'open-project-music': return call('open', 'project_music', S.proj.name);
      case 'license': return licenseDialog();
      case 'open-video': return call('open', 'video', S.proj.name);
      case 'video-loc': return call('open', 'video_location', S.proj.name);
      case 'export': return call('export_outputs', S.proj.name).then(r => { if (r && !r.cancelled) toast(`已匯出 ${r.count} 個檔案到「${r.folder}」`); }).catch(() => {});
      case 'open-yt': return call('open', 'youtube', S.proj.name);
      case 'open-images': return call('open', 'images', S.proj.name);
      case 'folder': return call('open', 'project_folder', S.proj.name);
      case 'edit-scenes': return call('open', 'scenes_txt', S.proj.name);
      case 'open-story': return call('open', 'story_txt', S.proj.name);
      case 'sync-txt': return startRun('sync_txt');
      case 'restore': return restoreDialog();
      case 'logs': return call('open', 'logs');
      case 'pick-all': { if (S.picked.size === S.proj.scenes.length) S.picked.clear(); else S.proj.scenes.filter(x => !x.own).forEach(x => S.picked.add(x.id)); return render(); }
      case 'pick-bad': { S.picked = new Set(S.proj.scenes.filter(x => !x.own && ['失敗', '需重生', ''].includes(x.status) && x.prompt).map(x => x.id)); return render(); }
      case 'regen-picked': return startRun('regen', { ids: [...S.picked] });
      case 'describe-all': if (await confirmDialog('全部重新撰寫會覆蓋你改過的描述，確定嗎？')) startRun('describe', { overwrite: true }); return;
      case 'rescene': return sceneLenDialog(true);
      case 'split': return sceneLenDialog(false);
      case 'regen-story': if (await confirmDialog('重新產生會覆蓋目前的內容設定（舊版會保存在 history），確定嗎？')) startRun('story'); return;
      case 'save-story': return saveStory();
      case 'add-char': { readStoryDom(); S.story.characters.push({ name: '', description: '' }); return render(); }
      case 'retry-style': { const side = $('.rcol.left'); if (side) side.scrollTop = 0;
        return startRunConfirm('samples', '要用目前左邊選的風格與模型重新生成樣張嗎？（想換風格，請先在左邊點選再按這裡）'); }
      case 'own-multi': { const r = await call('pick_files', 'image'); if (r.paths.length) await ownMulti(r.paths, [...S.picked]); return; }
      case 'show-stale': { S.step = 'images'; S.imgMode = 'board'; S.boardTodo = true; return render(); }
      case 'keep-stale': { const r = await call('keep_images', S.proj.name, S.proj.status.stale); await refreshProject(); toast(`已保留 ${r.kept} 張舊圖`, 'ok'); return render(); }
      case 'regen-stale': return startRun('regen', { ids: S.proj.status.stale });
      case 'pv-play': return pvToggle();
      case 'pv-full': return pvFull();
      case 'sub-default': { await call('save_settings', 'subtitle', S.st.subtitle, 'default'); return toast('已儲存為預設字幕樣式：之後的新影片都用這組設定', 'ok'); }
      case 'pv-scene': { const sc = S.proj.scenes[S.sel]; if (sc) pvSeek(Number(sc.start || 0)); return; }
      case 'save-gloss': { await call('save_glossary', $('#gloss').value); S.glossary = $('#gloss').value; return toast('已儲存對照表', 'ok'); }
      case 'cue-replace': return cueReplace();
      case 'cue-save': { await call('save_cues', S.proj.name, S.cuesEdit); S.cues = S.cuesEdit.map(q => ({ ...q })); S.cuesDirty = false; toast('已儲存字幕', 'ok'); return render(); }
      case 'yt-gen': return ytGenerate();
      case 'tp-default': { await call('save_settings', 'thumbnail', S.thumb, 'default'); await call('save_settings', 'thumbnail', S.thumb);
        S.thumbBase = { ...S.thumb }; return toast('已儲存為預設樣式：之後新影片的首圖都用這組設定（圖沒有改動）', 'ok'); }
      case 'tp-one': { const no = curThumbNo(), el = document.querySelector(`[data-hook="${no}"]`);
        b.disabled = true; const r = await call('youtube_apply_one', S.proj.name, no, el ? el.value : '', $('#yt-label').value, S.thumb);
        S.thumbDirty = false; S.thumbLabel = null; await refreshProject();
        toast(`已套用到首圖 ${no}` + (r.missing ? `（手寫字體沒有這些字，已用正黑體補：${r.missing}）` : ''), 'ok'); render(); return thumbPreview(0); }
      case 'yt-relayout': { if (S.thumb) { await call('save_settings', 'thumbnail', S.thumb); S.thumbBase = { ...S.thumb }; } S.thumbDirty = false; S.thumbLabel = null;
        const hooks = S.proj.youtube.thumbs.map(t => { const el = document.querySelector(`[data-hook="${t.no}"]`); return el ? el.value : t.hook; });
        b.disabled = true; const r = await call('youtube_relayout', S.proj.name, hooks, $('#yt-label').value, S.thumb); await refreshProject();
        toast('已套用到所有首圖' + (r.missing ? `（手寫字體沒有這些字，已用正黑體補：${r.missing}）` : ''), 'ok'); render(); return thumbPreview(0); }
      case 'thumb-confirm': { await call('youtube_confirm', S.proj.name); await refreshProject(); toast('已確認首圖', 'ok'); return render(); }
      case 'thumb-saveas': { const r = await call('youtube_save_as', S.proj.name); if (r.path) toast('已另存：' + r.path, 'ok'); return; }
      case 'thumb-loc': return call('open', 'thumb_location', S.proj.name);
    }
  } catch (err) { /* 已顯示錯誤提示 */ }
}

function onInput(e) {
  const el = e.target;
  if (el.type === 'range' && el.id) {
    const v = document.querySelector(`[data-val-for="${el.id}"]`);
    if (v) v.textContent = el.value;
    const sy = $('.suby');
    if (sy && el.dataset.sub === 'size') sy.style.setProperty('--sz', el.value);
    if (sy && el.dataset.sub === 'outline_width') sy.style.setProperty('--ow', el.value);
  }
  if (el.dataset.cue != null) { S.cuesEdit[Number(el.dataset.cue)].text = el.value; if (!S.cuesDirty) { S.cuesDirty = true; const b = $('#cue-save'); if (b) b.disabled = false; } }
  if (el.dataset.tp && el.type === 'range') { S.thumb[el.dataset.tp] = Number(el.value); S.thumbDirty = true; thumbPreview(); }
  if (el.dataset.tplabel || el.dataset.hook) { if (el.dataset.tplabel) S.thumbLabel = el.value; thumbPreview(400); }
  if (el.id === 'fxs') { const l = $('#fxs-lab'); if (l) l.textContent = el.value < 0.8 ? '慢' : el.value > 1.3 ? '快' : '中'; }
  if (el.id === 'cue-find') { S.cueFind = el.value; clearTimeout(S._ft); S._ft = setTimeout(render, 250); }
}

async function onChange(e) {
  const el = e.target, d = el.dataset;
  if (d.cue != null || d.prompt || el.id === 'cue-find' || el.id === 'cue-rep') return;
  const val = el.type === 'checkbox' ? el.checked : d.color ? rgb(el.value) : d.num ? Number(el.value) : el.value;
  try {
    if (d.pick) { el.checked ? S.picked.add(d.pick) : S.picked.delete(d.pick); return render(); }
    if (d.font) { const f = (S.fonts || []).find(x => x.path === val); return saveAndRefresh('subtitle', { font_path: val, font_name: f ? f.family : '' }); }
    if (d.fxpick) { const set = new Set(S.st.video.motion.pick || []); el.checked ? set.add(d.fxpick) : set.delete(d.fxpick);
      if (!set.size) { el.checked = true; return toast('至少要勾一種方向', 'err'); } return saveFx('motion', { pick: S.st.video.motions.map(m => m.id).filter(x => set.has(x)) }); }
    if (d.fxmix) { const set = new Set(S.st.video.transition.mix || []); el.checked ? set.add(d.fxmix) : set.delete(d.fxmix);
      if (!set.size) { el.checked = true; return toast('至少要勾一種轉場', 'err'); } return saveFx('transition', { mix: S.st.video.transitions.map(m => m.id).filter(x => set.has(x)) }); }
    if (d.fxspeed) return saveFx('motion', { speed: Number(el.value) });
    if (d.fxsec) return saveFx('transition', { sec: Number(el.value) });
    if (d.scenefx) { const [k, id] = d.scenefx.split('|'); await call('set_scene_fx', S.proj.name, [id], k === 'motion' ? el.value : null, k === 'transition' ? el.value : null); await refreshProject(); return render(); }
    if (d.bulkfx) { if (el.value === '__') return; const ids = [...S.picked]; await call('set_scene_fx', S.proj.name, ids, d.bulkfx === 'motion' ? el.value : null, d.bulkfx === 'transition' ? el.value : null);
      await refreshProject(); toast(`已套用到 ${ids.length} 個場景`, 'ok'); return render(); }
    if (d.tp) { S.thumb[d.tp] = val; S.thumbDirty = true; if (el.tagName === 'SELECT' || el.type === 'checkbox') render(); return thumbPreview(); }
    if (d.tpauto) { S.thumb[d.tpauto] = el.checked ? 0 : (d.tpauto === 'text_size' ? 140 : 56); S.thumbDirty = true; render(); return thumbPreview(); }
    if (d.prep) { await call('save_settings', 'audio_prep', { [d.prep]: val }); await refreshState(); return render(); }
    if (d.sub) return saveAndRefresh('subtitle', { [d.sub]: val });
    if (d.music) return saveAndRefresh('music', { [d.music]: val });
    if (d.video) return saveAndRefresh('video', { [d.video]: val });
    if (d.image) return saveAndRefresh('image', { [d.image]: val });
    if (d.model === 'image') return saveAndRefresh('image', { model: val });
    if (d.model === 'resolution') return saveAndRefresh('image', { resolution: val });
  } catch (err) { }
}

async function onBlur(e) {   // 畫面描述：離開欄位就自動儲存
  const el = e.target;
  if (!el.dataset || !el.dataset.prompt) return;
  const sc = S.proj && S.proj.scenes.find(x => x.id === el.dataset.prompt);
  if (!sc || sc.prompt === el.value) return;
  try { await call('save_prompt', S.proj.name, sc.id, el.value); sc.prompt = el.value; toast(`已儲存 ${sc.id} 的描述`); } catch (err) { }
}

async function savePromptFromDom(id) {
  const ta = document.querySelector(`textarea[data-prompt="${CSS.escape(id)}"]`), sc = S.proj.scenes.find(x => x.id === id);
  if (ta && sc && ta.value !== sc.prompt) { await call('save_prompt', S.proj.name, id, ta.value); sc.prompt = ta.value; }
}

async function saveAndRefresh(section, values) {
  await call('save_settings', section, values);
  await refreshState();
  if (S.proj) await refreshProject(); else await refreshEstimate();
  render();
}

function playCue(i) {
  const aud = $('#aud'), q = S.cuesEdit[i];
  if (!aud || !q) return;
  aud.currentTime = q.start; aud.play();
  aud.ontimeupdate = () => { if (aud.currentTime >= q.end) { aud.pause(); aud.ontimeupdate = null; } };
}

function cueReplace() {
  const f = $('#cue-find').value, r = $('#cue-rep').value;
  if (!f) return toast('請先在「搜尋」輸入要取代的字', 'err');
  let n = 0;
  S.cuesEdit.forEach(q => { if (q.text.includes(f)) { n += q.text.split(f).length - 1; q.text = q.text.split(f).join(r); } });
  if (n) { S.cuesDirty = true; S.cueFind = r; }
  toast(n ? `已取代 ${n} 處，記得按「儲存修改」` : '找不到要取代的字', n ? 'ok' : 'err'); render();
}

function readStoryDom() {
  const st = S.story; if (!st || !$('#story')) return;
  st.summary = $('#st-sum').value;
  st.characters.forEach((c, i) => { c.name = $(`[data-ch-name="${i}"]`).value; c.description = $(`[data-ch-desc="${i}"]`).value; });
  st.acts.forEach((a, i) => { a.title = $(`[data-act-title="${i}"]`).value; a.range = $(`[data-act-range="${i}"]`).value;
    a.setting = $(`[data-act-setting="${i}"]`).value; a.palette = $(`[data-act-palette="${i}"]`).value; });
}

async function saveStory() {
  readStoryDom();
  await call('save_story', S.proj.name, S.story);
  S.story = (await call('story', S.proj.name)).story; await refreshProject(); toast('已儲存內容設定', 'ok'); render();
}

async function copyText(t) {
  try { await navigator.clipboard.writeText(t); }
  catch (e) { const ta = document.createElement('textarea'); ta.value = t; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); }
  toast('已複製', 'ok');
}

function zoom(url) {
  openModal(`<img src="${url}" alt="" style="width:100%;border-radius:10px"><div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="z-x">關閉</button></div>`, true);
  $('#z-x').onclick = closeModal;
}

/* ---------- 拖曳上傳 ---------- */
document.addEventListener('dragover', e => {
  e.preventDefault();
  const z = e.target.closest && e.target.closest('[data-drop]');
  document.querySelectorAll('.drop-over').forEach(x => { if (x !== z) x.classList.remove('drop-over'); });
  if (z) z.classList.add('drop-over');
});
document.addEventListener('dragleave', e => { if (!e.relatedTarget) document.querySelectorAll('.drop-over').forEach(x => x.classList.remove('drop-over')); });
document.addEventListener('drop', e => {
  e.preventDefault();
  const z = e.target.closest && e.target.closest('[data-drop]');
  S.dropZone = z ? z.dataset.drop : null;
  document.querySelectorAll('.drop-over').forEach(x => x.classList.remove('drop-over'));
});

window.onFilesDropped = async paths => {
  const zone = S.dropZone || ''; S.dropZone = null;
  const first = paths[0], x = ext(first);
  try {
    if (S.view === 'home' && zone !== 'styleimg' && AUDIO.includes(x)) return newVideoDialog(first);
    if (zone === 'newsrt') { if (x === '.srt') { S._newSrt = first; const el = $('#nv-srt-name'); if (el) el.textContent = first.split(/[\\/]/).pop(); const r = $('#nv-src-srt'); if (r) r.checked = true; } return; }
    if (zone === 'styleimg') return IMAGES.includes(x) ? styleFromImage(first) : toast('請拖曳圖片檔', 'err');
    if (zone === 'reference') return addFiles('reference', paths);
    if (zone === 'shared_music' || zone === 'project_music') return addFiles(zone, paths);
    if (zone === 'font' || FONTS.includes(x)) return FONTS.includes(x) ? saveAndRefresh('subtitle', { font_path: first, font_name: '' }).then(() => toast('已套用字型')) : toast('請拖曳 .ttf／.otf 字型檔', 'err');
    if (zone.startsWith('own:') && IMAGES.includes(x)) return paths.length > 1 ? ownMulti(paths, [zone.slice(4)]) : setOwn(zone.slice(4), first);
    if (S.view === 'project') {
      if (AUDIO.includes(x)) return importAudio(first);
      if (x === '.srt') return importSrt(first);
      if (IMAGES.includes(x)) return toast('請把圖片拖到要更換的場景上', 'err');
    }
    toast('這裡不能放這種檔案', 'err');
  } catch (err) { }
};

async function addFiles(kind, paths) {
  if (kind.endsWith('music')) S.music = null;
  const r = await call('add_files', kind, paths, S.proj ? S.proj.name : null);
  await refreshState(); if (S.proj) await refreshProject(); render();
  toast(r.added ? `已加入 ${r.added} 個檔案${r.skipped ? `（${r.skipped} 個格式不符，已略過）` : ''}` : '格式不符，沒有加入任何檔案', r.added ? 'ok' : 'err');
}

async function saveFx(key, values) {
  await call('save_settings', 'video', { [key]: values });
  await refreshState(); await refreshProject(); render();
}

async function ownMulti(paths, startIds) {
  const r = await call('plan_own_images', S.proj.name, paths, startIds && startIds.length ? startIds : null);
  if (!r.plan.length) return toast('沒有可以放的圖片（請用 PNG、JPG、WEBP）', 'err');
  const byId = Object.fromEntries(S.proj.scenes.map(x => [x.id, x]));
  openModal(`<h3>放入 ${r.plan.length} 張我的圖</h3>
    <p class="help" style="margin:0">檔名有場景編號（例如 SC012）的放到該場景；其餘依檔名順序${startIds && startIds.length ? `從 ${esc(startIds[0])} ` : '從第一個場景'}開始往後放。確認對應正確再套用。</p>
    <div class="plan">${r.plan.map(p => `<div class="prow"><span class="grow">${esc(p.file)}</span><span class="muted sm">${p.by === '檔名' ? '依檔名' : '依順序'}</span><span>→</span>
      <strong>${esc(p.scene)}</strong>${byId[p.scene] && (byId[p.scene].img) ? '<span class="badge">會取代現有的圖</span>' : ''}</div>`).join('')}</div>
    ${r.unused.length ? `<p class="help warnline" style="margin:0">場景不夠，這些圖沒有放：${esc(r.unused.join('、'))}</p>` : ''}
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="om-x">取消</button><button type="button" class="btn primary" id="om-ok">套用</button></div>`, true);
  $('#om-x').onclick = closeModal;
  $('#om-ok').onclick = async () => { const res = await call('set_own_images', S.proj.name, r.plan); closeModal(); await refreshProject(); toast(`已放入 ${res.count} 張你的圖`, 'ok'); render(); };
}

async function composeFlow() {
  let r; try { r = await call('compose_check', S.proj.name); } catch (e) { return; }
  const other = r.problems.filter(p => !/個場景沒有圖片/.test(p));
  if (!r.problems.length) return startRun('compose');
  const missing = r.missing || [];
  openModal(`<h3>合成前還有要處理的地方</h3>
    ${missing.length ? `<div class="issue"><div class="grow"><strong>${missing.length} 個場景沒有圖片</strong><p class="muted sm" style="margin:4px 0 0">${esc(missing.slice(0, 15).join('、'))}${missing.length > 15 ? ' …' : ''}</p></div>
      <button type="button" class="btn sm" id="ci-img">去補圖</button></div>` : ''}
    ${other.map(p => `<div class="issue"><div class="grow"><strong>${esc(p)}</strong></div>
      ${/字幕/.test(p) ? '<button type="button" class="btn sm" data-ci-step="subs">去處理</button>' : /音檔/.test(p) ? '<button type="button" class="btn sm" data-ci-step="voice">去處理</button>'
        : /^SC\d+：/.test(p) ? '<button type="button" class="btn sm" data-ci-edit="1">打開場景清單修改時間</button>' : ''}</div>`).join('')}
    ${other.some(p => /^SC\d+：/.test(p)) ? '<p class="help" style="margin:0">場景時間的問題：在 scenes.txt 改好存檔後，回來按右上角 ⋯ →「讀取 scenes.txt 的修改」。</p>' : ''}
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="ci-x">關閉</button>
      ${missing.length && !other.length ? '<button type="button" class="btn primary" id="ci-go">用前一張圖代替，照樣合成</button>' : ''}</div>`, true);
  $('#ci-x').onclick = closeModal;
  if ($('#ci-img')) $('#ci-img').onclick = () => { closeModal(); S.step = 'images'; S.imgMode = 'board'; S.boardTodo = true; render(); };
  if ($('#ci-go')) $('#ci-go').onclick = () => { closeModal(); startRun('compose', { allow_missing: true }); };
  document.querySelectorAll('[data-ci-step]').forEach(b => b.onclick = () => { closeModal(); setStep(b.dataset.ciStep); });
  document.querySelectorAll('[data-ci-edit]').forEach(b => b.onclick = () => call('open', 'scenes_txt', S.proj.name));
}

function sceneLenDialog(again) {
  const t = (S.st.scenes_cfg || {}).target_sec || 15, dur = S.proj.status.duration || 0;
  const opts = [8, 12, 15, 20, 30, 45, 60];
  openModal(`<h3>${again ? '重新切分場景' : '切分場景'}</h3>
    ${again ? '<p class="help warnline" style="margin:0">重新切分會產生新的場景編號，已寫好的描述與圖片會對不上（舊版本會保存在 history），通常要重寫描述、重生圖片。</p>' : ''}
    <div class="field" style="margin:0"><span class="lab">每張圖大約顯示幾秒</span><div class="seg wrap" id="sl-seg">${opts.map(o => `<button type="button" class="${o === t ? 'on' : ''}" data-sl="${o}">${o} 秒</button>`).join('')}</div>
      <span class="help">實際長度會依句子與停頓微調（約 ±35%）。說故事、助眠常用 15 秒左右，Podcast 30～60 秒；秒數越短，圖越多、費用越高。</span></div>
    <p id="sl-est" class="muted" style="margin:0"></p>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="sl-x">取消</button><button type="button" class="btn primary" id="sl-ok">${again ? '確定重新切分' : '開始切分'}</button></div>`);
  let v = t;
  const est = () => { $('#sl-est').textContent = dur ? `旁白 ${fmt(dur)}，大約會切成 ${Math.max(1, Math.round(dur / v))} 個場景（${Math.max(1, Math.round(dur / v))} 張圖）。` : ''; };
  est();
  $('#sl-seg').onclick = ev => { const b = ev.target.closest('[data-sl]'); if (!b) return; v = Number(b.dataset.sl); document.querySelectorAll('[data-sl]').forEach(x => x.classList.toggle('on', x === b)); est(); };
  $('#sl-x').onclick = closeModal;
  $('#sl-ok').onclick = async () => { try { await call('save_settings', 'scenes', { target_sec: v }); } catch (e) { return; } closeModal(); await refreshState(); startRun('scenes', again ? { force: true } : {}); };
}

async function setOwn(id, path) {
  await call('set_own_image', S.proj.name, id, path);
  await refreshProject(); render(); toast(`${id} 已換成你的圖片`, 'ok');
}

/* ---------- 背景工作 ---------- */
async function startRunConfirm(step, q, args) { if (await confirmDialog(q)) return startRun(step, args); }

async function startRun(step, args) {
  const g = (S.st.providers || []).find(p => p.id === 'gemini');
  if (!(g && g.key_set) && ['describe', 'story', 'youtube', 'auto', 'dub', 'publish'].includes(step)) {
    toast('這一步需要 Gemini API 金鑰，請先到「設定」貼上。', 'err'); return settingsDialog();
  }
  if (['samples', 'compare', 'bulk', 'regen', 'approve_bulk'].includes(step) && S.est && S.est.key_set === false) {
    toast('目前選的圖片模型還沒有設定金鑰，請先到「設定」貼上。', 'err'); return settingsDialog();
  }
  if (step === 'transcribe' && S.proj.status.srt && !(await confirmDialog('已經有字幕，重新辨識會取代目前的字幕（舊版本會保存在 history）。確定嗎？'))) return;
  await call('run', step, S.proj.name, args || {});
  S.jobSince = 0; S.jobRev = -1; S.lastPrompt = 0; S.logLines = []; S.logFrom = 0; S.job = { step, done: false, label: '' };
  $('#job-log').textContent = '';
  startPolling(); render();
}

async function importAudio(path) {
  if (!path) { const r = await call('pick_file', 'audio'); if (!r.path) return; path = r.path; }
  if (S.proj.status.audio && !(await confirmDialog('更換旁白後，需要重新產生字幕與場景（舊檔會保存在 history）。確定嗎？'))) return;
  await call('import_audio', S.proj.name, path);
  await refreshProject(true); toast('已匯入旁白', 'ok'); render(); loadStepData();
}

async function importSrt(path) {
  if (!path) { const r = await call('pick_file', 'srt'); if (!r.path) return; path = r.path; }
  return startRun('import_srt', { path });
}

async function ytGenerate() {
  if (!S.proj.youtube) return startRun('youtube', { mode: 'all' });
  const n = S.proj.youtube.thumbs.length || 3;
  if (await confirmDialog(`重新產生會重新構思並生成 ${n} 張首圖畫面（花 ${n} 張圖的生圖費用），目前的首圖會被取代。確定嗎？`)) startRun('youtube', { mode: 'all', variants: n });
}

function syncDrawer() {
  const d = $('#drawer');
  document.documentElement.style.setProperty('--drawer-h', (d.classList.contains('hidden') ? 0 : d.offsetHeight) + 'px');
  sizeOverlay();
}

function startPolling() {
  $('#drawer').classList.remove('hidden', 'small'); $('#job-toggle').textContent = '收合'; syncDrawer();
  clearInterval(S.poll);
  S.poll = setInterval(pollJob, 400);
  pollJob();
}

async function pollJob() {
  let j;
  try { j = await window.pywebview.api.job(S.jobSince, S.jobRev); } catch (e) { return; }
  if (!j || !j.id) return;
  const wasRunning = !S.job || !S.job.done;
  S.job = j;
  $('#job-label').textContent = j.label;
  $('#job-time').textContent = j.done ? '' : `${Math.floor(j.elapsed / 60)} 分 ${j.elapsed % 60} 秒`;
  $('#job-cancel').style.display = j.done ? 'none' : '';
  $('#job-spin').className = 'spin' + (j.done ? (j.error ? ' err' : ' stop') : '');
  const log = $('#job-log');
  const atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 30;
  if (j.lines && j.lines.length) {
    const start = j.from - S.logFrom;
    if (start < 0) { S.logLines = j.lines.slice(); S.logFrom = j.from; }
    else S.logLines = S.logLines.slice(0, start).concat(j.lines);
    if (S.logLines.length > 3000) { const cut = S.logLines.length - 3000; S.logLines.splice(0, cut); S.logFrom += cut; }
  }
  S.jobSince = j.next; S.jobRev = j.rev;
  log.textContent = S.logLines.join('\n') + (j.tail ? '\n' + j.tail : '');
  if (atBottom) log.scrollTop = log.scrollHeight;
  if (j.prompt && j.prompt.id !== S.lastPrompt) { S.lastPrompt = j.prompt.id; promptDialog(j.prompt); }
  // 生圖、寫描述進行中：每幾秒更新一次畫面，讓完成的圖片與描述陸續出現
  if (!j.done && S.proj && ['samples', 'regen', 'describe', 'bulk', 'approve_bulk', 'auto', 'dub'].includes(j.step) && Date.now() - (S._lastLive || 0) > 4000 && !$('#modal:not(.hidden)')) {
    S._lastLive = Date.now(); const active = document.activeElement;
    if (!(active && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT'))) { await refreshProject(); render(); }
  }
  if (j.done) {
    clearInterval(S.poll); S.poll = null;
    if (wasRunning) {
      if (j.error) toast(j.error, 'err'); else { toast(`「${j.label}」完成`, 'ok'); setTimeout(() => { const d = $('#drawer'); if (S.job && S.job.done && !d.classList.contains('hidden')) { d.classList.add('small'); $('#job-toggle').textContent = '展開'; syncDrawer(); } }, 4000); }
      closeModal();
      await refreshState();
      if (S.proj) {
        await refreshProject(true);
        if (!j.error && j.step === 'auto') S.step = 'images';
        if (!j.error && j.step === 'dub') S.step = 'publish';
        if (j.step === 'upload') S.ytAuth = undefined;
        if (!j.error && ['transcribe', 'import_srt'].includes(j.step)) S.step = 'subs';
      }
      if (S.view === 'home') await refreshProjects();
      render(); loadStepData();
    }
  }
}

$('#job-cancel').onclick = async () => { if (await confirmDialog('確定要取消目前的工作嗎？（已完成的部分會保留）')) call('cancel'); };
$('#job-close').onclick = () => { if (S.job && !S.job.done) { $('#drawer').classList.add('small'); $('#job-toggle').textContent = '展開'; } else $('#drawer').classList.add('hidden'); syncDrawer(); };
window.addEventListener('resize', () => syncDrawer && syncDrawer());
$('#job-toggle').onclick = () => {
  const d = $('#drawer');
  d.classList.toggle('small'); $('#job-toggle').textContent = d.classList.contains('small') ? '展開' : '收合';
  syncDrawer();
};

/* ---------- 新影片設定 ---------- */
async function newVideoDialog(audio, dub) {
  const d = await call('new_video_defaults', audio);
  if (dub) { d.content_type = 'knowledge'; d.name = d.name.replace(/_影片$/, '_AI配音'); }
  const st = S.st, m = d.money;
  S._newSrt = null;
  const provLabel = Object.fromEntries((st.providers || []).map(p => [p.id, p]));
  const groups = {};
  st.models.image.forEach(x => (groups[x.provider || 'gemini'] = groups[x.provider || 'gemini'] || []).push(x));
  const opts = Object.entries(groups).map(([pid, ms]) => `<optgroup label="${esc((provLabel[pid] || {}).label || pid)}${(provLabel[pid] || {}).key_set ? '' : '（尚未設定金鑰）'}">${ms.map(x =>
    `<option value="${esc(x.id)}" ${x.id === d.model ? 'selected' : ''}>${esc(x.label || x.id)}</option>`).join('')}</optgroup>`).join('');
  openModal(`<h3>新影片設定</h3>
    ${dub ? `<div class="field" style="margin:0"><label for="nv-script">稿件（單獨一行的【標題】不念，會變成章節）</label>
      <textarea id="nv-script" rows="9" placeholder="把整篇稿件貼在這裡"></textarea><span class="help" id="nv-outline">貼上稿件後會顯示字數、章節與預計時間。</span></div>`
      : `<p class="help" style="margin:0">${esc(audio.split(/[\\/]/).pop())}${d.duration ? ' · 長度 ' + fmt(d.duration) : ''}。這些設定只套用在這支影片，之後也可以按右上角「影片設定」修改。</p>`}
    <div class="field" style="margin:0"><label for="nv-name">影片名稱</label><input type="text" id="nv-name" value="${esc(d.name)}"></div>
    <div class="field" style="margin:0"><span class="lab">內容類型</span><div class="ctypes" id="nv-types">${d.content_types.map(t => `<button type="button" class="ctype ${t.id === d.content_type ? 'on' : ''}" data-nv-type="${esc(t.id)}">
      <strong>${esc(t.label)}</strong><span class="muted sm">${esc(t.desc)}</span></button>`).join('')}</div>
      <span class="help">決定 AI 怎麼寫畫面描述和首圖標語，也會帶入下面的建議設定。</span></div>
    <div class="row" style="gap:14px;align-items:flex-end">
      <div class="field grow" style="margin:0"><label for="nv-people">畫面裡的人物</label><select id="nv-people">${d.people_opts.map(o => `<option value="${esc(o.id)}">${esc(o.label)}</option>`).join('')}</select></div>
      <div class="field" style="margin:0;width:170px"><label for="nv-sec">每張圖大約幾秒</label><input type="number" id="nv-sec" min="3" max="120" step="1"></div></div>
    <div class="field" style="margin:0;${dub ? 'display:none' : ''}"><span class="lab">字幕來源</span>
      <div class="row"><label class="opt grow"><input type="radio" name="nv-src" value="asr" checked><span>語音辨識（自動產生）</span></label>
      <label class="opt grow" data-drop="newsrt"><input type="radio" name="nv-src" value="srt" id="nv-src-srt"><span>匯入 SRT：<span id="nv-srt-name" class="muted">拖曳或點這裡選擇</span></span></label></div></div>
    <div class="field" style="margin:0"><span class="lab">插畫風格</span><div class="mini-styles six" id="nv-styles">${st.styles.map(s => `<button type="button" class="style-card small ${s.id === d.style ? 'on' : ''}" data-nv-style="${esc(s.id)}">
      <span class="sthumb-img" style="${s.thumb ? `background-image:url('${s.thumb}')` : ''}"></span><span class="nm">${esc(s.name_zh)}</span></button>`).join('')}</div></div>
    <div class="row" style="gap:14px;align-items:flex-start">
      <div class="field grow" style="margin:0"><label for="nv-model">圖片模型</label><select id="nv-model">${opts}</select></div>
      <div class="field" style="margin:0;width:110px"><label for="nv-res">解析度</label><select id="nv-res"></select></div>
      <div class="field" style="margin:0;width:150px"><label for="nv-budget">預算上限（${esc(m.symbol)}）</label><input type="number" id="nv-budget" min="1" value="${Math.round(m.budget)}"></div></div>
    <div class="estimate" id="nv-est">預估中…</div>
    <div class="toggle" style="margin:0"><span>先生成樣張確認畫風</span><input type="checkbox" id="nv-samples" ${d.skip_samples ? '' : 'checked'} aria-label="先生成樣張"></div>
    <div class="toggle" style="margin:0"><span>字幕燒進影片</span><input type="checkbox" id="nv-burn" ${d.burn ? 'checked' : ''} aria-label="字幕燒進影片"></div>
    <label class="row sm"><input type="checkbox" id="nv-default"> 把這些設定存成之後新影片的預設值</label>
    ${dub ? `<div class="toggle" style="margin:0"><span>上架資料做完後，接著寫畫面描述、跑到樣張</span><input type="checkbox" id="nv-dub-samples" aria-label="接著跑到樣張"></div>
    <div class="row"><span class="help grow">按「開始 AI 配音」後會送到 Kaggle 配音，完成後自動匯入字幕、切場景，寫好 6 個標題、6 組首圖大字、說明欄（內文＋章節＋hashtag）、標籤和 3 張首圖，再跳到「⑥ 上架」讓你審核。可以先去忙別的。</span></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="nv-x">取消</button><button type="button" class="btn primary" id="nv-dub">開始 AI 配音</button></div>`
    : `<div class="row"><span class="help grow">「自動跑到樣張」會依序完成字幕、切分場景、畫面描述、樣張（沒超過預算就不再詢問），你可以先去忙別的。</span></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="nv-x">取消</button>
      <button type="button" class="btn" id="nv-go">開始</button><button type="button" class="btn primary" id="nv-auto">自動跑到樣張</button></div>`}`, true);
  let style = d.style, ctype = d.content_type;
  const applyType = () => { const t = d.content_types.find(x => x.id === ctype) || d.content_types[0], df = t.defaults;
    $('#nv-people').value = df.people; $('#nv-sec').value = df.target_sec; $('#nv-burn').checked = df.burn;
    document.querySelectorAll('[data-nv-type]').forEach(x => x.classList.toggle('on', x.dataset.nvType === ctype)); };
  applyType();
  $('#nv-types').onclick = ev => { const b = ev.target.closest('[data-nv-type]'); if (!b) return; ctype = b.dataset.nvType; applyType(); est(); };
  $('#nv-sec').oninput = () => { clearTimeout(S._be); S._be = setTimeout(est, 300); };
  const fillRes = () => { const mm = st.models.image.find(x => x.id === $('#nv-model').value) || {}; const cur = $('#nv-res').value || d.resolution;
    $('#nv-res').innerHTML = (mm.resolutions || ['1K']).map(r => `<option ${r === cur ? 'selected' : ''}>${r}</option>`).join(''); };
  const est = async () => {
    try { const r = await call('new_video_estimate', dub ? (S._dubSec || null) : d.duration, $('#nv-model').value, $('#nv-res').value, Number($('#nv-sec').value) || null);
      const b = Number($('#nv-budget').value) || 0, over = r.total != null && r.total > b;
      $('#nv-est').innerHTML = r.scenes ? `依旁白長度，約 <strong>${r.scenes}</strong> 個場景，圖片費用預估 <strong>${esc(r.text)}</strong>（含樣張與約三成重生）${over ? '<br><span class="warnline">超過預算上限，生成時會再詢問。</span>' : ''}`
        : `圖片費用：${esc(r.text)}`; } catch (e) { $('#nv-est').textContent = ''; }
  };
  fillRes(); est();
  $('#nv-model').onchange = () => { fillRes(); est(); };
  $('#nv-res').onchange = est; $('#nv-budget').oninput = () => { clearTimeout(S._be); S._be = setTimeout(est, 300); };
  $('#nv-styles').onclick = ev => { const b = ev.target.closest('[data-nv-style]'); if (!b) return; style = b.dataset.nvStyle;
    document.querySelectorAll('[data-nv-style]').forEach(x => x.classList.toggle('on', x === b)); };
  if (dub) {
    S._dubSec = null;
    const outline = async () => { const txt = $('#nv-script').value; if (!txt.trim()) return;
      try { const r = await call('tts_outline', txt); S._dubSec = Math.round(r.chars / 6);
        const h = (txt.match(/^\s*[【\[]\s*(.+?)\s*[】\]]\s*$/m) || [])[1];
        if (h && /_AI配音$/.test($('#nv-name').value)) $('#nv-name').value = $('#nv-name').value.replace(/AI配音$/, h.split(/[｜|]/).pop().replace(/[\\/:*?"<>|？！，。「」]/g, '').slice(0, 20));
        $('#nv-outline').innerHTML = `${r.chars} 字 · ${r.chapters.length} 個章節（不念）· 影片約 ${fmt(S._dubSec)} · Kaggle 約 ${r.minutes} 分鐘`; est(); } catch (e) { } };
    $('#nv-script').oninput = () => { clearTimeout(S._ol); S._ol = setTimeout(outline, 400); };
  }
  if (!dub) $('#nv-src-srt').closest('label').onclick = async ev => { if (S._newSrt || ev.target.tagName === 'INPUT' && S._newSrt) return; ev.preventDefault();
    const r = await call('pick_file', 'srt'); if (r.path) { S._newSrt = r.path; $('#nv-srt-name').textContent = r.path.split(/[\\/]/).pop(); $('#nv-src-srt').checked = true; } };
  $('#nv-x').onclick = closeModal;
  const create = async auto => {
    const useSrt = document.querySelector('input[name=nv-src]:checked').value === 'srt';
    if (useSrt && !S._newSrt) return toast('請先選擇 SRT 字幕檔', 'err');
    const opts = { name: $('#nv-name').value, audio, style, model: $('#nv-model').value, resolution: $('#nv-res').value,
      budget: Number($('#nv-budget').value), skip_samples: !$('#nv-samples').checked, burn: $('#nv-burn').checked, as_default: $('#nv-default').checked,
      content_type: ctype, people: $('#nv-people').value, target_sec: Number($('#nv-sec').value) || null };
    if (opts.target_sec && (opts.target_sec < 3 || opts.target_sec > 120)) return toast('每張圖的秒數請設定在 3～120 秒之間', 'err');
    let r; try { r = await call('create_video', opts); } catch (e) { return; }
    closeModal();
    await go('project', r.name, useSrt || auto ? 'subs' : 'voice');
    if (auto) return startRun('auto', useSrt ? { srt: S._newSrt } : {});
    if (useSrt) return startRun('import_srt', { path: S._newSrt });
  };
  if (dub) {
    $('#nv-dub').onclick = async () => {
      const script = $('#nv-script').value;
      if (!script.trim()) return toast('請先貼上稿件', 'err');
      const opts = { name: $('#nv-name').value, script, style, model: $('#nv-model').value, resolution: $('#nv-res').value,
        budget: Number($('#nv-budget').value), skip_samples: !$('#nv-samples').checked, burn: $('#nv-burn').checked, as_default: $('#nv-default').checked,
        content_type: ctype, people: $('#nv-people').value, target_sec: Number($('#nv-sec').value) || null };
      let r; try { r = await call('create_dub_video', opts); } catch (e) { return; }
      const more = $('#nv-dub-samples').checked;
      closeModal();
      await go('project', r.name, 'voice');
      return startRun('dub', { samples: more });
    };
    return;
  }
  $('#nv-go').onclick = () => create(false);
  $('#nv-auto').onclick = () => create(true);
}

/* ---------- 影片設定（這支影片） ---------- */
function videoSettingsDialog() {
  const st = S.st, m = money(), im = st.image, v = st.video;
  const provLabel = Object.fromEntries((st.providers || []).map(p => [p.id, p]));
  const groups = {};
  st.models.image.forEach(x => (groups[x.provider || 'gemini'] = groups[x.provider || 'gemini'] || []).push(x));
  const opts = Object.entries(groups).map(([pid, ms]) => `<optgroup label="${esc((provLabel[pid] || {}).label || pid)}">${ms.map(x =>
    `<option value="${esc(x.id)}" ${x.id === im.model ? 'selected' : ''}>${esc(x.label || x.id)}</option>`).join('')}</optgroup>`).join('');
  const curM = st.models.image.find(x => x.id === im.model) || {};
  openModal(`<h3>影片設定 · ${esc(S.proj.name)}</h3>
    <p class="help" style="margin:0">只套用在這支影片。風格在「④ 圖片」、字幕與配樂在「⑤ 影片」調整。</p>
    <div class="row" style="gap:14px;align-items:flex-end">
      <div class="field grow" style="margin:0"><label for="vs-ctype">內容類型</label><select id="vs-ctype">${st.content.types.map(t => `<option value="${esc(t.id)}" ${t.id === st.content.type ? 'selected' : ''}>${esc(t.label)}</option>`).join('')}</select></div>
      <div class="field grow" style="margin:0"><label for="vs-people">畫面裡的人物</label><select id="vs-people">${st.content.people_opts.map(o => `<option value="${esc(o.id)}" ${o.id === st.content.people ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}</select></div></div>
    <span class="help" style="margin-top:-6px">改了之後，之後寫的畫面描述、生成的圖和首圖會用新的設定；已經完成的不會自動重做。</span>
    <div class="row" style="gap:14px;align-items:flex-end">
      <div class="field" style="margin:0;width:180px"><label for="vs-budget">預算上限（${esc(m.symbol)}）</label><input type="number" id="vs-budget" min="1" value="${Math.round(m.budget * 100) / 100}"></div>
      <span class="help grow">已花 ${fm(m.spent_usd || 0)}。幣別與匯率在「設定」裡修改（所有影片共用）。</span></div>
    <div class="row" style="gap:14px">
      <div class="field grow" style="margin:0"><label for="vs-model">圖片模型</label><select id="vs-model">${opts}</select></div>
      <div class="field" style="margin:0;width:110px"><label for="vs-res">圖片解析度</label><select id="vs-res">${(curM.resolutions || ['1K']).map(r => `<option ${r === im.resolution ? 'selected' : ''}>${r}</option>`).join('')}</select></div></div>
    <div class="row" style="gap:14px">
      <div class="field" style="margin:0"><span class="lab">畫面比例</span><select id="vs-aspect">${['16:9', '9:16', '1:1'].map(a => `<option ${a === v.aspect ? 'selected' : ''}>${a}</option>`).join('')}</select></div>
      <div class="field" style="margin:0"><span class="lab">影片解析度</span><select id="vs-vres">${['1080p', '4K'].map(a => `<option ${a === v.resolution ? 'selected' : ''}>${a}</option>`).join('')}</select></div></div>
    <div class="toggle" style="margin:0"><span>先生成樣張確認畫風</span><input type="checkbox" id="vs-samples" ${im.skip_samples ? '' : 'checked'} aria-label="先生成樣張"></div>
    <div class="toggle" style="margin:0"><span>字幕燒進影片</span><input type="checkbox" id="vs-burn" ${st.subtitle.enabled ? 'checked' : ''} aria-label="字幕燒進影片"></div>
    <div class="row"><button type="button" class="btn ghost sm" id="vs-def">存成新影片的預設值</button><span class="grow"></span>
      <button type="button" class="btn" id="vs-x">取消</button><button type="button" class="btn primary" id="vs-ok">儲存</button></div>`, true);
  $('#vs-model').onchange = () => { const mm = st.models.image.find(x => x.id === $('#vs-model').value) || {};
    $('#vs-res').innerHTML = (mm.resolutions || ['1K']).map(r => `<option>${r}</option>`).join(''); };
  const save = async scope => {
    const b = Number($('#vs-budget').value);
    await call('save_settings', 'image', { model: $('#vs-model').value }, scope);
    await call('save_settings', 'image', { resolution: $('#vs-res').value, skip_samples: !$('#vs-samples').checked, budget: b }, scope);
    await call('save_settings', 'video', { aspect: $('#vs-aspect').value, resolution: $('#vs-vres').value }, scope);
    await call('save_settings', 'subtitle', { enabled: $('#vs-burn').checked }, scope);
    await call('save_settings', 'content', { type: $('#vs-ctype').value, people: $('#vs-people').value }, scope);
  };
  $('#vs-x').onclick = closeModal;
  $('#vs-ok').onclick = async () => { try { await save('video'); } catch (e) { return; } closeModal(); await refreshState(); await refreshProject(); toast('已儲存影片設定', 'ok'); render(); };
  $('#vs-def').onclick = async () => { try { await save('default'); } catch (e) { return; } toast('已存成新影片的預設值', 'ok'); };
}

/* ---------- 從圖片建立風格 ---------- */
async function styleFromImage(path) {
  openModal(`<h3>從圖片建立風格</h3><p class="muted" style="margin:0">正在分析畫風…（約 10–20 秒）</p><div class="spin" style="margin:6px auto"></div>`);
  let r;
  try { r = await call('describe_style', path); } catch (e) { closeModal(); return; }
  const st = r.style;
  openModal(`<h3>從圖片建立風格</h3>
    <p class="help" style="margin:0">AI 根據圖片寫出的風格設定，可以修改後再儲存。這張圖會當作風格縮圖。</p>
    <div class="row" style="gap:14px"><div class="field grow" style="margin:0"><label for="ns-zh">中文名稱</label><input type="text" id="ns-zh" value="${esc(st.name_zh)}"></div>
      <div class="field grow" style="margin:0"><label for="ns-en">英文名稱</label><input type="text" id="ns-en" value="${esc(st.name_en)}"></div></div>
    <div class="field"><label for="ns-desc">中文說明</label><textarea id="ns-desc" style="min-height:60px">${esc(st.desc_zh)}</textarea></div>
    <div class="field"><label for="ns-p">英文畫風描述（生圖用）</label><textarea id="ns-p" style="min-height:110px">${esc(st.style_prompt)}</textarea></div>
    <div class="field"><label for="ns-n">不要的效果</label><input type="text" id="ns-n" value="${esc(st.negative_prompt)}"></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="ns-x">取消</button><button type="button" class="btn primary" id="ns-ok">儲存並使用這個風格</button></div>`);
  $('#ns-x').onclick = closeModal;
  $('#ns-ok').onclick = async () => {
    await call('save_style', { name_zh: $('#ns-zh').value, name_en: $('#ns-en').value, desc_zh: $('#ns-desc').value,
      style_prompt: $('#ns-p').value, negative_prompt: $('#ns-n').value }, path);
    closeModal(); await refreshState(); if (S.proj) await refreshProject(); toast('已建立並套用新風格', 'ok'); render();
  };
}

async function precisePreview() {
  const sc = S.proj && S.proj.scenes[S.sel];
  openModal(`<h3>字幕精確預覽</h3><p class="muted" style="margin:0">產生中…</p>`);
  try {
    const r = await call('subtitle_preview_scene', S.proj.name, sc ? sc.id : null);
    openModal(`<h3>字幕精確預覽${sc ? ` · ${esc(sc.id)}` : ''}</h3><img src="${r.url}" alt="字幕精確預覽" style="width:100%;border-radius:10px">
      <p class="help" style="margin:0">這是合成影片時實際的樣子（1080p）。</p><div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="pp-x">關閉</button></div>`, true);
    $('#pp-x').onclick = closeModal;
  } catch (e) { closeModal(); }
}

/* ---------- 對話框 ---------- */
function openModal(html, wide) { $('#modal-card').innerHTML = html; $('#modal-card').classList.toggle('wide', !!wide); $('#modal').classList.remove('hidden'); const f = $('#modal-card input[type=text], #modal-card button.primary'); if (f) f.focus(); }
function closeModal() { $('#modal').classList.add('hidden'); $('#modal-card').innerHTML = ''; }

function confirmDialog(text) {
  return new Promise(res => {
    openModal(`<h3>請確認</h3><p style="margin:0;line-height:1.6">${esc(text)}</p>
      <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="cd-no">取消</button><button type="button" class="btn primary" id="cd-yes">確定</button></div>`);
    $('#cd-no').onclick = () => { closeModal(); res(false); };
    $('#cd-yes').onclick = () => { closeModal(); res(true); };
  });
}

function promptDialog(p) {
  const ctx = (p.context || []).filter(x => x.trim()).join('\n');
  const q = p.text.replace(/（y = 是 \/ n = 否）：?$/, '');
  if (p.kind === 'confirm') {
    openModal(`<h3>${esc(S.job.label)}</h3>${ctx ? `<pre>${esc(ctx)}</pre>` : ''}<p style="margin:0;line-height:1.6"><strong>${esc(q)}</strong></p>
      <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="pd-no">否</button><button type="button" class="btn primary" id="pd-yes">是</button></div>`);
    $('#pd-no').onclick = () => { closeModal(); call('answer', p.id, 'n'); };
    $('#pd-yes').onclick = () => { closeModal(); call('answer', p.id, 'y'); };
  } else {
    const isPath = /拖曳|檔案|路徑|> ?$/.test(ctx + q);
    openModal(`<h3>${esc(S.job.label)}</h3>${ctx ? `<pre>${esc(ctx)}</pre>` : ''}<label for="pd-in"><strong>${esc(q.replace(/^>\s*$/, '請輸入'))}</strong></label>
      <input type="text" id="pd-in" autocomplete="off">
      <div class="row">${isPath ? '<button type="button" class="btn sm" id="pd-browse">選擇檔案…</button>' : ''}<span class="grow"></span>
      <button type="button" class="btn" id="pd-skip">略過</button><button type="button" class="btn primary" id="pd-ok">送出</button></div>`);
    const send = v => { closeModal(); call('answer', p.id, v); };
    $('#pd-ok').onclick = () => send($('#pd-in').value);
    $('#pd-skip').onclick = () => send('');
    $('#pd-in').onkeydown = ev => { if (ev.key === 'Enter') send($('#pd-in').value); };
    if (isPath) $('#pd-browse').onclick = async () => { const r = await call('pick_file', 'any'); if (r.path) $('#pd-in').value = r.path; };
  }
}

function settingsDialog() {
  const st = S.st, m = st.money;
  const rows = (st.providers || []).map(p => `<div class="keyrow">
      <div class="row"><strong>${esc(p.label)}</strong>${p.key_set ? `<span class="pill ok">已設定 ${esc(p.key_mask)}</span>` : '<span class="pill">尚未設定</span>'}
        <span class="grow"></span>${p.key_url ? `<button type="button" class="linkbtn" data-k-url="${esc(p.key_url)}">取得金鑰</button>` : ''}</div>
      <div class="row"><input type="password" data-k-in="${esc(p.id)}" placeholder="${p.id === 'gemini' ? '必填：寫描述、內容設定、Gemini 生圖都用這把' : '選填：要用這家的圖片模型時才需要'}" autocomplete="off">
        <button type="button" class="btn primary sm" data-k-save="${esc(p.id)}">儲存</button>
        ${p.key_set ? `<button type="button" class="btn danger sm" data-k-del="${esc(p.id)}">刪除</button>` : ''}</div></div>`).join('');
  openModal(`<h3>設定</h3>
    <div class="field"><span class="lab">API 金鑰</span>${rows}
      <span class="help">金鑰會加密保存在這台電腦的${esc(st.keystore || '系統金鑰管理')}，只會直接送到各家服務。建議為這個工具建專用金鑰，並設定每日用量上限。</span></div>
    <div class="field"><span class="lab">YouTube 上傳</span><div class="row"><span class="muted sm grow">client_secret.json 與登入要上傳的頻道</span><button type="button" class="btn sm" id="o-yt">YouTube 登入設定</button></div></div>
    <div class="field"><span class="lab">AI 配音（Kaggle）</span><div class="row"><span class="muted sm grow">貼稿配音用的 Kaggle 金鑰、參考音、語速與讀音修正</span><button type="button" class="btn sm" id="o-tts">AI 配音設定</button></div></div>
    <div class="field"><label for="lm2">文字模型（寫畫面描述、內容設定、首圖標語、上架文案）</label><select id="lm2">${st.models.llm.map(x =>
      `<option value="${esc(x.id)}" ${x.id === st.llm ? 'selected' : ''}>${esc(x.label || x.id)}</option>`).join('')}</select></div>
    <div class="row" style="gap:14px;align-items:flex-end">
      <div class="field" style="margin:0"><label for="cur">顯示費用的幣別</label><select id="cur">${m.currencies.map(c => `<option value="${c.code}" ${c.code === m.currency ? 'selected' : ''}>${c.code}（${esc(c.symbol)}）</option>`).join('')}</select></div>
      <div class="field" style="margin:0;width:170px"><label for="rate">匯率：1 美元 =</label><input type="number" id="rate" step="0.01" min="0" value="${m.rate}"></div>
      <button type="button" class="btn sm" id="cur-save">儲存幣別</button></div>
    <span class="help" style="margin-top:-6px">各家都以美元計價，這裡只影響顯示與預算換算。預算會自動換算成新幣別。</span>
    <div class="field"><span class="lab">資料存放位置</span>
      <div class="pathrow"><span class="muted sm">影片</span><code>${esc(st.paths.projects)}</code><button type="button" class="btn ghost sm" id="o-proj">打開</button></div>
      <div class="pathrow"><span class="muted sm">設定與紀錄</span><code>${esc(st.paths.data)}</code><button type="button" class="btn ghost sm" id="o-data">打開</button></div>
      <div class="row"><button type="button" class="btn sm" id="o-import">從舊版資料夾匯入影片與設定</button><button type="button" class="btn sm" id="o-logs">打開紀錄資料夾</button></div>
      <span class="help">解除安裝不會刪除影片資料夾。以前用資料夾版做的影片，可以用「從舊版資料夾匯入」搬過來（不會覆蓋已經有的）。</span></div>
    <div class="about"><img src="icon.png" alt="" width="40" height="40"><div><strong>Story Video Maker</strong><br><span class="muted sm">版本 ${esc(st.version)}${(st.license || {}).enabled ? '　·　' + licenseText(st.license) : ''}</span></div>${(st.license || {}).enabled ? '<button type="button" class="btn ghost sm" data-act="license">購買與恢復購買</button>' : ''}</div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="s-close">關閉</button></div>`, true);
  const card = $('#modal-card');
  card.onclick = async ev => {
    const b = ev.target.closest('button'); if (!b) return;
    const d = b.dataset;
    try {
      if (d.kUrl) return call('open_url', d.kUrl);
      if (d.kSave) { const v = card.querySelector(`[data-k-in="${d.kSave}"]`).value; await call('set_key', v, d.kSave); await refreshState(); await refreshEstimate(); toast('已加密保存金鑰', 'ok'); settingsDialog(); render(); }
      if (d.kDel) { await call('delete_key', d.kDel); await refreshState(); await refreshEstimate(); toast('已刪除金鑰'); settingsDialog(); render(); }
    } catch (e) { }
  };
  $('#cur').onchange = () => { const c = m.currencies.find(x => x.code === $('#cur').value); if (c) $('#rate').value = c.code === m.currency ? m.rate : c.rate; };
  $('#cur-save').onclick = async () => { try { await call('save_settings', 'money', { currency: $('#cur').value, usd_rate: Number($('#rate').value) });
    await refreshState(); if (S.proj) await refreshProject(); toast('已更換幣別', 'ok'); render(); settingsDialog(); } catch (e) { } };
  $('#lm2').onchange = async ev => { await call('save_settings', 'llm', { model: ev.target.value }); await refreshState(); toast('已更換文字模型'); render(); };
  $('#s-close').onclick = closeModal;
  $('#o-proj').onclick = () => call('open', 'projects_root');
  $('#o-tts').onclick = () => ttsDialog(false);
  $('#o-yt').onclick = () => ytAuthDialog();
  $('#o-data').onclick = () => call('open', 'data');
  $('#o-logs').onclick = () => call('open', 'logs');
  const lb = document.querySelector('#modal-card [data-act=license]'); if (lb) lb.onclick = () => licenseDialog();
  $('#o-import').onclick = async () => { let r; try { r = await call('import_legacy'); } catch (e) { return; }
    if (r.cancelled) return; await refreshProjects(); toast(`已匯入 ${r.projects} 支影片、${r.channels} 組設定`, 'ok'); render(); };
}

function customStyleDialog() {
  const st = S.st.style;
  openModal(`<h3>自訂畫風文字與「不要出現」清單</h3>
    <div class="field"><label for="d-cp">畫風描述（英文，寫畫法、光線、質感、配色）</label><textarea id="d-cp" style="min-height:90px">${esc(st.custom_prompt)}</textarea>
      <span class="help">留空就使用選好的風格。想要用一張圖當基準，用「從圖片建立風格」更簡單。</span></div>
    <div class="field"><label for="d-cn">不要的效果（英文，逗號分隔）</label><input type="text" id="d-cn" value="${esc(st.custom_negative)}"></div>
    <div class="field"><label for="d-av">畫面裡不要出現（英文，逗號分隔）</label><input type="text" id="d-av" value="${esc((st.avoid || []).join(', '))}"></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="d-x">取消</button><button type="button" class="btn primary" id="d-ok">儲存</button></div>`);
  $('#d-x').onclick = closeModal;
  $('#d-ok').onclick = async () => {
    await call('save_settings', 'style', { custom_prompt: $('#d-cp').value, custom_negative: $('#d-cn').value,
      avoid: $('#d-av').value.split(',').map(x => x.trim()).filter(Boolean) });
    await refreshState(); closeModal(); toast('已儲存'); render();
  };
}

async function restoreDialog() {
  const vs = (S.proj.versions || []).slice().reverse();
  if (!vs.length) return toast('這支影片還沒有歷史版本。');
  openModal(`<h3>還原到某個版本</h3><p class="help" style="margin:0">還原前，目前的檔案會先自動備份，不會遺失。圖片檔案不受影響。</p>
    <div class="field"><label for="v-sel">版本</label><select id="v-sel">${vs.map(v => `<option>${esc(v)}</option>`).join('')}</select></div>
    <div class="row" style="justify-content:flex-end"><button type="button" class="btn" id="v-x">取消</button><button type="button" class="btn primary" id="v-ok">還原</button></div>`);
  $('#v-x').onclick = closeModal;
  $('#v-ok').onclick = async () => { await call('restore', S.proj.name, $('#v-sel').value); closeModal(); await refreshProject(true); toast('已還原', 'ok'); render(); };
}

document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#modal').classList.contains('hidden') && !(S.job && S.job.prompt && !S.job.done)) closeModal(); });


// ----- 試用與購買（只有 Mac App Store 版會出現） -----
function licenseText(l) {
  if (!l || !l.enabled) return '';
  return { unlocked: '已永久解鎖', trial: `免費試用剩 ${l.days_left} 天`, expired: '試用已結束', new: '尚未開始試用' }[l.mode] || '';
}

function licenseBar(st) {
  const l = st.license || {};
  if (!l.enabled || l.mode === 'unlocked') return '';
  const msg = { trial: `免費試用中，還剩 <strong>${l.days_left}</strong> 天。`, expired: '7 天免費試用已經結束，購買永久解鎖就能繼續製作影片。', new: '歡迎！開始 7 天免費試用，所有功能都能使用。' }[l.mode];
  return `<div class="licbar"><span>${msg}</span><span class="grow"></span><button type="button" class="btn ${l.mode === 'trial' ? 'ghost' : 'primary'} sm" data-act="license">${l.mode === 'new' ? '開始免費試用' : '購買永久解鎖'}</button></div>`;
}

async function licenseDialog(reason) {
  openModal(`<h3>Story Video Maker</h3><p class="muted" id="lic-body">正在連線 App Store…</p>`);
  let info;
  try { info = await call('license_info'); } catch (e) { closeModal(); return; }
  const l = info.status || {}, pr = info.products || {};
  const unlockPrice = (pr.unlock || {}).price || '';
  const head = reason ? `<p>${esc(reason)}</p>` : '';
  const now = { unlocked: '這台 Mac 已經永久解鎖，所有功能都能使用。', trial: `免費試用中，還剩 ${l.days_left} 天。`, expired: '7 天免費試用已經結束。', new: '還沒有開始試用。' }[l.mode] || '';
  openModal(`<h3>試用與購買</h3>${head}
    <p class="muted" style="margin:0">${now}</p>
    <ul class="licfeat"><li>免費試用 7 天，期間所有功能都能使用，不會自動扣款。</li>
      <li>試用結束後，一次購買「永久解鎖」就能一直使用，之後的更新也免費。</li>
      <li>已經做好的影片、圖片和設定，不管有沒有購買都會保留。</li>
      <li>產生圖片與描述的 AI 費用，是由你自己的 Google Gemini 帳號另外計算。</li></ul>
    ${pr.error ? `<p class="help warnline">${esc(pr.error)}</p>` : ''}
    <div class="row" style="justify-content:flex-end;flex-wrap:wrap;gap:8px">
      <button type="button" class="btn ghost" id="lic-restore">恢復購買</button>
      <button type="button" class="btn" id="lic-x">${l.mode === 'unlocked' ? '關閉' : '稍後再說'}</button>
      ${l.mode === 'new' ? `<button type="button" class="btn" id="lic-trial">開始 7 天免費試用</button>` : ''}
      ${l.mode !== 'unlocked' ? `<button type="button" class="btn primary" id="lic-buy">購買永久解鎖${unlockPrice ? '（' + esc(unlockPrice) + '）' : ''}</button>` : ''}
    </div>`);
  const busyBtns = on => document.querySelectorAll('#modal-card button').forEach(b => b.disabled = on);
  const done = async (r, okMsg) => {
    busyBtns(false);
    if (!r) return;
    if (r.result === 'cancelled') return;
    if (r.result === 'pending') return toast('購買正在等待核准，核准後會自動解鎖。');
    closeModal(); await refreshState(); render(); toast(okMsg);
  };
  $('#lic-x').onclick = closeModal;
  $('#lic-restore').onclick = async () => { busyBtns(true); let r = null; try { r = await call('license_restore'); } catch (e) {} done(r && { result: 'ok' }, '已恢復購買紀錄。'); };
  if ($('#lic-trial')) $('#lic-trial').onclick = async () => { busyBtns(true); let r = null; try { r = await call('license_buy', 'trial'); } catch (e) {} done(r, '已開始 7 天免費試用！'); };
  if ($('#lic-buy')) $('#lic-buy').onclick = async () => { busyBtns(true); let r = null; try { r = await call('license_buy', 'unlock'); } catch (e) {} done(r, '感謝購買！已永久解鎖。'); };
}
