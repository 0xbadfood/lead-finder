// Where WhatsApp chats open (user, 2026-12-23): WhatsApp Web's own security header (Cross-Origin-Opener-Policy) stops any
// other site from reusing its tab, so each link there opens a new tab. The desktop app (whatsapp://) opens every chat in its
// one window. The choice is kept per browser; phones always use wa.me (the app).
window.waTarget = () => localStorage.getItem("wa-target") || "app";
window.waUrl = (number, text) => {
  if (/Android|iPhone|iPad|Mobile/i.test(navigator.userAgent)) return "https://wa.me/" + number + "?text=" + encodeURIComponent(text);
  return waTarget() === "app" ? "whatsapp://send?phone=" + number + "&text=" + encodeURIComponent(text)
                              : "https://web.whatsapp.com/send?phone=" + number + "&text=" + encodeURIComponent(text);
};
window.waGo = (url) => {                       // the app: no new tab; the web: a tab (WhatsApp Web won't let us reuse one)
  if (url.startsWith("whatsapp://")) { location.href = url; return true; }
  return !!window.open(url, "_blank");
};
document.querySelectorAll(".wa-where").forEach((sel) => {
  sel.value = waTarget();
  sel.addEventListener("change", () => { localStorage.setItem("wa-target", sel.value);
    document.querySelectorAll(".wa-where").forEach((o) => { o.value = sel.value; }); });
});

(function () {
  const toast = document.getElementById('toast');
  let toastTimer;
  function say(text, bad) {
    if (!toast) return;
    toast.textContent = text;
    toast.className = 'toast' + (bad ? ' bad' : '');
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast.hidden = true), bad ? 5000 : 1500);
  }

  async function save(row, field, value) {
    const body = new FormData();
    body.append(field, value);
    try {
      const res = await fetch('/leads/' + row.dataset.id, { method: 'POST', body });
      if (res.status === 401) { location.href = '/login'; return null; }
      const data = await res.json();
      if (!res.ok) { say(data.error || 'Could not save', true); return null; }
      say('Saved');
      return data;
    } catch (e) {
      say('Could not reach the server', true);
      return null;
    }
  }

  document.addEventListener('change', (e) => {
    const row = e.target.closest('[data-id]');
    if (!row) return;
    if (e.target.classList.contains('assign')) {
      assign(row, e.target.value);
    } else if (e.target.classList.contains('status')) {
      save(row, 'status', e.target.value).then((ok) => {
        if (ok) e.target.dataset.s = e.target.value;
        if (ok) row.classList.toggle('muted', ['skip', 'not interested'].includes(e.target.value));
      });
    } else if (e.target.classList.contains('notes')) {
      save(row, 'notes', e.target.value);
    }
  });

  async function assign(row, to) {
    const body = new FormData();
    body.append('to', to);
    try {
      const res = await fetch('/leads/' + row.dataset.id + '/assign', { method: 'POST', body });
      if (res.status === 401) { location.href = '/login'; return; }
      const data = await res.json();
      if (!res.ok) { say(data.error || 'Could not assign', true); if (res.status === 409) setTimeout(() => location.reload(), 1500); return; }
      location.reload();
    } catch (e) { say('Could not reach the server', true); }
  }

  async function saveEmail(row) {
    const value = row.querySelector('.email-input').value.trim();
    const data = await save(row, value ? 'email' : 'clear_email', value || '1');
    if (data && data.reload) location.reload();
  }

  async function saveHandle(row) {
    const data = await save(row, 'handle', row.querySelector('.handle-input').value);
    if (data && data.reload) location.reload();
  }

  document.addEventListener('click', (e) => {
    const row = e.target.closest('[data-id]');
    if (!row) return;
    if (e.target.classList.contains('take')) {
      assign(row, 'me');
    } else if (e.target.classList.contains('release')) {
      assign(row, '');
    } else if (e.target.classList.contains('edit-handle')) {
      row.querySelector('.handle .view').hidden = true;
      row.querySelector('.handle .edit').hidden = false;
      row.querySelector('.handle-input').focus();
    } else if (e.target.classList.contains('save-handle')) {
      saveHandle(row);
    } else if (e.target.classList.contains('edit-email')) {
      row.querySelector('.email .view').hidden = true;
      row.querySelector('.email .edit').hidden = false;
      row.querySelector('.email-input').focus();
    } else if (e.target.classList.contains('save-email')) {
      saveEmail(row);
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    const row = e.target.closest('[data-id]');
    if (!row) return;
    if (e.target.classList.contains('handle-input')) { e.preventDefault(); saveHandle(row); }
    else if (e.target.classList.contains('email-input')) { e.preventDefault(); saveEmail(row); }
    else if (e.target.classList.contains('notes')) e.target.blur();
  });

  const filters = document.getElementById('filters');
  if (filters) {
    const toggle = filters.querySelector('.filter-toggle');
    const active = [...new URLSearchParams(location.search).keys()]
      .filter((k) => !['q', 'page', 'msg', 'per_page'].includes(k)).length;
    if (active) toggle.textContent = 'Filters (' + active + ')';
    filters.querySelectorAll('.fx select:not([name=sort]):not([name=per_page]), .fx input[type=number]').forEach((el) =>
      el.classList.toggle('on', !!el.value));
    toggle.addEventListener('click', () => {
      toggle.setAttribute('aria-expanded', String(filters.classList.toggle('open')));
    });
    filters.querySelectorAll('select, input[type=checkbox]').forEach((el) =>
      el.addEventListener('change', () => filters.submit()));
  }

  // Lead page: local times, start at the newest note, composer colour, back link
  document.querySelectorAll('time[datetime]').forEach((t) => {
    const d = new Date(t.getAttribute('datetime'));
    if (!isNaN(d)) t.textContent = d.toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  });
  const thread = document.getElementById('thread');
  if (thread) thread.scrollTop = thread.scrollHeight;
  const composer = document.querySelector('form.composer');
  if (composer) {
    const paint = () => { composer.dataset.kind = composer.querySelector('input[name=kind]:checked').value; };
    composer.addEventListener('change', paint);
    paint();
    composer.querySelector('textarea').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) composer.requestSubmit();
    });
  }
  // Lead page: Instagram profile, loaded after the page so a slow lookup never holds it up
  const ig = document.getElementById('ig');
  async function loadIg(refresh) {
    try {
      const res = await fetch(ig.dataset.src + (refresh ? '?refresh=1' : ''));
      if (res.status === 401) { location.href = '/login'; return; }
      if (res.status === 204) { ig.hidden = true; return; }
      if (!res.ok) throw new Error();
      ig.innerHTML = await res.text();
      const found = res.headers.get('X-Lead-Email');
      const mailTo = document.querySelector('.mail-to');
      if (found && mailTo && !mailTo.value.trim()) { mailTo.value = found; say('Found an email address in the Instagram bio'); }
      ig.querySelectorAll('time[datetime]').forEach((t) => {
        const d = new Date(t.getAttribute('datetime'));
        if (!isNaN(d)) t.textContent = d.toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
      });
    } catch (e) {
      ig.innerHTML = '<h2>Instagram</h2><p class="empty">Could not load the profile. <button type="button" class="link small ig-refresh">Try again</button></p>';
    }
  }
  if (ig) {
    ig.addEventListener('click', async (e) => {
      if (e.target.classList.contains('ig-more')) {
        const btn = e.target;
        btn.disabled = true;
        btn.textContent = 'Loading…';
        try {
          const res = await fetch(ig.dataset.src + '/more?after=' + encodeURIComponent(btn.dataset.after));
          if (res.status === 401) { location.href = '/login'; return; }
          const data = await res.json();
          if (!res.ok) throw new Error(data.error);
          const grid = ig.querySelector('.ig-grid');
          grid.insertAdjacentHTML('beforeend', data.html);
          const count = ig.querySelector('.ig-count');
          if (count) count.textContent = 'Showing ' + grid.querySelectorAll('.ig-post').length + ' posts.';
          if (data.after && data.count) { btn.dataset.after = data.after; btn.disabled = false; btn.textContent = 'Show more'; }
          else btn.remove();
        } catch (err) {
          say(err.message || 'Could not load more posts', true);
          btn.disabled = false;
          btn.textContent = 'Show more';
        }
        return;
      }
      if (!e.target.classList.contains('ig-refresh')) return;
      e.target.disabled = true;
      e.target.textContent = 'Loading…';
      loadIg(true);
    });
    loadIg(false);
  }

  // Lead page: open WhatsApp with the message typed in (the person presses Send there), then log it
  const wa = document.getElementById('wa');
  let waPhoto = null;  // the chosen draft's photo as a PNG, made ready ahead of the click so it can go on the clipboard
  if (wa && wa.querySelector('.wa-open')) {
    wa.querySelector('.wa-open').addEventListener('click', async (e) => {
      const text = wa.querySelector('.wa-text').value.trim();
      if (!text) { say('Write the message first', true); return; }
      const phone = /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent);
      const url = waUrl(wa.dataset.number, text);
      if (waPhoto && !phone) {
        // Copy the photo first, while this page still has focus; in the chat it is then one Ctrl+V away
        try {
          const blob = await Promise.race([waPhoto, new Promise((r) => setTimeout(r, 1500))]);
          if (blob) await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
        } catch (err) { /* the Copy photo button is still there */ }
      }
      waGo(url);
      e.target.disabled = true;
      const body = new FormData();
      body.append('body', text);
      try {
        const res = await fetch('/leads/' + wa.closest('[data-id]').dataset.id + '/whatsapp', { method: 'POST', body });
        if (res.status === 401) { location.href = '/login'; return; }
        const data = await res.json();
        if (!res.ok) { say(data.error || 'Could not save the note', true); e.target.disabled = false; return; }
        location.hash = 'latest';
        location.reload();
      } catch (err) {
        say('Opened WhatsApp, but could not save the note', true);
        e.target.disabled = false;
      }
    });
  }

  // Lead page: send the message by email (through the server, which uses Zoho), with the draft's file attached
  const mail = document.getElementById('mail');
  if (mail) {
    const subject = mail.querySelector('.mail-subject');
    const to = mail.querySelector('.mail-to');
    mail.dataset.auto = subject.value;
    mail.querySelector('.mail-send').addEventListener('click', async (e) => {
      const text = wa.querySelector('.wa-text').value.trim();
      if (!to.value.trim() || !to.checkValidity()) { say('Enter the email address to send to', true); to.focus(); return; }
      if (!subject.value.trim() || !text) { say('Write a subject and a message first', true); return; }
      const chosen = wa.querySelector('.wa-draft');
      const media = chosen ? chosen.selectedOptions[0].dataset.media : '';
      if (!confirm('Send this email to ' + to.value.trim() + ' now?' + (media ? '\nThe ' + chosen.selectedOptions[0].dataset.kind + ' will be attached.' : ''))) return;
      const button = e.target;
      button.disabled = true;
      button.textContent = 'Sending…';
      const body = new FormData();
      body.append('to', to.value.trim());
      body.append('subject', subject.value.trim());
      body.append('body', text);
      body.append('media', media || '');
      try {
        const res = await fetch('/leads/' + wa.closest('[data-id]').dataset.id + '/email', { method: 'POST', body });
        if (res.status === 401) { location.href = '/login'; return; }
        const data = await res.json();
        if (!res.ok) { say(data.error || 'The email was not sent', true); button.disabled = false; button.textContent = 'Send email'; return; }
        location.hash = 'latest';
        location.reload();
      } catch (err) {
        say('Could not reach the server. Check the notes before trying again', true);
        button.disabled = false;
        button.textContent = 'Send email';
      }
    });
  }

  // Lead page: put a saved reel link at the end of the message
  const reelAdd = document.querySelector('.wa-reel-add');
  if (reelAdd) {
    reelAdd.addEventListener('click', () => {
      const box = document.querySelector('.wa-text');
      const url = document.querySelector('.wa-reel').value;
      if (!url || box.value.includes(url)) return;
      const text = box.value.replace(/\s+$/, '');
      box.value = (text ? text + '\n\n' : '') + url;
      reelAdd.textContent = 'Added';
      setTimeout(() => { reelAdd.textContent = 'Add to message'; }, 1500);
    });
  }

  // Reels page: copy a link, filter the list
  document.querySelectorAll('.reel-copy').forEach((b) => b.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(b.dataset.url); b.textContent = 'Copied'; }
    catch (e) { prompt('Copy this link', b.dataset.url); }
    setTimeout(() => { b.textContent = 'Copy link'; }, 1500);
  }));
  const reelCat = document.querySelector('.reel-cat');
  if (reelCat) {
    const fresh = document.querySelector('.reel-cat-new');
    const show = () => {
      const on = reelCat.value === '__new__';
      fresh.hidden = !on;
      fresh.querySelector('input').required = on;
      if (on) fresh.querySelector('input').focus(); else fresh.querySelector('input').value = '';
    };
    reelCat.addEventListener('change', show);
    fresh.querySelector('input').required = reelCat.value === '__new__';
  }
  const reelFind = document.querySelector('.reel-find');
  if (reelFind) {
    reelFind.addEventListener('input', () => {
      const q = reelFind.value.trim().toLowerCase();
      document.querySelectorAll('.reel-row').forEach((row) => { row.hidden = !!q && !row.dataset.find.includes(q); });
    });
  }

  // Lead page: choosing a saved draft fills the WhatsApp box
  const pick = document.querySelector('.wa-draft');
  if (pick) {
    const box = wa.querySelector('.wa-text');
    let filled = box.value;
    let chosen = pick.selectedIndex;
    pick.addEventListener('change', () => {
      if (box.value.trim() && box.value !== filled && !confirm('Replace what you have written with this draft?')) {
        pick.selectedIndex = chosen;
        return;
      }
      chosen = pick.selectedIndex;
      box.value = filled = pick.selectedOptions[0].dataset.text;
      if (mail) {
        // keep a subject the person typed; replace one that came from a draft
        const subject = mail.querySelector('.mail-subject');
        if (!subject.value.trim() || subject.value === mail.dataset.auto) subject.value = pick.selectedOptions[0].dataset.subject;
        mail.dataset.auto = pick.selectedOptions[0].dataset.subject;
      }
      showMedia();
    });

    // The photo or video saved with the chosen draft: WhatsApp links cannot carry a file, so offer it to copy
    const media = wa.querySelector('.wa-media');
    const current = () => pick.selectedOptions[0].dataset;
    const asFile = async () => {
      const d = current();
      const blob = await (await fetch('/media/' + d.media)).blob();
      return new File([blob], 'adtwist.' + d.media.split('.').pop(), { type: blob.type });
    };
    // Clipboards only take PNG, so the photo is redrawn as one
    const makePng = async () => {
      const bitmap = await createImageBitmap(await asFile());
      const canvas = document.createElement('canvas');
      canvas.width = bitmap.width; canvas.height = bitmap.height;
      canvas.getContext('2d').drawImage(bitmap, 0, 0);
      return new Promise((done) => canvas.toBlob(done, 'image/png'));
    };
    function showMedia() {
      const d = current();
      media.hidden = !d.media;
      waPhoto = null;
      const mailFile = mail && mail.querySelector('.mail-file');
      if (mailFile) { mailFile.hidden = !d.media; mailFile.querySelector('.mail-kind').textContent = d.kind || 'file'; }
      if (!d.media) return;
      const photo = d.kind === 'photo';
      const canCopy = photo && !!window.ClipboardItem && !!navigator.clipboard && !!wa.dataset.number;
      if (canCopy) { waPhoto = makePng(); waPhoto.catch(() => { waPhoto = null; }); }
      media.querySelector('.hint').textContent = canCopy
        ? 'Open in WhatsApp also copies this photo: press Ctrl+V in the chat to add it, then Send.'
        : !wa.dataset.number ? 'This file is attached when you send the email.'
        : photo ? 'WhatsApp opens with the text only. Download the photo and drop it into the chat.'
        : 'WhatsApp opens with the text only, and a browser cannot copy a video. Download it and drop it into the chat.';
      const thumb = media.querySelector('.wa-thumb');
      thumb.replaceChildren();
      const el = document.createElement(photo ? 'img' : 'video');
      el.src = '/media/' + d.media;
      if (photo) el.alt = 'Photo saved with this draft'; else { el.controls = true; el.preload = 'metadata'; }
      thumb.append(el);
      media.querySelector('.wa-media-title').textContent = photo ? 'Photo for this draft' : 'Video for this draft';
      media.querySelectorAll('.for-photo').forEach((n) => (n.hidden = !photo || (n.tagName === 'BUTTON' && !window.ClipboardItem)));
      media.querySelector('.wa-download').href = '/media/' + d.media + '?download=1';
      media.querySelector('.wa-share').hidden = !(navigator.canShare && /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent));
    }
    media.querySelector('.wa-copy').addEventListener('click', async () => {
      try {
        await navigator.clipboard.write([new ClipboardItem({ 'image/png': waPhoto || makePng() })]);
        say('Photo copied. Paste it into the WhatsApp chat');
      } catch (err) { say('Could not copy the photo. Use Download instead', true); }
    });
    media.querySelector('.wa-share').addEventListener('click', async () => {
      try {
        const file = await asFile();
        if (!navigator.canShare({ files: [file] })) throw new Error();
        await navigator.share({ files: [file], text: box.value });
      } catch (err) { if (err.name !== 'AbortError') say('Sharing is not available here. Use Download instead', true); }
    });
    showMedia();
  }

  // Messages page: insert buttons, live preview and length
  document.querySelectorAll('form[data-draft]').forEach((form) => {
    const box = form.querySelector('textarea');
    const preview = form.querySelector('.preview');
    const count = form.querySelector('.count');
    const mine = document.querySelector('.drafts-page').dataset;
    const sample = { business: 'Glow Wick Candles', me: mine.me, city: 'Bengaluru', category: 'candle business', my_phone: mine.myPhone, my_email: mine.myEmail };
    const paint = () => {
      const text = box.value.replace(/\{(\w+)\}/g, (m, k) => (k.toLowerCase() in sample ? sample[k.toLowerCase()] : m));
      preview.hidden = !box.value.trim();
      preview.querySelector('.bubble').textContent = text;
      if (count) count.textContent = box.value.length + ' / 1500 characters';
    };
    box.addEventListener('input', paint);
    const file = form.querySelector('input[type=file]');
    if (file) file.addEventListener('change', () => {
      const f = file.files[0];
      if (!f) return;
      const mb = f.type.startsWith('video/') ? +file.dataset.videoMb : +file.dataset.photoMb;
      if (f.size > mb * 1024 * 1024) { say('That file is too large. The limit is ' + mb + ' MB', true); file.value = ''; }
    });
    // A photo or video can take a while to upload: show how far it is instead of a page that looks stuck
    form.addEventListener('submit', (e) => {
      const button = form.querySelector('button.primary');
      if (!file || !file.files[0]) { button.disabled = true; button.textContent = 'Saving…'; return; }
      e.preventDefault();
      const label = button.textContent;
      const xhr = new XMLHttpRequest();
      const failed = (text) => { say(text, true); button.disabled = false; button.textContent = label; };
      xhr.upload.addEventListener('progress', (p) => {
        if (!p.lengthComputable) return;
        const pct = Math.round((p.loaded * 100) / p.total);
        button.textContent = pct < 100 ? 'Uploading ' + pct + '%' : 'Saving…';
      });
      xhr.addEventListener('load', () => {
        if (xhr.status === 401) { location.href = '/login'; return; }
        if (xhr.status < 400 && xhr.responseURL && xhr.responseURL.includes('msg=')) { location.assign(xhr.responseURL); return; }
        document.open(); document.write(xhr.responseText); document.close();   // the page with the reason it was refused
      });
      xhr.addEventListener('error', () => failed('The upload was interrupted. Try again'));
      xhr.addEventListener('abort', () => failed('The upload was stopped'));
      xhr.open('POST', form.action);
      const data = new FormData(form);
      button.disabled = true;
      button.textContent = 'Uploading 0%';
      xhr.send(data);
    });
    form.addEventListener('click', (e) => {
      if (!e.target.classList.contains('field')) return;
      const at = box.selectionStart ?? box.value.length;
      box.setRangeText(e.target.dataset.field, at, box.selectionEnd ?? at, 'end');
      box.focus();
      paint();
    });
    paint();
  });

  const back = document.getElementById('back');
  if (back && document.referrer) {
    try {
      const ref = new URL(document.referrer);
      if (ref.origin === location.origin && ref.pathname === '/') back.href = ref.pathname + ref.search;
    } catch (e) { /* keep the plain link */ }
  }

  // Background job indicator
  const job = document.getElementById('job');
  const jobText = document.getElementById('job-text');
  let wasBusy = job && !job.hidden;
  async function poll() {
    try {
      const res = await fetch('/api/job');
      if (!res.ok) return;
      const s = await res.json();
      const busy = !!s.running || s.queued > 0;
      if (busy) {
        job.hidden = false;
        job.classList.remove('done');
        jobText.textContent = (s.running || 'Queued') + (s.queued ? ' (+' + s.queued + ' queued)' : '');
      } else if (wasBusy) {
        job.classList.add('done');
        jobText.innerHTML = 'Finished. <a href="">Reload to see the results</a>';
      }
      wasBusy = wasBusy || busy;
    } catch (e) { /* server restarting; try again next tick */ }
  }
  if (job) { setInterval(poll, 3000); }
})();

// Campaign (campaign page and lead page): One lead at a time: get the lead's message (adtwist checks the ad and gives the code), then open the chat in the
// WhatsApp tab, as the lead page does. The person presses Send in WhatsApp.
document.querySelectorAll(".camp-open").forEach((b) => b.addEventListener("click", async () => {
  const row = b.closest(".camp-lead"), say = document.querySelector(".camp-say");
  b.disabled = true; say.hidden = true;
  const body = new FormData(); body.append("slug", row.dataset.slug); body.append("lead", row.dataset.lead);
  try {
    const res = await fetch("/campaign/open", { method: "POST", body });
    if (res.status === 401) { location.href = "/login"; return; }
    const d = await res.json();
    if (!res.ok) { say.textContent = d.error || "Couldn't open it"; say.hidden = false; b.disabled = false; return; }
    const url = waUrl(d.number, d.text);
    if (!waGo(url)) {                                  // a blocked pop-up: give a link to click instead
      say.innerHTML = ""; const a = document.createElement("a"); a.href = url; a.target = "_blank";
      a.textContent = "Click here to open the chat"; say.append("Your browser stopped the pop-up. ", a); say.hidden = false;
    }
    b.textContent = "Opened"; b.classList.remove("primary");
    if (row.closest(".camp-on-lead")) setTimeout(() => location.reload(), 1500);   // the lead page: show the new note
  } catch (e) { say.textContent = "Couldn't reach Lead Finder"; say.hidden = false; b.disabled = false; }
}));
