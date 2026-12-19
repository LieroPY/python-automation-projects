const LEVELS = ["A1", "A2", "B1", "B2", "C1"];
const savedLang = localStorage.getItem("norsk_lang");
const savedUserRaw = localStorage.getItem("norsk_user");
const savedUser = savedUserRaw ? JSON.parse(savedUserRaw) : null;
let state = {
  lang: savedLang || "ru",
  level: "A1",
  tab: "home",
  selectedTextId: null,
  selectedPackId: null,
  packAnswers: {},
  packResult: null,
  quizAnswers: {},
  quizResult: null,
  diff: "all",
  dictQuery: "",
  verbQuery: "",
  dictDir: "auto",
  authMode: "register",
  user: savedUser,
  starredSet: new Set(),
  knownForms: new Map(),
  progress: null,
  userId: savedUser?.user_id || (window.Telegram?.WebApp?.initDataUnsafe?.user?.id || "demo").toString(),
};

if (window.Telegram?.WebApp) {
  window.Telegram.WebApp.ready();
  window.Telegram.WebApp.expand();
}

function t(k) { return UI[state.lang][k] || UI.en[k] || k; }
function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function displayLemma(w) {
  if (!w) return "";
  const f = w.forms || {};
  const lem = String(w.lemma || "").trim();
  const pos = String(w.pos || "").toLowerCase();
  if (/^(en|ei|et|å)\s+/i.test(lem)) return lem;
  const inf = String(f.infinitiv || "").trim();
  if (/^å\s+/i.test(inf)) return inf;
  const sg = String(f["ubestemt entall"] || f.indef_sg || "").trim();
  if (/^(en|ei|et)\s+/i.test(sg)) return sg;
  if (pos.includes("verb") && !pos.includes("adverb")) return `å ${lem}`;
  if (pos.includes("substantiv")) {
    if (pos.includes("(n)") || pos.includes("intet") || pos.includes("(et)")) return `et ${lem}`;
    if (pos.includes("(f)") || pos.includes("hunn") || pos.includes("(ei)")) return `ei ${lem}`;
    if (pos.includes("(m)") || pos.includes("hann") || pos.includes("(en)")) return `en ${lem}`;
  }
  return lem;
}

let cachedNoVoice = null;
function pickBestNorwegianVoice() {
  if (!("speechSynthesis" in window)) return null;
  const voices = window.speechSynthesis.getVoices() || [];
  const noVoices = voices.filter(v => /^(nb|nn|no)(-|$)/i.test(v.lang));
  if (!noVoices.length) return null;
  const preferred = [
    v => /online.*natural|neural/i.test(v.name),
    v => /pernille|finn|iselin|sandra/i.test(v.name),
    v => /google/i.test(v.name),
    v => /^nb-NO$/i.test(v.lang),
  ];
  for (const test of preferred) {
    const match = noVoices.find(test);
    if (match) return match;
  }
  return noVoices[0];
}
if ("speechSynthesis" in window) {
  window.speechSynthesis.onvoiceschanged = () => { cachedNoVoice = pickBestNorwegianVoice(); };
}

function tgHaptic(kind = "light") {
  try { window.Telegram?.WebApp?.HapticFeedback?.impactOccurred?.(kind); } catch {}
}

function addMistake(item) {
  const list = JSON.parse(localStorage.getItem("norsk_mistakes") || "[]");
  if (!list.some(x => x.key === item.key)) {
    list.unshift(item);
    localStorage.setItem("norsk_mistakes", JSON.stringify(list.slice(0, 60)));
  }
}

function _fallbackSpeechNo(text, rate) {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const utt = new SpeechSynthesisUtterance(text);
  const voice = cachedNoVoice || pickBestNorwegianVoice();
  if (voice) {
    utt.voice = voice;
    utt.lang = voice.lang;
  } else {
    utt.lang = "nb-NO";
    if (!window._warnedNoVoice) {
      window._warnedNoVoice = true;
      showToast(t("noVoiceWarn"));
    }
  }
  utt.rate = rate;
  utt.pitch = 1.0;
  window.speechSynthesis.speak(utt);
}

function stopAudio() {
  try {
    if (window._activeAudio) {
      window._activeAudio.pause();
      window._activeAudio.currentTime = 0;
    }
  } catch {}
  try { window.speechSynthesis?.cancel?.(); } catch {}
}

function playNeuralOrFallback(text, rate = 0.93) {
  const clean = String(text || "").trim();
  if (!clean) return;
  stopAudio();
  const voice = localStorage.getItem("norsk_tts_voice") || "pernille";
  const url = `/api/tts?text=${encodeURIComponent(clean)}&rate=${encodeURIComponent(String(rate))}&voice=${encodeURIComponent(voice)}`;
  const audio = new Audio(url);
  audio.preload = "auto";
  window._activeAudio = audio;
  audio.play().catch((err) => {
    if (err && err.name === "AbortError") return;
    if (window._activeAudio !== audio) return;
    _fallbackSpeechNo(clean, rate);
  });
}

function speakNo(text) {
  const rate = Number(localStorage.getItem("norsk_speech_rate") || "0.93");
  playNeuralOrFallback(text, rate);
}

async function api(url, opts) {
  const res = await fetch(url, opts);
  if (!res.ok) return null;
  return res.json();
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => { el.style.display = "none"; }, 3000);
}

async function loadMeta() {
  const [words, starred, progress] = await Promise.all([
    api("/api/dictionary/search?q="),
    api(`/api/starred?user_id=${encodeURIComponent(state.userId)}`),
    api(`/api/progress?user_id=${encodeURIComponent(state.userId)}`),
  ]);
  state.knownForms.clear();
  (words || []).forEach(w => {
    state.knownForms.set(w.lemma.toLowerCase(), w);
    Object.values(w.forms || {}).forEach(val => {
      String(val).split(/[\s,/]+/).forEach(p => {
        const clean = p.toLowerCase().replace(/[^\wæøå-]/g, "");
        if (clean && !["en","ei","et","å","har","mer","mest"].includes(clean)) {
          state.knownForms.set(clean, w);
        }
      });
    });
  });
  state.starredSet = new Set((starred || []).map(s => s.lemma.toLowerCase()));
  state.progress = progress;
}

function updateLabels() {
  document.getElementById("subtitle").textContent = t("subtitle");
  document.getElementById("backHomeBtn").textContent = t("backBtn");
  document.getElementById("navHome").textContent = t("navHome");
  document.getElementById("navRead").textContent = t("navRead");
  document.getElementById("navGrammar").textContent = t("navGrammar");
  document.getElementById("navPractice").textContent = t("navPractice");
  document.getElementById("navVerbs").textContent = t("navVerbs");
  document.getElementById("navDict").textContent = t("navDict");
  document.getElementById("navSaved").textContent = t("navSaved");
}

function renderLevels() {
  const unlocked = new Set(state.progress?.unlocked_levels || ["A1"]);
  const curInfo = state.progress?.by_level?.[state.level];
  const btn = document.getElementById("levelDropdownBtn");
  if (btn) btn.textContent = `${state.level} · ${curInfo?.percent ?? 0}% ▾`;
  const menu = document.getElementById("levelDropdownMenu");
  if (menu) {
    menu.innerHTML = LEVELS.map(lv => {
      const isUnlocked = unlocked.has(lv);
      const info = state.progress?.by_level?.[lv];
      const badge = !isUnlocked ? "🔒" : (info?.completed ? "✅" : `${info?.percent ?? 0}%`);
      return `<button class="dd-item ${state.level === lv ? "active" : ""} ${!isUnlocked ? "locked" : ""}" data-dd-lv="${lv}"><span>${lv}</span><span>${badge}</span></button>`;
    }).join("");
    menu.querySelectorAll("[data-dd-lv]").forEach(item => {
      item.onclick = () => {
        const lv = item.dataset.ddLv;
        menu.classList.remove("open");
        if (!unlocked.has(lv)) {
          const idx = LEVELS.indexOf(lv);
          const prev = LEVELS[Math.max(0, idx - 1)];
          showToast(t("lockedMsg").replace("{prev}", prev).replace("{lvl}", lv));
          return;
        }
        state.level = lv;
        state.verbQuery = "";
        renderLevels();
        renderProgress();
        renderTab();
      };
    });
  }
  renderProgress();
}

function renderProgress() {
  const el = document.getElementById("progressBar");
  const levelTabs = new Set(["home", "read", "grammar", "practice"]);
  if (!levelTabs.has(state.tab)) { el.innerHTML = ""; return; }
  const info = state.progress?.by_level?.[state.level];
  if (!info) { el.innerHTML = ""; return; }
  el.innerHTML = `
    <div class="progress-wrap">
      <div class="progress-top">
        <span>${state.level} · <strong>${info.percent}%</strong></span>
        <span>${t("progTexts")}: ${info.texts_done}/${info.texts_total} · ${t("progGrammar")}: ${info.grammar_done}/${info.grammar_total} · ${t("progEx")}: ${info.exercises_done}/${info.exercises_total}</span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:${info.percent}%"></div></div>
    </div>
  `;
}

function tokenizeText(body) {
  return body.split(/(\s+)/).map(chunk => {
    if (/^\s+$/.test(chunk)) return chunk;
    const match = chunk.match(/^([^\wæøåÆØÅ-]*)([\wæøåÆØÅ-]+)([^\wæøåÆØÅ-]*)$/);
    if (!match) return chunk;
    const [, pre, word, post] = match;
    const entry = state.knownForms.get(word.toLowerCase());
    if (!entry) return `${pre}<span>${word}</span>${post}`;
    const isStar = state.starredSet.has(entry.lemma.toLowerCase());
    return `${pre}<span class="word-tok known ${isStar ? "starred" : ""}" data-lemma="${entry.lemma}">${word}</span>${post}`;
  }).join("");
}

function openWordDrawer(entry) {
  const isStar = state.starredSet.has(entry.lemma.toLowerCase());
  const formsHtml = Object.entries(entry.forms || {}).map(([k, v]) => `
    <div class="form-pill"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>
  `).join("");
  const exHtml = (entry.examples || []).map(ex => `
    <div class="example-box">
      <div>
        <div class="example-no">${esc(ex.no)}</div>
        <div class="example-tr">${esc(ex[state.lang] || ex.en)}</div>
      </div>
      <button class="btn ghost" data-dspeak="${esc(ex.no)}">🔊</button>
    </div>
  `).join("");

  const drawer = document.getElementById("wordDrawer");
  drawer.innerHTML = `
    <div class="card-head">
      <div>
        <div class="dict-word" style="font-size:24px;">${esc(displayLemma(entry))}<span class="dict-ipa">${esc(entry.ipa)}</span></div>
        <div class="card-sub">${esc(entry.pos)} · Level ${esc(entry.level)}</div>
      </div>
      <button class="star-btn ${isStar ? "active" : ""}" id="drawerStar">${isStar ? "★" : "☆"}</button>
    </div>
    <div style="font-size:18px;font-weight:700;color:#7dd3fc;margin:6px 0 10px;">
      ${esc(entry.translations[state.lang] || entry.translations.en)}
    </div>
    <div style="display:flex;gap:8px;margin-bottom:10px;">
      <button class="btn primary" id="drawerSpeak">${t("listen")}</button>
      <button class="btn" id="drawerClose">${t("close")}</button>
    </div>
    <div class="section-lbl">${t("formsLbl")}</div>
    <div class="forms-grid">${formsHtml}</div>
    <div class="section-lbl">${t("ctxLbl")}</div>
    <p class="card-sub" style="margin-top:6px;font-size:13.5px;color:#e2e8f0;">
      ${esc(entry.contexts[state.lang] || entry.contexts.en)}
    </p>
    <div class="section-lbl">${t("examplesLbl")}</div>
    ${exHtml}
  `;
  drawer.querySelectorAll("[data-dspeak]").forEach(b => { b.onclick = () => speakNo(b.dataset.dspeak); });
  document.getElementById("drawerBackdrop").classList.add("open");
  document.getElementById("drawerSpeak").onclick = () => speakNo(entry.lemma);
  document.getElementById("drawerClose").onclick = closeDrawer;
  document.getElementById("drawerStar").onclick = async () => {
    const res = await api("/api/starred/toggle", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({user_id: state.userId, lemma: entry.lemma}),
    });
    if (res) {
      if (res.starred) state.starredSet.add(entry.lemma.toLowerCase());
      else state.starredSet.delete(entry.lemma.toLowerCase());
      openWordDrawer(entry);
      renderTab();
    }
  };
}

function closeDrawer() {
  stopAudio();
  document.getElementById("drawerBackdrop").classList.remove("open");
}

async function renderReading(root) {
  const texts = await api(`/api/texts?level=${encodeURIComponent(state.level)}`) || [];
  const readSet = new Set(state.progress?.read_text_ids || []);

  // Reader view for a single selected text + comprehension quiz
  if (state.selectedTextId) {
    const idx = texts.findIndex(x => x.id === state.selectedTextId);
    const tx = idx >= 0 ? texts[idx] : null;
    if (!tx) { state.selectedTextId = null; return renderReading(root); }
    const questions = tx.questions || [];
    const resMap = new Map(((state.quizResult?.results) || []).map(r => [r.id, r]));

    const quizHtml = questions.map((q, qi) => {
      const r = resMap.get(q.id);
      const cls = r ? (r.correct ? "q-ok" : "q-err") : "";
      const chosen = state.quizAnswers[q.id] || "";
      return `
        <div class="quiz-q ${cls}">
          <div style="font-size:13.5px;font-weight:700;color:#fff;">${qi + 1}. ${esc(q.prompt[state.lang] || q.prompt.en)}</div>
          ${q.options.map(opt => `
            <div class="quiz-choice ${chosen === opt ? "selected" : ""}" data-qid="${esc(q.id)}" data-qopt="${esc(opt)}">
              <span>${chosen === opt ? "●" : "○"}</span>
              <span>${esc(opt)}</span>
            </div>
          `).join("")}
          ${r && !r.correct ? `<div class="feedback err" style="margin-top:8px;"><strong>${t("wrongPrefix")}</strong> <code>${esc(r.answer)}</code><div style="margin-top:4px;">${esc(r.explanation[state.lang] || r.explanation.en)}</div></div>` : ""}
          ${r && r.correct ? `<div class="feedback ok" style="margin-top:8px;">✅ ${t("correct")}</div>` : ""}
        </div>`;
    }).join("");

    let resultBanner = "";
    if (state.quizResult) {
      const r = state.quizResult;
      resultBanner = `
        <div class="card" style="border-color:${r.passed ? "rgba(52,211,153,0.55)" : "rgba(251,113,133,0.55)"};">
          <div style="font-size:16px;font-weight:800;color:${r.passed ? "#6ee7b7" : "#fda4af"};">
            ${r.passed ? "🎉" : "⚠️"} ${r.score}/${r.total} (${r.percent}%) — ${r.passed ? t("passText") : t("failText")}
          </div>
          <div class="result-actions">
            ${r.passed && r.next_text_id ? `<button class="btn primary" id="btnNextText">${t("nextText")}</button>` : ""}
            <button class="btn" id="btnRetryQuiz">${t("retryQuiz")}</button>
          </div>
        </div>`;
    }

    root.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div>
            <div class="card-title">#${idx + 1} · ${esc(tx.title)}</div>
            <div class="card-sub">${esc(tx.summary[state.lang] || tx.summary.en)}</div>
          </div>
          <span class="badge">${esc(tx.level)} ${readSet.has(tx.id) ? "✅" : ""}</span>
        </div>
        <div class="text-body" id="readerBody" style="font-size:${localStorage.getItem("norsk_read_size") || "16"}px;">${tokenizeText(tx.body)}</div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-top:12px;gap:10px;flex-wrap:wrap;">
          <div class="tip">💡 ${t("tapHint")}</div>
          <div style="display:flex;gap:6px;align-items:center;">
            <button class="btn" style="padding:6px 10px;" id="fontMinusBtn">A−</button>
            <button class="btn" style="padding:6px 10px;" id="fontPlusBtn">A+</button>
            <button class="btn" data-read-speak="${esc(tx.body)}">${t("listen")}</button>
          </div>
        </div>
      </div>

      ${resultBanner}

      <div class="card">
        <div class="card-title" style="font-size:16px;margin-bottom:4px;">✍️ ${t("practiceTitle")} (${questions.length})</div>
        <div class="card-sub">75%+ → ✅ (+1)</div>
        ${quizHtml}
        <button class="btn primary" style="width:100%;margin-top:12px;" id="btnCheckTextQuiz">${t("checkQuiz")}</button>
      </div>
    `;

    root.querySelectorAll("[data-read-speak]").forEach(el => {
      el.onclick = () => speakNo(el.dataset.readSpeak);
    });
    root.querySelectorAll(".word-tok").forEach(el => {
      el.onclick = () => {
        const entry = state.knownForms.get(el.dataset.lemma.toLowerCase());
        if (entry) openWordDrawer(entry);
      };
    });
    root.querySelectorAll(".quiz-choice").forEach(el => {
      el.onclick = () => {
        state.quizAnswers[el.dataset.qid] = el.dataset.qopt;
        renderReading(root);
      };
    });
    const checkBtn = document.getElementById("btnCheckTextQuiz");
    if (checkBtn) {
      checkBtn.onclick = async () => {
        const res = await api(`/api/texts/${encodeURIComponent(tx.id)}/submit`, {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({user_id: state.userId, answers: state.quizAnswers}),
        });
        if (res) {
          (res.results || []).filter(r => !r.correct).forEach(r => {
            addMistake({key: `r_${r.id}`, label: tx.title, tr: `Ответ: ${r.answer}`});
          });
          tgHaptic(res.passed ? "light" : "medium");
          state.quizResult = res;
          if (res.progress) state.progress = res.progress;
          renderLevels();
          renderReading(root);
        }
      };
    }
    const nextBtn = document.getElementById("btnNextText");
    if (nextBtn) {
      nextBtn.onclick = () => {
        state.selectedTextId = state.quizResult.next_text_id;
        state.quizAnswers = {};
        state.quizResult = null;
        renderReading(root);
        window.scrollTo({top: 0, behavior: "smooth"});
      };
    }
    const retryBtn = document.getElementById("btnRetryQuiz");
    if (retryBtn) {
      retryBtn.onclick = () => {
        state.quizAnswers = {};
        state.quizResult = null;
        renderReading(root);
      };
    }
    const fm = document.getElementById("fontMinusBtn");
    const fp = document.getElementById("fontPlusBtn");
    const applyFont = (delta) => {
      const cur = Number(localStorage.getItem("norsk_read_size") || "16");
      const next = Math.max(13, Math.min(26, cur + delta));
      localStorage.setItem("norsk_read_size", String(next));
      const rb = document.getElementById("readerBody");
      if (rb) rb.style.fontSize = `${next}px`;
    };
    if (fm) fm.onclick = () => applyFont(-2);
    if (fp) fp.onclick = () => applyFont(2);
    return;
  }

  // Numbered list view of all 20 texts for the active level
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:10px;">${t("navRead")} · ${state.level} (${texts.length})</div>
    <div class="text-grid">
      ${texts.map((tx, i) => {
        const isDone = readSet.has(tx.id);
        return `
          <button class="text-tile ${isDone ? "done" : ""}" data-open-text="${esc(tx.id)}">
            <div style="display:flex;align-items:center;gap:10px;min-width:0;">
              <span class="text-num">#${i + 1}</span>
              <div style="min-width:0;">
                <div style="font-size:13.5px;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(tx.title)}</div>
                <div style="font-size:11px;color:#94a3b8;margin-top:2px;">${(tx.questions || []).length} Q · ${esc(tx.level)}</div>
              </div>
            </div>
            <span style="font-size:15px;">${isDone ? "✅" : "→"}</span>
          </button>`;
      }).join("")}
    </div>
  `;
  root.querySelectorAll("[data-open-text]").forEach(btn => {
    btn.onclick = () => {
      state.selectedTextId = btn.dataset.openText;
      state.quizAnswers = {};
      state.quizResult = null;
      renderReading(root);
      window.scrollTo({top: 0, behavior: "smooth"});
    };
  });
}

async function renderGrammar(root) {
  const lessons = await api(`/api/grammar?level=${encodeURIComponent(state.level)}`) || [];

  root.innerHTML = `
    <div class="card" style="padding:12px;">
      <input class="search-input" style="width:100%;" id="grammarSearchInp" value="${esc(state.grammarQuery || "")}" placeholder="Умный поиск правила: -et, seg, sin, som, derfor, fordi, om..." />
    </div>
    <div class="section-lbl" style="margin-bottom:10px;" id="grammarCountLbl"></div>
    <div id="grammarList"></div>
  `;

  function paintGrammarList() {
    const doneSet = new Set(state.progress?.completed_grammar_ids || []);
    const q = (state.grammarQuery || "").trim().toLowerCase();
    const filtered = q ? lessons.filter(g => JSON.stringify(g).toLowerCase().includes(q)) : lessons;
    document.getElementById("grammarCountLbl").textContent = `${t("grammarTitle")} (${filtered.length})`;
    const listEl = document.getElementById("grammarList");
    listEl.innerHTML = filtered.map(g => {
      const isDone = doneSet.has(g.id);
      return `
        <div class="card">
          <div class="card-head">
            <div class="card-title">${esc(g.title[state.lang] || g.title.en)}</div>
            <span class="badge">${esc(g.level)}</span>
          </div>
          <p class="card-sub" style="font-size:13.8px;color:#e2e8f0;white-space:pre-line;">${esc(g.rule[state.lang] || g.rule.en)}</p>
          ${(g.examples || []).map(ex => `
            <div class="example-box">
              <div>
                <div class="example-no">${esc(ex.no)}</div>
                <div class="example-tr">${esc(ex[state.lang] || ex.en)}</div>
              </div>
              <button class="btn ghost" data-gspeak="${esc(ex.no)}">🔊</button>
            </div>
          `).join("")}
          <div style="margin-top:12px;display:flex;justify-content:flex-end;">
            <button class="btn ${isDone ? "done" : "primary"}" data-done-grammar="${esc(g.id)}">${isDone ? t("grammarDone") : t("markDone")}</button>
          </div>
        </div>
      `;
    }).join("") || `<div class="empty">${t("noResults")}</div>`;

    listEl.querySelectorAll("[data-gspeak]").forEach(b => {
      b.onclick = () => speakNo(b.dataset.gspeak);
    });
    listEl.querySelectorAll("[data-done-grammar]").forEach(btn => {
      btn.onclick = async () => {
        const res = await api("/api/progress/grammar", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({user_id: state.userId, grammar_id: btn.dataset.doneGrammar}),
        });
        if (res?.progress) {
          state.progress = res.progress;
          renderLevels();
          paintGrammarList();
        }
      };
    });
  }

  paintGrammarList();
  const gs = document.getElementById("grammarSearchInp");
  gs.oninput = () => {
    state.grammarQuery = gs.value;
    clearTimeout(window._gsT);
    window._gsT = setTimeout(paintGrammarList, 120);
  };
}

async function renderPractice(root) {
  const packs = await api(`/api/practice-packs?level=${encodeURIComponent(state.level)}&user_id=${encodeURIComponent(state.userId)}`) || [];

  // Open pack view (10 questions with MCQ + writing + 75% pass unlock)
  if (state.selectedPackId) {
    const pack = packs.find(p => p.id === state.selectedPackId);
    if (!pack) { state.selectedPackId = null; return renderPractice(root); }
    const questions = pack.questions || [];
    const resMap = new Map(((state.packResult?.results) || []).map(r => [r.id, r]));

    const qHtml = questions.map((q, qi) => {
      const r = resMap.get(q.id);
      const cls = r ? (r.correct ? "q-ok" : "q-err") : "";
      const chosen = state.packAnswers[q.id] || "";
      const inputHtml = q.type === "mcq"
        ? (q.options || []).map(opt => `
            <div class="quiz-choice ${chosen === opt ? "selected" : ""}" data-pqid="${esc(q.id)}" data-pqopt="${esc(opt)}">
              <span>${chosen === opt ? "●" : "○"}</span>
              <span>${esc(opt)}</span>
            </div>`).join("")
        : `<input class="search-input" style="width:100%;margin-top:8px;" data-pwrite="${esc(q.id)}" value="${esc(chosen)}" placeholder="${t("typePh")}" />`;
      const fbHtml = r
        ? (r.correct
          ? `<div class="feedback ok" style="margin-top:8px;">✅ ${t("correct")}</div>`
          : `<div class="feedback err" style="margin-top:8px;"><strong>${t("wrongPrefix")}</strong> <code>${esc(r.answer)}</code><div style="margin-top:4px;">${esc(r.explanation[state.lang] || r.explanation.en)}</div>${(r.examples || []).length ? `<ul>${r.examples.map(e => `<li>${esc(e)}</li>`).join("")}</ul>` : ""}</div>`)
        : "";
      return `
        <div class="quiz-q ${cls}">
          <div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start;">
            <div style="font-size:13.5px;font-weight:700;color:#fff;">${qi + 1}. ${esc(q.prompt[state.lang] || q.prompt.en)}</div>
            <span class="badge ${esc(q.difficulty)}">${esc(q.difficulty)}</span>
          </div>
          ${inputHtml}
          ${fbHtml}
        </div>`;
    }).join("");

    let banner = "";
    if (state.packResult) {
      const r = state.packResult;
      banner = `
        <div class="card" style="border-color:${r.passed ? "rgba(52,211,153,0.55)" : "rgba(251,113,133,0.55)"};">
          <div style="font-size:16px;font-weight:800;color:${r.passed ? "#6ee7b7" : "#fda4af"};">
            ${r.passed ? "🎉" : "⚠️"} ${r.score}/${r.total} (${r.percent}%) — ${r.passed ? t("passText") : t("failText")}
          </div>
          <div class="result-actions">
            ${r.passed && r.next_pack_id ? `<button class="btn primary" id="btnNextPack">${t("nextText").replace("текст", "задание").replace("Text", "Pack")}</button>` : ""}
            <button class="btn" id="btnRetryPack">${t("retryQuiz")}</button>
          </div>
        </div>`;
    }

    root.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div>
            <div class="card-title">#${pack.order} · ${esc(pack.title[state.lang] || pack.title.en)}</div>
            <div class="card-sub">${esc(pack.level)} · ${questions.length} Q · 75%+</div>
          </div>
          <span class="badge ${esc(pack.difficulty)}">${esc(pack.difficulty)}</span>
        </div>
      </div>
      ${banner}
      <div class="card">
        ${qHtml}
        <button class="btn primary" style="width:100%;margin-top:12px;" id="btnSubmitPack">${t("checkQuiz")}</button>
      </div>
    `;

    root.querySelectorAll("[data-pqid]").forEach(el => {
      el.onclick = () => {
        state.packAnswers[el.dataset.pqid] = el.dataset.pqopt;
        renderPractice(root);
      };
    });
    root.querySelectorAll("[data-pwrite]").forEach(inp => {
      inp.oninput = () => { state.packAnswers[inp.dataset.pwrite] = inp.value; };
    });
    document.getElementById("btnSubmitPack").onclick = async () => {
      const res = await api(`/api/practice-packs/${encodeURIComponent(pack.id)}/submit`, {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({user_id: state.userId, answers: state.packAnswers}),
      });
      if (res) {
        (res.results || []).filter(r => !r.correct).forEach(r => {
          addMistake({key: `p_${r.id}`, label: pack.title[state.lang] || pack.title.en, tr: `Ответ: ${r.answer}`});
        });
        tgHaptic(res.passed ? "light" : "medium");
        state.packResult = res;
        renderPractice(root);
        window.scrollTo({top: 0, behavior: "smooth"});
      }
    };
    const nextBtn = document.getElementById("btnNextPack");
    if (nextBtn) {
      nextBtn.onclick = () => {
        state.selectedPackId = state.packResult.next_pack_id;
        state.packAnswers = {};
        state.packResult = null;
        renderPractice(root);
        window.scrollTo({top: 0, behavior: "smooth"});
      };
    }
    const retryBtn = document.getElementById("btnRetryPack");
    if (retryBtn) {
      retryBtn.onclick = () => {
        state.packAnswers = {};
        state.packResult = null;
        renderPractice(root);
      };
    }
    return;
  }

  // Progressive 10-pack list view (Easy -> Medium -> Hard, locked until previous >= 75%)
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:10px;">${t("practiceTitle")} · ${state.level} (${packs.length})</div>
    <div class="text-grid">
      ${packs.map(p => `
        <button class="text-tile ${p.passed ? "done" : ""}" style="${!p.unlocked ? "opacity:0.55;cursor:not-allowed;" : ""}" data-open-pack="${esc(p.id)}" data-unlocked="${p.unlocked ? "1" : "0"}">
          <div style="display:flex;align-items:center;gap:10px;min-width:0;">
            <span class="text-num">#${p.order}</span>
            <div style="min-width:0;">
              <div style="font-size:13.5px;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(p.title[state.lang] || p.title.en)}</div>
              <div style="display:flex;gap:6px;align-items:center;margin-top:3px;">
                <span class="badge ${esc(p.difficulty)}" style="font-size:10px;padding:2px 7px;">${esc(p.difficulty)}</span>
                <span style="font-size:11px;color:#94a3b8;">${(p.questions || []).length} Q${p.best_percent ? ` · ${p.best_percent}%` : ""}</span>
              </div>
            </div>
          </div>
          <span style="font-size:15px;">${p.passed ? "✅" : (!p.unlocked ? "🔒" : "→")}</span>
        </button>`).join("")}
    </div>
  `;
  root.querySelectorAll("[data-open-pack]").forEach(btn => {
    btn.onclick = () => {
      if (btn.dataset.unlocked !== "1") {
        showToast(t("failText"));
        return;
      }
      state.selectedPackId = btn.dataset.openPack;
      state.packAnswers = {};
      state.packResult = null;
      renderPractice(root);
      window.scrollTo({top: 0, behavior: "smooth"});
    };
  });
}

async function renderVerbs(root) {
  const data = await api(`/api/verbs?level=${encodeURIComponent(state.level)}&q=`);
  const guide = data?.tense_guide || [];
  const allVerbs = data?.verbs || [];

  const guideHtml = guide.map(g => `
    <div class="card" style="padding:14px 16px;">
      <div class="card-title" style="font-size:15px;color:#7dd3fc;">${esc(g.title)}</div>
      <div class="card-sub" style="color:#e2e8f0;font-size:13px;margin-top:4px;">${esc(g.usage[state.lang] || g.usage.en)}</div>
      <div class="example-box" style="margin-top:8px;">
        <div class="example-no">${esc(g.example)}</div>
        <button class="btn ghost" data-vspeak="${esc(g.example)}">🔊</button>
      </div>
    </div>
  `).join("");

  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:8px;">${t("tenseGuideTitle")}</div>
    ${guideHtml}
    <div class="card" style="margin-top:12px;">
      <div class="card-head" style="margin-bottom:8px;">
        <div class="card-title" style="font-size:15px;">⏱ Preteritum vs Perfektum</div>
        <button class="btn" style="padding:5px 10px;font-size:11.5px;" id="toggleMarkerQuizBtn">${window._showMarkerQuiz ? "▾" : "▸"}</button>
      </div>
      <div id="markerQuizBox" style="display:${window._showMarkerQuiz ? "block" : "none"};"></div>
    </div>
    <div class="section-lbl" style="margin:18px 0 8px;" id="verbsCountLbl"></div>
    <div class="card">
      <input class="search-input" style="width:100%;margin-bottom:8px;" id="verbInput" value="${esc(state.verbQuery)}" placeholder="${t("verbSearchPh")}" />
      <div class="diff-row" style="margin:0;">
        ${[["all", t("chipAll")],["refl", t("chipRefl")],["prep", t("chipPhrasal")]].map(([k,l]) => `<button class="lvl-btn ${(state.verbChip || "all") === k ? "active" : ""}" style="padding:5px 10px;font-size:11.5px;" data-vchip="${k}">${esc(l)}</button>`).join("")}
      </div>
    </div>
    <div id="verbList"></div>
  `;

  function paintMarkerQuiz() {
    const box = document.getElementById("markerQuizBox");
    if (!box) return;
    const qs = [
      { s: "I går ___ jeg en god film.", marker: "i går", opts: ["så", "har sett"], ans: "så", note: "Preteritum (завершённое прошлое)" },
      { s: "Jeg ___ aldri ___ i Tromsø.", marker: "aldri", opts: ["var", "har vært"], ans: "har vært", note: "Perfektum (жизненный опыт)" },
      { s: "I 2022 ___ vi til Oslo.", marker: "i 2022", opts: ["flyttet", "har flyttet"], ans: "flyttet", note: "Preteritum (конкретный год)" },
      { s: "Hun ___ her siden mandag.", marker: "siden mandag", opts: ["jobbet", "har jobbet"], ans: "har jobbet", note: "Perfektum (длится до сейчас)" },
      { s: "I dag ___ jeg tre kopper kaffe.", marker: "i dag", opts: ["drakk", "har drukket"], ans: "har drukket", note: "Perfektum (период не закончен)" },
      { s: "For to år siden ___ han eksamen.", marker: "for to år siden", opts: ["tok", "har tatt"], ans: "tok", note: "Preteritum (точка в прошлом)" },
      { s: "Vi ___ akkurat ___ middag.", marker: "akkurat", opts: ["spiste", "har spist"], ans: "har spist", note: "Perfektum (только что)" },
      { s: "Da jeg var barn, ___ vi i Bergen.", marker: "da jeg var barn", opts: ["bodde", "har bodd"], ans: "bodde", note: "Preteritum (закрытый период)" },
    ];
    window._mqIdx = window._mqIdx || 0;
    const cur = qs[window._mqIdx % qs.length];
    box.innerHTML = `
      <div style="font-size:11.5px;color:var(--accent);font-weight:700;margin-bottom:4px;">${t("mqMarker")}: «${esc(cur.marker)}» (${(window._mqIdx % qs.length) + 1}/${qs.length})</div>
      <div style="font-size:14.5px;font-weight:700;margin-bottom:10px;">${esc(cur.s)}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        ${cur.opts.map(o => `<button class="btn" data-mq-opt="${esc(o)}">${esc(o)}</button>`).join("")}
      </div>
      <div id="mqFeedback" style="margin-top:8px;font-size:12.5px;"></div>
    `;
    box.querySelectorAll("[data-mq-opt]").forEach(btn => {
      btn.onclick = () => {
        const fb = document.getElementById("mqFeedback");
        const ok = btn.dataset.mqOpt === cur.ans;
        tgHaptic(ok ? "light" : "medium");
        if (ok) {
          fb.innerHTML = `<div class="feedback ok">✅ ${esc(cur.ans)} — ${esc(cur.note)}</div>`;
          setTimeout(() => { window._mqIdx = (window._mqIdx + 1) % qs.length; paintMarkerQuiz(); }, 850);
        } else {
          fb.innerHTML = `<div class="feedback err">❌ ${esc(cur.ans)} — ${esc(cur.note)}</div>`;
        }
      };
    });
  }
  const tmq = document.getElementById("toggleMarkerQuizBtn");
  if (tmq) {
    tmq.onclick = () => {
      window._showMarkerQuiz = !window._showMarkerQuiz;
      const box = document.getElementById("markerQuizBox");
      box.style.display = window._showMarkerQuiz ? "block" : "none";
      tmq.textContent = window._showMarkerQuiz ? "▾" : "▸";
      if (window._showMarkerQuiz) paintMarkerQuiz();
    };
  }
  if (window._showMarkerQuiz) paintMarkerQuiz();

  function paintVerbList() {
    const q = (state.verbQuery || "").trim().toLowerCase();
    const vchip = state.verbChip || "all";
    const verbs = allVerbs.filter(v => {
      if (vchip === "refl" && !v.lemma.includes("seg")) return false;
      if (vchip === "prep" && !v.lemma.includes(" ")) return false;
      if (!q) return true;
      return v.lemma.toLowerCase().includes(q) ||
        Object.values(v.forms || {}).some(f => String(f).toLowerCase().includes(q)) ||
        Object.values(v.translations || {}).some(tr => String(tr).toLowerCase().includes(q));
    });
    document.getElementById("verbsCountLbl").textContent = `${t("verbsListTitle")} (${verbs.length})`;
    const listEl = document.getElementById("verbList");
    listEl.innerHTML = verbs.map(v => {
      const isStar = state.starredSet.has(v.lemma.toLowerCase());
      const f = v.forms || {};
      const ex = (v.examples || [])[0];
      return `
        <div class="card">
          <div class="card-head">
            <div>
              <div><span class="dict-word">${esc(displayLemma(v))}</span><span class="dict-ipa">${esc(v.ipa)}</span></div>
              <div class="dict-tr">${esc(v.translations[state.lang] || v.translations.en)} · <span class="badge">${esc(v.level)}</span></div>
            </div>
            <div style="display:flex;gap:8px;align-items:center;">
              <button class="btn ghost" data-speak="${esc(v.lemma)}">🔊</button>
              <button class="star-btn ${isStar ? "active" : ""}" data-star="${esc(v.lemma)}">${isStar ? "★" : "☆"}</button>
            </div>
          </div>
          <div class="verb-forms">
            <div class="form-pill"><div class="k">Infinitiv</div><div class="v">${esc(f.infinitiv || "-")}</div></div>
            <div class="form-pill"><div class="k">Presens</div><div class="v">${esc(f.presens || "-")}</div></div>
            <div class="form-pill"><div class="k">Preteritum</div><div class="v">${esc(f.preteritum || "-")}</div></div>
            <div class="form-pill"><div class="k">Perfektum</div><div class="v">${esc(f.perfektum || "-")}</div></div>
          </div>
          ${v.contexts ? `<div class="card-sub" style="font-size:12.6px;margin-top:4px;">${esc(v.contexts[state.lang] || v.contexts.en)}</div>` : ""}
          ${ex ? `
            <div class="example-box">
              <div>
                <div class="example-no">${esc(ex.no)}</div>
                <div class="example-tr">${esc(ex[state.lang] || ex.en)}</div>
              </div>
              <button class="btn ghost" data-speak="${esc(ex.no)}">🔊</button>
            </div>` : ""}
        </div>`;
    }).join("") || `<div class="empty">${t("noResults")}</div>`;

    listEl.querySelectorAll("[data-speak]").forEach(b => {
      b.onclick = (e) => { e.stopPropagation(); speakNo(b.dataset.speak); };
    });
    listEl.querySelectorAll("[data-star]").forEach(b => {
      b.onclick = async (e) => {
        e.stopPropagation();
        const res = await api("/api/starred/toggle", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({user_id: state.userId, lemma: b.dataset.star}),
        });
        if (res) {
          if (res.starred) state.starredSet.add(res.lemma.toLowerCase());
          else state.starredSet.delete(res.lemma.toLowerCase());
          paintVerbList();
        }
      };
    });
  }

  root.querySelectorAll("[data-vspeak]").forEach(b => { b.onclick = () => speakNo(b.dataset.vspeak); });
  paintVerbList();
  const inp = document.getElementById("verbInput");
  inp.oninput = () => {
    clearTimeout(window._verbTimer);
    window._verbTimer = setTimeout(() => { state.verbQuery = inp.value; paintVerbList(); }, 120);
  };
  root.querySelectorAll("[data-vchip]").forEach(btn => {
    btn.onclick = () => {
      state.verbChip = btn.dataset.vchip;
      root.querySelectorAll("[data-vchip]").forEach(b => b.classList.toggle("active", b.dataset.vchip === state.verbChip));
      paintVerbList();
    };
  });
}

async function renderDictionary(root) {
  root.innerHTML = `
    <div class="card">
      <div class="search-row" style="margin-bottom:8px;">
        <input class="search-input" id="dictInput" value="${esc(state.dictQuery)}" placeholder="${t("searchPh")}" />
        <select class="dir-select" id="dictDir">
          <option value="auto" ${state.dictDir === "auto" ? "selected" : ""}>${t("dirAuto")}</option>
          <option value="no" ${state.dictDir === "no" ? "selected" : ""}>${t("dirNo")}</option>
          <option value="from" ${state.dictDir === "from" ? "selected" : ""}>${t("dirFrom")}</option>
        </select>
      </div>
      <div class="diff-row" style="margin:0;">
        ${[["all", t("chipAll")],["top500", t("dChipTop")],["noun", t("dChipNoun")],["verb", t("dChipVerb")],["adj", t("dChipAdj")],["conn", t("dChipConn")],["unstar", t("dChipUnstar")]].map(([k,l]) => `<button class="lvl-btn ${(state.dictChip || "all") === k ? "active" : ""}" style="padding:5px 10px;font-size:11.5px;" data-dchip="${k}">${esc(l)}</button>`).join("")}
      </div>
    </div>
    <div id="dictList"></div>
  `;

  async function paintDictList() {
    const listEl = document.getElementById("dictList");
    if (!listEl) return;
    const items = await api(
      `/api/dictionary/search?q=${encodeURIComponent(state.dictQuery)}&lang=${state.lang}&direction=${state.dictDir}`
    );
    const chip = state.dictChip || "all";
    const filtered = (items || []).filter(w => {
      const pos = String(w.pos || "").toLowerCase();
      if (chip === "top500") return w.freq === "top-500";
      if (chip === "noun") return pos.includes("substantiv");
      if (chip === "verb") return pos === "verb" || pos.includes("fraseverb");
      if (chip === "adj") return pos.includes("adjektiv");
      if (chip === "conn") return pos.includes("konjunksjon") || pos.includes("subjunksjon") || pos.includes("adverb") || pos.includes("uttrykk");
      if (chip === "unstar") return !state.starredSet.has(w.lemma.toLowerCase());
      return true;
    });
    let liveSuggestions = [];
    if (state.dictQuery.trim().length >= 2 && filtered.length === 0 && state.dictDir !== "from") {
      const live = await api(`/api/dictionary/ordbokene?q=${encodeURIComponent(state.dictQuery.trim())}`);
      liveSuggestions = live?.suggestions || [];
    }

    listEl.innerHTML = filtered.length ? filtered.map(w => {
      const isStar = state.starredSet.has(w.lemma.toLowerCase());
      return `
        <div class="dict-item" data-lemma="${esc(w.lemma)}">
          <div>
            <div><span class="dict-word">${esc(displayLemma(w))}</span><span class="dict-ipa">${esc(w.ipa)}</span></div>
            <div class="dict-tr">${esc(w.translations[state.lang] || w.translations.en)} · <span class="badge">${esc(w.level)}</span>${w.freq ? ` <span class="badge" style="background:rgba(16,185,129,0.14);color:#6ee7b7;border-color:rgba(52,211,153,0.35);">${esc(w.freq)}</span>` : ""}</div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;">
            <button class="btn ghost" data-speak="${esc(w.lemma)}">🔊</button>
            <button class="star-btn ${isStar ? "active" : ""}" data-star="${esc(w.lemma)}">${isStar ? "★" : "☆"}</button>
          </div>
        </div>`;
    }).join("") : liveSuggestions.length ? `
      <div class="card">
        <div class="card-title" style="font-size:14px;color:#7dd3fc;margin-bottom:8px;">${t("extSearchLbl")}</div>
        ${liveSuggestions.map(s => `
          <div class="dict-item" style="cursor:default;">
            <div><span class="dict-word">${esc(s.word)}</span> <span class="badge">${esc(s.match)}</span></div>
            <div style="display:flex;gap:8px;">
              <button class="btn ghost" data-speak="${esc(s.word)}">🔊</button>
            </div>
          </div>`).join("")}
      </div>` : `<div class="empty">${t("noResults")}</div>`;

    listEl.querySelectorAll("[data-speak]").forEach(b => {
      b.onclick = (e) => { e.stopPropagation(); speakNo(b.dataset.speak); };
    });
    listEl.querySelectorAll("[data-star]").forEach(b => {
      b.onclick = async (e) => {
        e.stopPropagation();
        const res = await api("/api/starred/toggle", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({user_id: state.userId, lemma: b.dataset.star}),
        });
        if (res) {
          if (res.starred) state.starredSet.add(res.lemma.toLowerCase());
          else state.starredSet.delete(res.lemma.toLowerCase());
          paintDictList();
        }
      };
    });
    listEl.querySelectorAll(".dict-item[data-lemma]").forEach(el => {
      el.onclick = () => {
        const entry = state.knownForms.get(el.dataset.lemma.toLowerCase());
        if (entry) openWordDrawer(entry);
      };
    });
  }

  await paintDictList();
  const inp = document.getElementById("dictInput");
  inp.oninput = () => {
    clearTimeout(window._dictTimer);
    window._dictTimer = setTimeout(() => { state.dictQuery = inp.value; paintDictList(); }, 180);
  };
  document.getElementById("dictDir").onchange = (e) => {
    state.dictDir = e.target.value;
    paintDictList();
  };
  root.querySelectorAll("[data-dchip]").forEach(btn => {
    btn.onclick = () => {
      state.dictChip = btn.dataset.dchip;
      root.querySelectorAll("[data-dchip]").forEach(b => b.classList.toggle("active", b.dataset.dchip === state.dictChip));
      paintDictList();
    };
  });
}

async function renderSaved(root) {
  const [starred, stats] = await Promise.all([
    api(`/api/starred?user_id=${encodeURIComponent(state.userId)}`),
    api(`/api/stats?user_id=${encodeURIComponent(state.userId)}`),
  ]);

  const list = starred || [];
  const srs = JSON.parse(localStorage.getItem("norsk_srs") || "{}");
  const dueList = list.filter(w => !srs[w.lemma.toLowerCase()] || srs[w.lemma.toLowerCase()] <= Date.now());
  const deck = dueList.length ? dueList : list;

  // SRS Flashcard Trainer Mode (Flip / Type)
  if (window._srsMode && list.length) {
    const idx = (window._srsIdx || 0) % deck.length;
    const w = deck[idx];
    const flipped = Boolean(window._srsFlipped);
    const typeMode = Boolean(window._srsTypeMode);
    const ex = (w.examples || [])[0];
    const forms = Object.entries(w.forms || {}).map(([k, v]) => `<span class="badge">${esc(k)}: ${esc(v)}</span>`).join(" ");
    root.innerHTML = `
      <div class="card" style="text-align:center;padding:28px 20px;">
        <div class="progress-track" style="margin-bottom:14px;"><div class="progress-fill" style="width:${Math.round(((idx + 1) / deck.length) * 100)}%"></div></div>
        <div style="display:flex;justify-content:center;gap:6px;margin-bottom:12px;">
          <button class="lvl-btn ${!typeMode ? "active" : ""}" id="srsModeFlip">${t("srsFlip")}</button>
          <button class="lvl-btn ${typeMode ? "active" : ""}" id="srsModeType">${t("srsType")}</button>
        </div>
        <div class="card-sub" style="margin-bottom:10px;">SRS · ${idx + 1} / ${deck.length} · ${dueList.length ? `due: ${dueList.length}` : "all reviewed"} · ${esc(w.level)}</div>
        ${typeMode ? `
          <div style="font-size:24px;font-weight:800;color:#7dd3fc;margin:8px 0 12px;">${esc(w.translations[state.lang] || w.translations.en)}</div>
          <div class="search-row" style="justify-content:center;">
            <input class="search-input" id="srsTypeInp" placeholder="${t("srsTypePh")}" />
            <button class="btn primary" id="srsTypeCheck">${t("checkBtn")}</button>
          </div>
          <div id="srsTypeFb"></div>
          <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:16px;">
            <button class="btn" style="border-color:#fb7185;color:#fda4af;" data-srs="0">${t("srsForgot")}</button>
            <button class="btn" style="border-color:#fbbf24;color:#fde68a;" data-srs="1">${t("srsHard")}</button>
            <button class="btn primary" data-srs="4">${t("srsKnow")}</button>
          </div>
        ` : `
          <div style="font-size:32px;font-weight:800;color:#fff;">${esc(displayLemma(w))}</div>
          <div class="dict-ipa" style="margin:6px 0 14px;display:block;">${esc(w.ipa)}</div>
          <button class="btn ghost" id="srsSpeak">${t("listen")}</button>
          ${flipped ? `
            <div style="margin:18px 0 10px;font-size:20px;font-weight:700;color:#7dd3fc;">${esc(w.translations[state.lang] || w.translations.en)}</div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;justify-content:center;margin-bottom:12px;">${forms}</div>
            ${ex ? `<div class="example-box" style="text-align:left;"><div><div class="example-no">${esc(ex.no)}</div><div class="example-tr">${esc(ex[state.lang] || ex.en)}</div></div></div>` : ""}
            <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:16px;">
              <button class="btn" style="border-color:#fb7185;color:#fda4af;" data-srs="0">${t("srsForgot")}</button>
              <button class="btn" style="border-color:#fbbf24;color:#fde68a;" data-srs="1">${t("srsHard")}</button>
              <button class="btn primary" data-srs="4">${t("srsKnow")}</button>
            </div>` : `
            <button class="btn primary" style="width:100%;margin-top:18px;" id="srsFlip">${t("srsShow")}</button>`}
        `}
        <button class="btn" style="margin-top:12px;" id="srsExit">${t("srsBackList")}</button>
      </div>`;
    const sp = document.getElementById("srsSpeak");
    if (sp) sp.onclick = () => speakNo(w.lemma);
    document.getElementById("srsModeFlip").onclick = () => { window._srsTypeMode = false; window._srsFlipped = false; renderSaved(root); };
    document.getElementById("srsModeType").onclick = () => { window._srsTypeMode = true; renderSaved(root); };
    document.getElementById("srsExit").onclick = () => { window._srsMode = false; renderSaved(root); };
    const fb = document.getElementById("srsFlip");
    if (fb) fb.onclick = () => { window._srsFlipped = true; renderSaved(root); };
    const tc = document.getElementById("srsTypeCheck");
    if (tc) {
      const checkType = () => {
        const val = document.getElementById("srsTypeInp").value.trim().toLowerCase();
        const fullDisp = displayLemma(w).toLowerCase();
        const ok = val === w.lemma.toLowerCase() || val === fullDisp;
        tgHaptic(ok ? "light" : "medium");
        document.getElementById("srsTypeFb").innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? `✅ ${t("srsOk")}` : `❌ ${t("srsRight")} <code>${esc(displayLemma(w))}</code>`} (${esc(w.ipa)})</div>`;
        if (ok) speakNo(w.lemma);
      };
      tc.onclick = checkType;
      document.getElementById("srsTypeInp").onkeydown = (e) => { if (e.key === "Enter") checkType(); };
    }
    root.querySelectorAll("[data-srs]").forEach(b => {
      b.onclick = () => {
        const days = Number(b.dataset.srs);
        srs[w.lemma.toLowerCase()] = Date.now() + days * 86400000;
        localStorage.setItem("norsk_srs", JSON.stringify(srs));
        tgHaptic(days > 0 ? "light" : "medium");
        window._srsIdx = (window._srsIdx || 0) + 1;
        window._srsFlipped = false;
        renderSaved(root);
      };
    });
    return;
  }

  root.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi"><div class="val">${stats?.starred_count ?? 0}</div><div class="lbl">${t("kpiSaved")}</div></div>
      <div class="kpi"><div class="val">${stats?.accuracy ?? 0}%</div><div class="lbl">${t("kpiAcc")}</div></div>
      <div class="kpi"><div class="val">${stats?.dictionary_size ?? 0}</div><div class="lbl">${t("kpiDict")}</div></div>
    </div>
    ${list.length ? `<div style="display:flex;gap:8px;margin-bottom:12px;"><button class="btn primary" style="flex:1;" id="startSrsBtn">${t("srsStart")} (${dueList.length}/${list.length})</button><button class="btn" id="resetSrsBtn" title="Reset SRS">↺</button></div>` : ""}
    ${list.length ? list.map(w => `
      <div class="dict-item" data-lemma="${esc(w.lemma)}">
        <div>
          <div><span class="dict-word">${esc(displayLemma(w))}</span><span class="dict-ipa">${esc(w.ipa)}</span></div>
          <div class="dict-tr">${esc(w.translations[state.lang] || w.translations.en)} · ${esc(w.pos)} · <span class="badge">${esc(w.level)}</span></div>
        </div>
        <button class="btn ghost" data-speak="${esc(w.lemma)}">🔊</button>
      </div>
    `).join("") : `<div class="card"><div class="empty">${t("noSaved")}</div></div>`}
  `;
  const srsBtn = document.getElementById("startSrsBtn");
  if (srsBtn) srsBtn.onclick = () => { window._srsMode = true; window._srsIdx = 0; window._srsFlipped = false; renderSaved(root); };
  const resetSrsBtn = document.getElementById("resetSrsBtn");
  if (resetSrsBtn) resetSrsBtn.onclick = () => { localStorage.removeItem("norsk_srs"); window._srsIdx = 0; window._srsFlipped = false; showToast(t("srsResetOk")); renderSaved(root); };
  root.querySelectorAll("[data-speak]").forEach(b => {
    b.onclick = (e) => { e.stopPropagation(); speakNo(b.dataset.speak); };
  });
  root.querySelectorAll(".dict-item").forEach(el => {
    el.onclick = () => {
      const entry = state.knownForms.get(el.dataset.lemma.toLowerCase());
      if (entry) openWordDrawer(entry);
    };
  });
}

function switchTab(tab) {
  stopAudio();
  clearInterval(window._examTimer);
  clearInterval(window._sprintTimer);
  state.tab = tab;
  state.selectedTextId = null;
  state.selectedPackId = null;
  state.packAnswers = {};
  state.packResult = null;
  state.quizAnswers = {};
  state.quizResult = null;
  renderProgress();
  renderTab();
}

function updateTopBackButton() {
  const backBtn = document.getElementById("backHomeBtn");
  const logo = document.getElementById("brandLogo");
  if (!backBtn || !logo) return;
  const isHome = state.tab === "home";
  backBtn.style.display = isHome ? "none" : "inline-flex";
  logo.style.display = isHome ? "grid" : "none";
  try {
    const tgBack = window.Telegram?.WebApp?.BackButton;
    if (tgBack) {
      if (isHome) tgBack.hide();
      else tgBack.show();
    }
  } catch {}
}

async function renderHome(root) {
  const home = await api(`/api/home?user_id=${encodeURIComponent(state.userId)}`);
  if (home?.progress) state.progress = home.progress;
  const streak = home?.streak || {streak_days: 0, last_7_days: []};
  const stats = home?.stats || {starred_count: 0, accuracy: 0, dictionary_size: 101};
  const byLv = home?.progress?.by_level || {};
  const totals = Object.values(byLv).reduce((acc, lv) => ({
    td: acc.td + (lv.texts_done || 0), tt: acc.tt + (lv.texts_total || 0),
    gd: acc.gd + (lv.grammar_done || 0), gt: acc.gt + (lv.grammar_total || 0),
    ed: acc.ed + (lv.exercises_done || 0), et: acc.et + (lv.exercises_total || 0),
  }), {td: 0, tt: 0, gd: 0, gt: 0, ed: 0, et: 0});

  const greetingText = state.user ? `${t("homeHi")}, ${state.user.name}!` : `${t("homeHi")}!`;
  const readSetHome = new Set(home?.progress?.read_text_ids || []);
  const lvTextsHome = await api(`/api/texts?level=${encodeURIComponent(state.level)}`) || [];
  const nextUnread = lvTextsHome.find(x => !readSetHome.has(x.id));
  window._continueTextId = nextUnread ? nextUnread.id : null;
  const continueLbl = nextUnread ? `▶ ${t("continueBtn")}: ${esc(nextUnread.title)} →` : `▶ ${t("navRead")}: ${state.level} →`;
  const weekHtml = (streak.last_7_days || []).map(d => `
    <div class="day-pill ${d.active ? "active" : ""}">
      <div>${d.label}</div>
      <div style="margin-top:3px;font-size:12px;">${d.active ? "🔥" : "·"}</div>
    </div>
  `).join("");

  root.innerHTML = `
    <div class="hero-streak">
      <div>
        <div style="font-size:13px;color:#fde68a;font-weight:700;">${greetingText}</div>
        <div style="display:flex;align-items:baseline;gap:10px;margin:6px 0 4px;">
          <span class="streak-num">🔥 ${streak.streak_days}</span>
          <span style="font-size:16px;font-weight:700;color:#fef3c7;">${t("homeStreak")}</span>
        </div>
        <div style="font-size:12px;color:#e2e8f0;">${t("homeKeepGoing")}</div>
        <button class="btn primary" style="margin-top:10px;padding:8px 16px;" onclick="if(window._continueTextId){state.tab='read';state.selectedTextId=window._continueTextId;state.quizAnswers={};state.quizResult=null;renderProgress();renderTab();}else{switchTab('read');}">${continueLbl}</button>
      </div>
      <div class="week-dots">${weekHtml}</div>
    </div>

    <div class="home-kpis">
      <div class="kpi"><div class="val">${totals.td}/${totals.tt}</div><div class="lbl">${t("homeTexts")}</div></div>
      <div class="kpi"><div class="val">${totals.gd}/${totals.gt}</div><div class="lbl">${t("homeGrammar")}</div></div>
      <div class="kpi"><div class="val">${totals.ed}/${totals.et}</div><div class="lbl">${t("homeQuizzes")}</div></div>
      <div class="kpi" style="cursor:pointer;" onclick="switchTab('saved')"><div class="val">${stats.starred_count}</div><div class="lbl">${t("homeWords")} →</div></div>
    </div>

    <div class="section-lbl" style="margin-bottom:8px;">${t("grpCore")}</div>
    <div class="quick-grid">
      <button class="quick-card" onclick="switchTab('read')"><div class="qi">📖</div><div class="qt">${t("navRead")} (${state.level})</div><div class="qs">${t("qReadSub")}</div></button>
      <button class="quick-card" onclick="switchTab('grammar')"><div class="qi">📘</div><div class="qt">${t("homeGrammar")}</div><div class="qs">${t("qGramSub")}</div></button>
      <button class="quick-card" onclick="switchTab('practice')"><div class="qi">✍️</div><div class="qt">${t("homeQuizzes")}</div><div class="qs">${t("qQuizSub")}</div></button>
      <button class="quick-card" onclick="switchTab('verbs')"><div class="qi">⚡</div><div class="qt">${t("navVerbs")}</div><div class="qs">${t("qVerbSub")}</div></button>
    </div>

    <div class="section-lbl" style="margin:14px 0 8px;">${t("grpTrain")}</div>
    <div class="quick-grid">
      <button class="quick-card" onclick="switchTab('sprint')"><div class="qi">⚡</div><div class="qt">${t("sprintTitle")}</div><div class="qs">${t("sprintSub")}</div></button>
      <button class="quick-card" onclick="switchTab('matching')"><div class="qi">🧩</div><div class="qt">${t("matchTitle")}</div><div class="qs">${t("matchSub")}</div></button>
      <button class="quick-card" onclick="switchTab('gender')"><div class="qi">⚖️</div><div class="qt">en / ei / et</div><div class="qs">${t("gTrainerTitle")}</div></button>
      <button class="quick-card" onclick="switchTab('trainers')"><div class="qi">🧱</div><div class="qt">${t("trTitle")}</div><div class="qs">${t("trSub")}</div></button>
      <button class="quick-card" onclick="switchTab('dict')"><div class="qi">🔍</div><div class="qt">${t("dictCardTitle")}</div><div class="qs">${t("qDictSub")}</div></button>
      <button class="quick-card" onclick="switchTab('mistakes')"><div class="qi">🔁</div><div class="qt">${t("mistakesTitle")} (${JSON.parse(localStorage.getItem("norsk_mistakes") || "[]").length})</div><div class="qs">${t("mistakesSub")}</div></button>
    </div>

    <div class="section-lbl" style="margin:14px 0 8px;">${t("grpReal")}</div>
    <div class="quick-grid">
      <button class="quick-card" onclick="switchTab('phonetics')"><div class="qi">🔤</div><div class="qt">${t("phTitle")}</div><div class="qs">${t("phSub")}</div></button>
      <button class="quick-card" onclick="switchTab('preps')"><div class="qi">🧭</div><div class="qt">Preposisjoner</div><div class="qs">i · på · om · for siden</div></button>
      <button class="quick-card" onclick="switchTab('real')"><div class="qi">💬</div><div class="qt">${t("realTitle")}</div><div class="qs">${t("realSub")}</div></button>
      <button class="quick-card" onclick="switchTab('exam')"><div class="qi">🎓</div><div class="qt">Norskprøven</div><div class="qs">Lesing · Lytting · Skriving</div></button>
      <button class="quick-card" style="grid-column:span 2;border-color:rgba(244,63,94,0.35);background:linear-gradient(135deg,rgba(186,12,47,0.22),rgba(0,32,91,0.28));" onclick="switchTab('life')"><div class="qi" style="display:flex;align-items:center;gap:8px;"><svg width="34" height="24" viewBox="0 0 22 16" style="border-radius:4px;box-shadow:0 3px 10px rgba(0,0,0,0.4);"><rect width="22" height="16" fill="#BA0C2F"/><path d="M6 0h4v16H6zM0 6h22v4H0z" fill="#fff"/><path d="M7 0h2v16H7zM0 7h22v2H0z" fill="#00205B"/></svg><span style="font-size:15px;font-weight:800;color:#fff;">${t("lifeTitle")}</span></div><div class="qs" style="color:#e2e8f0;">${t("lifeSub")}</div></button>
    </div>
  `;
}

async function renderMatching(root) {
  const words = (await api("/api/dictionary/search?q=") || []).slice().sort(() => Math.random() - 0.5).slice(0, 5);
  const left = words.map(w => ({id: w.lemma, text: displayLemma(w)}));
  const right = words.map(w => ({id: w.lemma, text: w.translations[state.lang] || w.translations.en})).sort(() => Math.random() - 0.5);
  let selL = null, selR = null, matched = new Set();

  function draw() {
    root.innerHTML = `
      <div class="section-lbl" style="margin-bottom:10px;">🧩 ${t("matchTitle")} (${matched.size} / 5)</div>
      <div class="card">
        <div class="match-grid">
          <div style="display:grid;gap:8px;">
            ${left.map(x => `<button class="match-btn ${matched.has(x.id) ? "done" : ""} ${selL === x.id ? "sel" : ""}" data-ml="${esc(x.id)}">${esc(x.text)}</button>`).join("")}
          </div>
          <div style="display:grid;gap:8px;">
            ${right.map(x => `<button class="match-btn ${matched.has(x.id) ? "done" : ""} ${selR === x.id ? "sel" : ""}" data-mr="${esc(x.id)}">${esc(x.text)}</button>`).join("")}
          </div>
        </div>
        ${matched.size === 5 ? `<div class="feedback ok" style="margin-top:12px;">${t("matchDone")}</div><button class="btn primary" style="width:100%;margin-top:8px;" id="rematchBtn">${t("rematchBtn")}</button>` : ""}
      </div>`;
    root.querySelectorAll("[data-ml]").forEach(b => b.onclick = () => { selL = b.dataset.ml; tryMatch(); });
    root.querySelectorAll("[data-mr]").forEach(b => b.onclick = () => { selR = b.dataset.mr; tryMatch(); });
    const rb = document.getElementById("rematchBtn");
    if (rb) rb.onclick = () => renderMatching(root);
  }
  function tryMatch() {
    if (selL && selR) {
      if (selL === selR) {
        matched.add(selL); tgHaptic("light"); speakNo(selL);
        selL = null; selR = null; draw();
      } else {
        tgHaptic("medium");
        const lBtn = root.querySelector(`[data-ml="${CSS.escape(selL)}"]`);
        const rBtn = root.querySelector(`[data-mr="${CSS.escape(selR)}"]`);
        if (lBtn) lBtn.classList.add("bad");
        if (rBtn) rBtn.classList.add("bad");
        selL = null; selR = null;
        setTimeout(draw, 320);
      }
    } else {
      draw();
    }
  }
  draw();
}

async function renderSprint(root) {
  const words = await api("/api/dictionary/search?q=") || [];
  let secs = 60, score = 0, total = 0;
  function nextQ() {
    if (secs <= 0) {
      clearInterval(window._sprintTimer);
      const prevBest = Number(localStorage.getItem("norsk_sprint_best") || "0");
      const best = Math.max(prevBest, score);
      localStorage.setItem("norsk_sprint_best", String(best));
      root.innerHTML = `<div class="card" style="text-align:center;padding:28px 20px;"><div style="font-size:28px;font-weight:900;color:#6ee7b7;">🏁 ${score} / ${total}</div><div class="badge" style="margin:10px auto;">🏆 ${t("sprintBest")}: ${best}</div><div class="card-sub" style="margin:8px 0 16px;">${score > prevBest ? t("sprintNewBest") : t("sprintOver")}</div><button class="btn primary" id="reSprintBtn">${t("sprintAgain")}</button></div>`;
      document.getElementById("reSprintBtn").onclick = () => renderSprint(root);
      return;
    }
    const target = words[Math.floor(Math.random() * words.length)];
    const pool = [target.translations[state.lang] || target.translations.en];
    while (pool.length < 4 && words.length >= 4) {
      const cand = words[Math.floor(Math.random() * words.length)];
      const tr = cand.translations[state.lang] || cand.translations.en;
      if (!pool.includes(tr)) pool.push(tr);
    }
    pool.sort(() => Math.random() - 0.5);
    root.innerHTML = `
      <div class="section-lbl" style="margin-bottom:8px;">⚡ ${t("sprintTitle")}</div>
      <div class="card" style="text-align:center;padding:24px 18px;">
        <div style="display:flex;justify-content:space-between;margin-bottom:14px;"><span class="badge" id="spTime">⏱ ${secs}s</span><span class="badge easy">${t("sprintScore")}: ${score} · 🏆 ${localStorage.getItem("norsk_sprint_best") || "0"}</span></div>
        <div style="font-size:30px;font-weight:800;color:#fff;margin-bottom:4px;">${esc(displayLemma(target))}</div>
        <div class="dict-ipa" style="display:block;margin-bottom:14px;">${esc(target.ipa)}</div>
        <div class="mcq-opts">${pool.map(o => `<button class="mcq-opt" data-sp-opt="${esc(o)}">${esc(o)}</button>`).join("")}</div>
      </div>`;
    root.querySelectorAll("[data-sp-opt]").forEach(b => {
      b.onclick = () => {
        total += 1;
        const right = b.dataset.spOpt === (target.translations[state.lang] || target.translations.en);
        if (right) { score += 1; tgHaptic("light"); } else { tgHaptic("medium"); }
        nextQ();
      };
    });
  }
  clearInterval(window._sprintTimer);
  window._sprintTimer = setInterval(() => {
    secs -= 1;
    const el = document.getElementById("spTime");
    if (el) el.textContent = `⏱ ${Math.max(0, secs)}s`;
    if (secs <= 0) nextQ();
  }, 1000);
  nextQ();
}

function renderMistakes(root) {
  const list = JSON.parse(localStorage.getItem("norsk_mistakes") || "[]");
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:10px;">🔁 ${t("mistakesTitle")} (${list.length})</div>
    ${list.length ? `<button class="btn" style="width:100%;margin-bottom:12px;" id="clearMistakesBtn">${t("mistakesClear")}</button>` : ""}
    ${list.length ? list.map((m, i) => `
      <div class="card" style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
        <div>
          <div class="card-title" style="font-size:14.5px;color:#fda4af;">${esc(m.label)}</div>
          <div class="card-sub" style="color:#e2e8f0;margin-top:4px;">${esc(m.tr)}</div>
        </div>
        <div style="display:flex;gap:6px;flex-shrink:0;">
          <button class="btn ghost" data-mspeak="${esc(m.label)}">🔊</button>
          <button class="btn done" style="padding:6px 10px;font-size:12px;" data-resolve-m="${i}">✓</button>
        </div>
      </div>`).join("") : `<div class="card"><div class="empty">${t("mistakesEmpty")}</div></div>`}
  `;
  root.querySelectorAll("[data-mspeak]").forEach(btn => {
    btn.onclick = () => speakNo(btn.dataset.mspeak);
  });
  root.querySelectorAll("[data-resolve-m]").forEach(btn => {
    btn.onclick = () => {
      const arr = JSON.parse(localStorage.getItem("norsk_mistakes") || "[]");
      arr.splice(Number(btn.dataset.resolveM), 1);
      localStorage.setItem("norsk_mistakes", JSON.stringify(arr));
      tgHaptic("light");
      renderMistakes(root);
    };
  });
  const cb = document.getElementById("clearMistakesBtn");
  if (cb) cb.onclick = () => { localStorage.removeItem("norsk_mistakes"); renderMistakes(root); };
}

function speakRate(text, rate = 0.93) {
  playNeuralOrFallback(text, rate);
}

async function renderTrainers(root) {
  const ex = await api("/api/extras") || {};
  const wo = ex.word_order || [];
  const nb = ex.noun_builder || [];
  const sh = ex.suffix_hints || [];
  if (!window._woState) window._woState = {};

  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:8px;">${t("hdrWordOrder")}</div>
    ${wo.map(item => {
      const picked = window._woState[item.id] || [];
      const avail = item.tokens.filter(tok => picked.filter(p => p === tok).length < item.tokens.filter(x => x === tok).length);
      return `
        <div class="card">
          <div class="card-title" style="font-size:14.5px;">${esc(item.hint)}</div>
          <div class="example-box" style="min-height:44px;flex-wrap:wrap;justify-content:flex-start;gap:6px;">
            ${picked.length ? picked.map((tok, idx) => `<button class="btn" style="padding:5px 10px;border-color:var(--accent);" data-wo-rm="${esc(item.id)}" data-idx="${idx}">${esc(tok)} ✕</button>`).join("") : `<span class="card-sub">${t("woTapHint")}</span>`}
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px;">
            ${avail.map(tok => `<button class="btn" style="padding:6px 11px;" data-wo-add="${esc(item.id)}" data-tok="${esc(tok)}">${esc(tok)}</button>`).join("")}
          </div>
          <div style="display:flex;gap:8px;margin-top:10px;">
            <button class="btn primary" data-wo-check="${esc(item.id)}" data-ans="${esc(item.answer)}" data-exp="${esc(item.explain)}">${t("checkBtn")}</button>
            <button class="btn" data-wo-reset="${esc(item.id)}">${t("resetBtn")}</button>
          </div>
          <div id="wofb-${esc(item.id)}"></div>
        </div>`;
    }).join("")}

    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrNounBuilder")}</div>
    ${nb.map((n, i) => `
      <div class="card">
        <div class="card-head">
          <div class="card-title">${esc(n.indef_sg)} <span class="card-sub">(${esc(n.tr)})</span></div>
          <button class="btn primary" data-nb-check="${i}" data-a1="${esc(n.def_sg)}" data-a2="${esc(n.indef_pl)}" data-a3="${esc(n.def_pl)}">${t("checkBtn")}</button>
        </div>
        <div class="verb-forms" style="grid-template-columns:repeat(3,1fr);">
          <input class="search-input" id="nb-${i}-1" placeholder="bestemt entall" />
          <input class="search-input" id="nb-${i}-2" placeholder="ubestemt flertall" />
          <input class="search-input" id="nb-${i}-3" placeholder="bestemt flertall" />
        </div>
        <div id="nbfb-${i}"></div>
      </div>`).join("")}

    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrSuffixHints")}</div>
    <div class="card">
      ${sh.map(s => `<div style="padding:6px 0;border-bottom:1px solid var(--border);font-size:13px;"><strong>${esc(s.suffix)}</strong> → <span class="badge">${esc(s.gender)}</span> · <span style="color:#94a3b8;">${esc(s.examples)}</span></div>`).join("")}
    </div>

    ${(() => {
      const ad = ex.advanced_drills || {};
      const spot = (ad.spot_error || []).map((s, i) => `
        <div class="card">
          <div class="card-title" style="font-size:14.5px;">🔍 Найди ошибку: «${esc(s.wrong)}»</div>
          <div class="search-row" style="margin-top:8px;margin-bottom:0;">
            <input class="search-input" id="sp-${i}" placeholder="Исправленная часть (напр. gikk jeg)" />
            <button class="btn primary" data-sp-check="${i}" data-fix="${esc(s.fix)}" data-exp="${esc(s.explain)}">${t("checkBtn")}</button>
          </div>
          <div id="spfb-${i}"></div>
        </div>`).join("");
      const trf = (ad.transform || []).map((tr, i) => `
        <div class="card">
          <div class="card-title" style="font-size:14.5px;">🔄 ${esc(tr.base)} → <code>${esc(tr.prefix)} ___</code></div>
          <div class="search-row" style="margin-top:8px;margin-bottom:0;">
            <input class="search-input" id="trf-${i}" placeholder="Допиши придаточное..." />
            <button class="btn primary" data-trf-check="${i}" data-ans="${esc(tr.answer)}" data-exp="${esc(tr.explain)}">${t("checkBtn")}</button>
          </div>
          <div id="trffb-${i}"></div>
        </div>`).join("");
      const dic = (ad.dictation || []).map((dc, i) => `
        <div class="card">
          <div class="card-head">
            <div class="card-title" style="font-size:14.5px;">🎧 Диктант (${esc(dc.hint)})</div>
            <button class="btn" data-dsay="${esc(dc.say)}">🔊</button>
          </div>
          <div class="search-row" style="margin-top:6px;margin-bottom:0;">
            <input class="search-input" id="dc-${i}" placeholder="Напиши услышанное..." />
            <button class="btn primary" data-dc-check="${i}" data-ans="${esc(dc.answer)}">${t("checkBtn")}</button>
          </div>
          <div id="dcfb-${i}"></div>
        </div>`).join("");
      const cl = ad.cloze;
      const clozeHtml = cl ? `
        <div class="card">
          <div class="card-title" style="font-size:14.5px;">📝 ${esc(cl.prompt)}</div>
          <div class="example-box" style="margin-top:8px;"><div class="example-no">${esc(cl.text)}</div></div>
          <div class="search-row" style="margin-top:8px;margin-bottom:0;">
            <input class="search-input" id="clozeInp" placeholder="4 предлога через пробел (напр. i på til for)" />
            <button class="btn primary" id="clozeBtn" data-ans="${esc(cl.answers.join(" "))}" data-exp="${esc(cl.explain)}">${t("checkBtn")}</button>
          </div>
          <div id="clozefb"></div>
        </div>` : "";
      const clozeExtraHtml = (ad.cloze_extra || []).map((ce, i) => `
        <div class="card">
          <div class="card-title" style="font-size:14px;">📝 Cloze #${i + 2} <span class="badge">${esc(ce.hint)}</span></div>
          <div class="example-box" style="margin-top:8px;"><div class="example-no">${esc(ce.text)}</div></div>
          <div class="search-row" style="margin-top:8px;margin-bottom:0;">
            <input class="search-input" id="clze-${i}" placeholder="Через пробел..." />
            <button class="btn primary" data-clze-check="${i}" data-ans="${esc(ce.answers.join(" "))}" data-exp="${esc(ce.explain)}">${t("checkBtn")}</button>
          </div>
          <div id="clzef-${i}"></div>
        </div>`).join("");
      const qDrillsHtml = (ad.question_drills || []).map((qd, i) => `
        <div class="card">
          <div class="card-title" style="font-size:14px;">❓ → ${esc(qd.mode)}: «${esc(qd.source)}»</div>
          <div class="search-row" style="margin-top:8px;margin-bottom:0;">
            <input class="search-input" id="qdr-${i}" placeholder="..." />
            <button class="btn primary" data-qdr-check="${i}" data-ans="${esc(qd.answer)}" data-exp="${esc(qd.explain)}">${t("checkBtn")}</button>
          </div>
          <div id="qdrf-${i}"></div>
        </div>`).join("");
      return `
        <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrAdvDrills")}</div>
        ${spot}${trf}${dic}${clozeHtml}${clozeExtraHtml}${qDrillsHtml}`;
    })()}
  `;

  root.querySelectorAll("[data-wo-add]").forEach(b => {
    b.onclick = () => {
      const id = b.dataset.woAdd;
      window._woState[id] = [...(window._woState[id] || []), b.dataset.tok];
      renderTrainers(root);
    };
  });
  root.querySelectorAll("[data-wo-rm]").forEach(b => {
    b.onclick = () => {
      const id = b.dataset.woRm;
      const arr = [...(window._woState[id] || [])];
      arr.splice(Number(b.dataset.idx), 1);
      window._woState[id] = arr;
      renderTrainers(root);
    };
  });
  root.querySelectorAll("[data-wo-reset]").forEach(b => {
    b.onclick = () => { window._woState[b.dataset.woReset] = []; renderTrainers(root); };
  });
  root.querySelectorAll("[data-wo-check]").forEach(b => {
    b.onclick = () => {
      const id = b.dataset.woCheck;
      const built = (window._woState[id] || []).join(" ").trim();
      const ok = built.toLowerCase() === b.dataset.ans.toLowerCase();
      document.getElementById(`wofb-${id}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Отлично!" : `❌ Правильно: <code>${b.dataset.ans}</code>`} — ${b.dataset.exp}</div>`;
    };
  });
  root.querySelectorAll("[data-nb-check]").forEach(b => {
    const i = b.dataset.nbCheck;
    const runCheck = () => {
      const ids = [`nb-${i}-1`, `nb-${i}-2`, `nb-${i}-3`];
      const expected = [b.dataset.a1, b.dataset.a2, b.dataset.a3];
      let allOk = true;
      ids.forEach((id, idx) => {
        const el = document.getElementById(id);
        const match = el.value.trim().toLowerCase() === expected[idx].toLowerCase();
        el.style.borderColor = match ? "#34d399" : "#fb7185";
        if (!match) allOk = false;
      });
      document.getElementById(`nbfb-${i}`).innerHTML = `<div class="feedback ${allOk ? "ok" : "err"}">${allOk ? "✅ Все 3 формы верны!" : `❌ Правильно: ${b.dataset.a1} — ${b.dataset.a2} — ${b.dataset.a3}`}</div>`;
    };
    b.onclick = runCheck;
    [`nb-${i}-1`, `nb-${i}-2`, `nb-${i}-3`].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.onkeydown = (e) => { if (e.key === "Enter") runCheck(); };
    });
  });

  const normDrill = (s) => String(s || "").trim().toLowerCase().replace(/[.,!?]+/g, " ").replace(/\s+/g, " ").trim();
  root.querySelectorAll("[data-sp-check]").forEach(b => {
    const i = b.dataset.spCheck;
    const run = () => {
      const val = normDrill(document.getElementById(`sp-${i}`).value);
      const ok = val === normDrill(b.dataset.fix);
      document.getElementById(`spfb-${i}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Верно!" : `❌ Правильно: <code>${esc(b.dataset.fix)}</code>`} — ${esc(b.dataset.exp)}</div>`;
    };
    b.onclick = run;
    document.getElementById(`sp-${i}`).onkeydown = (e) => { if (e.key === "Enter") run(); };
  });
  root.querySelectorAll("[data-trf-check]").forEach(b => {
    const i = b.dataset.trfCheck;
    const run = () => {
      const val = normDrill(document.getElementById(`trf-${i}`).value);
      const ok = val === normDrill(b.dataset.ans);
      document.getElementById(`trffb-${i}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Верно!" : `❌ Правильно: <code>${esc(b.dataset.ans)}</code>`} — ${esc(b.dataset.exp)}</div>`;
    };
    b.onclick = run;
    document.getElementById(`trf-${i}`).onkeydown = (e) => { if (e.key === "Enter") run(); };
  });
  root.querySelectorAll("[data-dsay]").forEach(b => {
    b.onclick = () => speakRate(b.dataset.dsay, 0.88);
  });
  root.querySelectorAll("[data-dc-check]").forEach(b => {
    const i = b.dataset.dcCheck;
    const run = () => {
      const val = normDrill(document.getElementById(`dc-${i}`).value);
      const ok = val === normDrill(b.dataset.ans);
      document.getElementById(`dcfb-${i}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Точно!" : `❌ Ответ: <code>${esc(b.dataset.ans)}</code>`}</div>`;
    };
    b.onclick = run;
    document.getElementById(`dc-${i}`).onkeydown = (e) => { if (e.key === "Enter") run(); };
  });
  const cb = document.getElementById("clozeBtn");
  if (cb) {
    const run = () => {
      const val = normDrill(document.getElementById("clozeInp").value);
      const ok = val === normDrill(cb.dataset.ans);
      document.getElementById("clozefb").innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Все 4 предлога верны!" : `❌ Ответ: <code>${esc(cb.dataset.ans)}</code>`} — ${esc(cb.dataset.exp)}</div>`;
    };
    cb.onclick = run;
    document.getElementById("clozeInp").onkeydown = (e) => { if (e.key === "Enter") run(); };
  }
  root.querySelectorAll("[data-clze-check]").forEach(b => {
    const i = b.dataset.clzeCheck;
    const run = () => {
      const val = normDrill(document.getElementById(`clze-${i}`).value);
      const ok = val === normDrill(b.dataset.ans);
      tgHaptic(ok ? "light" : "medium");
      document.getElementById(`clzef-${i}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Верно!" : `❌ Ответ: <code>${esc(b.dataset.ans)}</code>`} — ${esc(b.dataset.exp)}</div>`;
    };
    b.onclick = run;
    document.getElementById(`clze-${i}`).onkeydown = (e) => { if (e.key === "Enter") run(); };
  });
  root.querySelectorAll("[data-qdr-check]").forEach(b => {
    const i = b.dataset.qdrCheck;
    const run = () => {
      const val = normDrill(document.getElementById(`qdr-${i}`).value);
      const ok = val === normDrill(b.dataset.ans);
      tgHaptic(ok ? "light" : "medium");
      document.getElementById(`qdrf-${i}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Верно!" : `❌ Ответ: <code>${esc(b.dataset.ans)}</code>`} — ${esc(b.dataset.exp)}</div>`;
    };
    b.onclick = run;
    document.getElementById(`qdr-${i}`).onkeydown = (e) => { if (e.key === "Enter") run(); };
  });
}

async function renderReal(root) {
  const ex = (await api("/api/extras"))?.real_norwegian || {};
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:8px;">${t("hdrStreet")}</div>
    ${(ex.street_pairs || []).map(p => `
      <div class="card">
        <div class="example-box"><div><div class="card-sub">${t("lblBookish")}</div><div class="example-no">${esc(p.book)}</div></div><button class="btn ghost" onclick="speakRate(${JSON.stringify(p.book).replace(/"/g, '&quot;')}, 0.93)">🔊</button></div>
        <div class="example-box" style="border-color:rgba(251,191,36,0.35);"><div><div class="card-sub" style="color:#fde68a;">${t("lblStreet")}</div><div class="example-no">${esc(p.street)}</div><div class="example-tr">${esc(p.meaning)}</div></div></div>
      </div>`).join("")}

    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrDialects")}</div>
    ${(ex.dialects || []).map(d => `
      <div class="card">
        <div class="card-head">
          <div class="card-title">${d.region}</div>
          <button class="btn ghost" onclick="speakRate(${JSON.stringify(d.phrase).replace(/"/g, '&quot;')}, 0.9)">🔊</button>
        </div>
        <div class="example-no" style="font-size:14.5px;margin-bottom:4px;">${d.phrase}</div>
        <div class="card-sub">${d.note}</div>
      </div>`).join("")}

    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrReduction")}</div>
    ${(ex.silent_letters || []).map(s => `
      <div class="card">
        <div class="card-title">${s.letters}</div>
        <div class="example-box">
          <div class="example-no">${s.words}</div>
          <div style="display:flex;gap:6px;">
            <button class="btn" style="padding:5px 9px;font-size:11.5px;" onclick="speakRate(${JSON.stringify(s.words).replace(/"/g, '&quot;')}, 0.72)">0.75x</button>
            <button class="btn" style="padding:5px 9px;font-size:11.5px;" onclick="speakRate(${JSON.stringify(s.words).replace(/"/g, '&quot;')}, 1.0)">1.0x</button>
          </div>
        </div>
        <div class="card-sub" style="margin-top:6px;">${s.note}</div>
      </div>`).join("")}
  `;
}

async function renderLife(root) {
  const fullEx = await api("/api/extras") || {};
  const ex = fullEx.life_in_norway || {};
  const branches = fullEx.branch_dialogs || [];
  window._branchPos = window._branchPos || {};
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:8px;">${t("hdrBranchDlg")}</div>
    ${branches.map((bd, bi) => {
      const nodeIdx = window._branchPos[bi] ?? bd.start ?? 0;
      const node = (bd.nodes || [])[nodeIdx] || bd.nodes[0];
      return `
        <div class="card">
          <div class="card-head">
            <div class="card-title">${esc(bd.title)}</div>
            <button class="btn" style="padding:4px 9px;font-size:11.5px;" data-bd-reset="${bi}">↺</button>
          </div>
          <div class="example-box" style="margin-top:6px;">
            <div>
              <div class="card-sub">${esc(node.who)}</div>
              <div class="example-no">${esc(node.line)}</div>
            </div>
            <button class="btn ghost" data-bd-speak="${esc(node.line)}">🔊</button>
          </div>
          ${(node.choices || []).length ? `
            <div class="mcq-opts" style="margin-top:8px;">
              ${node.choices.map(ch => `<button class="mcq-opt" data-bd-pick="${bi}" data-bd-next="${ch.next}" data-bd-good="${ch.good ? "1" : "0"}">${esc(ch.text)}</button>`).join("")}
            </div>` : `<div class="feedback ${nodeIdx === 3 ? "ok" : "err"}" style="margin-top:8px;">${nodeIdx === 3 ? t("branchOk") : t("branchRetry")}</div>`}
        </div>`;
    }).join("")}

    <div class="section-lbl" style="margin:14px 0 8px;">${t("hdrRealDlg")}</div>
    ${(ex.dialogs || []).map((d, di) => `
      <div class="card">
        <div class="card-title">${d.title}</div>
        <div class="example-box" style="margin-top:8px;"><div><div class="card-sub">${d.steps[0].speaker}</div><div class="example-no">${d.steps[0].line}</div></div><button class="btn ghost" onclick="speakRate(${JSON.stringify(d.steps[0].line).replace(/"/g, '&quot;')}, 0.92)">🔊</button></div>
        <div class="mcq-opts" style="margin-top:8px;">
          ${d.steps[1].options.map(opt => `<button class="mcq-opt" data-dlg="${di}" data-ok="${opt === d.steps[1].best ? "1" : "0"}">${opt}</button>`).join("")}
        </div>
        <div id="dlgfb-${di}"></div>
      </div>`).join("")}

    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrTemplates")}</div>
    ${(ex.templates || []).map((tpl, ti) => `
      <div class="card">
        <div class="card-head">
          <div class="card-title" style="font-size:15px;">${tpl.title}</div>
          <button class="btn" data-copy-tpl="${ti}">${t("copyBtn")}</button>
        </div>
        <pre id="tpl-${ti}" style="white-space:pre-wrap;font-family:inherit;font-size:12.8px;color:#cbd5e1;background:rgba(11,17,32,0.75);padding:12px;border-radius:10px;">${tpl.body}</pre>
      </div>`).join("")}

    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrCultural")}</div>
    <div class="card">
      ${(ex.cultural_terms || []).map(c => `<div style="padding:8px 0;border-bottom:1px solid var(--border);"><strong style="color:#7dd3fc;">${c.term}</strong> — <span style="font-size:13px;color:#e2e8f0;">${c.desc}</span></div>`).join("")}
    </div>
  `;
  root.querySelectorAll("[data-bd-speak]").forEach(b => {
    b.onclick = () => speakRate(b.dataset.bdSpeak, 0.92);
  });
  root.querySelectorAll("[data-bd-reset]").forEach(b => {
    b.onclick = () => { window._branchPos[b.dataset.bdReset] = 0; renderLife(root); };
  });
  root.querySelectorAll("[data-bd-pick]").forEach(b => {
    b.onclick = () => {
      window._branchPos[b.dataset.bdPick] = Number(b.dataset.bdNext);
      tgHaptic(b.dataset.bdGood === "1" ? "light" : "medium");
      renderLife(root);
    };
  });
  root.querySelectorAll("[data-dlg]").forEach(b => {
    b.onclick = () => {
      const ok = b.dataset.ok === "1";
      document.getElementById(`dlgfb-${b.dataset.dlg}`).innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Естественный и вежливый ответ!" : "❌ Попробуйте более уместную фразу."}</div>`;
    };
  });
  root.querySelectorAll("[data-copy-tpl]").forEach(b => {
    b.onclick = () => {
      const txt = document.getElementById(`tpl-${b.dataset.copyTpl}`).textContent;
      navigator.clipboard?.writeText(txt);
      showToast(t("tplCopied"));
    };
  });
}

async function renderPhonetics(root) {
  const mods = await api("/api/modules");
  const items = mods?.phonetics || [];
  root.innerHTML = `<div class="section-lbl" style="margin-bottom:10px;">${t("hdrPhonetics")}</div>` +
    items.map(p => `
      <div class="card">
        <div class="card-head">
          <div class="card-title">${p.title}</div>
          <span class="badge">${p.ipa}</span>
        </div>
        <div class="example-box">
          <div class="example-no">${p.pair}</div>
          <button class="btn ghost" onclick="speakNo(${JSON.stringify(p.pair.split("·").map(s=>s.replace(/\(.*?\)/g,"").trim()).join(", ")).replace(/"/g, '&quot;')})">🔊</button>
        </div>
        <div class="card-sub" style="margin-top:8px;color:#e2e8f0;">${p.note}</div>
      </div>`).join("");
}

async function renderPreps(root) {
  const mods = await api("/api/modules");
  const items = mods?.prepositions || [];
  root.innerHTML = `<div class="section-lbl" style="margin-bottom:10px;">${t("hdrPreps")}</div>` +
    items.map(p => `
      <div class="card">
        <div class="card-head">
          <div class="card-title" style="color:#7dd3fc;">${p.prep}</div>
          <button class="btn ghost" onclick="speakNo(${JSON.stringify(p.ex).replace(/"/g, '&quot;')})">🔊</button>
        </div>
        <div class="card-sub" style="color:#e2e8f0;font-size:13.5px;">${p.use}</div>
        <div class="example-box"><div class="example-no">${p.ex}</div></div>
      </div>`).join("");
}

async function renderGender(root) {
  if (!window._genderAll) {
    const mods = await api("/api/modules");
    const lvRank = {A1: 1, A2: 2, B1: 3, B2: 4, C1: 5};
    window._genderAll = (mods?.gender_cards || []).slice().sort((a, b) => (lvRank[a.level] || 9) - (lvRank[b.level] || 9));
    window._gLevel = 1;
    window._gUnlocked = 1;
    window._gIdx = 0;
    window._gOk = 0;
    window._gFinished = false;
  }
  const all = window._genderAll;
  const targets = {1: 15, 2: 20, 3: 25};
  const sliceRange = {
    1: all.slice(0, Math.min(15, all.length)),
    2: all.slice(0, Math.min(20, all.length)),
    3: all.slice(0, Math.min(25, all.length)),
  };
  const cards = sliceRange[window._gLevel] || all;
  const total = Math.min(targets[window._gLevel] || 15, cards.length);

  const lvlBar = [1, 2, 3].map(lv => `
    <button class="lvl-btn ${window._gLevel === lv ? "active" : ""} ${lv > window._gUnlocked ? "locked" : ""}" data-glvl="${lv}">
      ${t("gLvlLbl")} ${lv} (${Math.min(targets[lv], all.length)})${lv > window._gUnlocked ? " 🔒" : ""}
    </button>`).join("");

  if (window._gFinished) {
    const pct = total ? Math.round((window._gOk / total) * 100) : 0;
    const passed = pct >= 75;
    if (passed && window._gLevel < 3) window._gUnlocked = Math.max(window._gUnlocked, window._gLevel + 1);
    root.innerHTML = `
      <div class="section-lbl" style="margin-bottom:8px;">⚖️ ${t("gTrainerTitle")} (en / ei / et)</div>
      <div class="diff-row">${lvlBar}</div>
      <div class="card" style="text-align:center;padding:28px 20px;">
        <div style="font-size:26px;font-weight:800;color:${passed ? "#6ee7b7" : "#fda4af"};">${passed ? "🎉" : "⚠️"} ${window._gOk}/${total} (${pct}%)</div>
        <div class="card-sub" style="margin:10px 0 18px;font-size:14px;color:#e2e8f0;">${passed ? t("gDoneOk") : t("gDoneFail")}</div>
        <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
          ${passed && window._gLevel < 3 ? `<button class="btn primary" id="gNextBtn">${t("gNextLvl")}</button>` : ""}
          <button class="btn" id="gRetryBtn">${t("gRetry")}</button>
        </div>
      </div>`;
    const nb = document.getElementById("gNextBtn");
    if (nb) nb.onclick = () => { window._gLevel += 1; window._gIdx = 0; window._gOk = 0; window._gFinished = false; renderGender(root); };
    document.getElementById("gRetryBtn").onclick = () => { window._gIdx = 0; window._gOk = 0; window._gFinished = false; renderGender(root); };
    return;
  }

  const cur = cards[window._gIdx % cards.length];
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:8px;">⚖️ ${t("gTrainerTitle")} (en / ei / et)</div>
    <div class="diff-row">${lvlBar}</div>
    <div class="card" style="text-align:center;padding:28px 20px;">
      <div class="card-sub" style="margin-bottom:8px;">${t("gLvlLbl")} ${window._gLevel} · ${window._gIdx + 1}/${total} · ${t("gScoreLbl")}: ${window._gOk} · ${cur.level}</div>
      <div style="font-size:34px;font-weight:800;color:#fff;margin-bottom:6px;">___ ${cur.lemma}</div>
      <div style="font-size:15px;color:#7dd3fc;margin-bottom:16px;">${cur.translations[state.lang] || cur.translations.en}</div>
      <button class="btn ghost" style="margin-bottom:16px;" onclick="speakNo(${JSON.stringify(cur.lemma).replace(/"/g, '&quot;')})">${t("listen")}</button>
      <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:10px;">
        <button class="btn primary" data-pick-g="en">en</button>
        <button class="btn primary" data-pick-g="ei">ei</button>
        <button class="btn primary" data-pick-g="et">et</button>
      </div>
      <div id="genderFb" style="margin-top:14px;"></div>
    </div>`;

  root.querySelectorAll("[data-glvl]").forEach(b => {
    b.onclick = () => {
      const lv = Number(b.dataset.glvl);
      if (lv > window._gUnlocked) { showToast(t("gDoneFail")); return; }
      window._gLevel = lv; window._gIdx = 0; window._gOk = 0; window._gFinished = false; renderGender(root);
    };
  });
  root.querySelectorAll("[data-pick-g]").forEach(btn => {
    btn.onclick = () => {
      const pick = btn.dataset.pickG;
      const ok = pick === cur.gender || (cur.indef.startsWith("en/ei") && (pick === "en" || pick === "ei")) || (cur.indef.startsWith("ei/en") && (pick === "en" || pick === "ei"));
      tgHaptic(ok ? "light" : "medium");
      if (!ok) addMistake({key: `g_${cur.lemma}`, label: `${cur.indef} (${cur.def_form})`, tr: cur.translations[state.lang] || cur.translations.en});
      if (ok) window._gOk += 1;
      const fb = document.getElementById("genderFb");
      fb.innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅" : "❌"} <strong>${cur.indef}</strong> → ${cur.def_form}</div>`;
      setTimeout(() => {
        window._gIdx += 1;
        if (window._gIdx >= total) window._gFinished = true;
        renderGender(root);
      }, 900);
    };
  });
}

async function renderExam(root) {
  const [mods, extras] = await Promise.all([api("/api/modules"), api("/api/extras")]);
  const np = mods?.norskproven;
  const traps = extras?.traps || [];
  if (!np) return;
  root.innerHTML = `
    <div class="section-lbl" style="margin-bottom:10px;">${t("hdrExam")}</div>
    <div class="card">
      <div class="card-title">1. Lesing (Чтение)</div>
      <p class="card-sub" style="color:#e2e8f0;margin-top:6px;">${np.lesing}</p>
      <button class="btn primary" style="margin-top:10px;" onclick="switchTab('read')">${t("openTextsQuiz")}</button>
    </div>
    <div class="card">
      <div class="card-title">2. Lytting (Аудирование)</div>
      <p class="card-sub" style="color:#e2e8f0;margin-top:6px;">${np.lytting}</p>
      <button class="btn" style="margin-top:8px;" onclick="speakRate(${JSON.stringify(np.listening_sample).replace(/"/g, '&quot;')}, 0.9)">🔊 Прослушать фразу</button>
      <div class="mcq-opts" style="margin-top:10px;">
        ${(np.listening_options || []).map(o => `<button class="mcq-opt" data-lyt="${o.replace(/"/g, '&quot;')}">${o}</button>`).join("")}
      </div>
      <div id="lytFb"></div>
    </div>
    <div class="card">
      <div class="card-head">
        <div class="card-title">3. Skriving (Письмо с таймером)</div>
        <div style="display:flex;gap:6px;align-items:center;">
          <span class="badge" id="examTimerLbl">10:00</span>
          <button class="btn" style="padding:4px 9px;font-size:11.5px;" id="examTimerBtn">${t("startBtn")}</button>
        </div>
      </div>
      <p class="card-sub" style="color:#e2e8f0;margin-top:6px;">${np.skriving}</p>
      <textarea class="search-input" id="writeExamBox" rows="4" style="width:100%;margin-top:8px;" placeholder="Skriv svaret ditt på norsk her..."></textarea>
      <div class="card-sub" id="wordCountLbl" style="margin-top:6px;">Слов: 0 (рекомендуем 40–100)</div>
      <div style="margin-top:8px;display:grid;gap:4px;font-size:12.5px;color:#cbd5e1;">
        <label><input type="checkbox" /> Проверил правило V2 (глагол на 2-м месте)</label>
        <label><input type="checkbox" id="autoConnCheck" /> Использованы связки (fordi / derfor / men / dessuten)</label>
        <label><input type="checkbox" /> Есть чёткий вывод</label>
      </div>
    </div>
    <div class="card">
      <div class="card-title">4. Muntlig (Устная часть)</div>
      <p class="card-sub" style="color:#e2e8f0;margin-top:6px;">${np.muntlig}</p>
    </div>
    <div class="section-lbl" style="margin:16px 0 8px;">${t("hdrTraps")}</div>
    <div class="card">
      ${traps.map(tr => `<div style="padding:8px 0;border-bottom:1px solid var(--border);"><strong style="color:#fde68a;">${tr.pair}</strong> — <span style="font-size:13px;color:#e2e8f0;">${tr.desc}</span></div>`).join("")}
    </div>`;
  root.querySelectorAll("[data-lyt]").forEach(btn => {
    btn.onclick = () => {
      const ok = btn.dataset.lyt === np.listening_answer;
      document.getElementById("lytFb").innerHTML = `<div class="feedback ${ok ? "ok" : "err"}">${ok ? "✅ Правильно!" : "❌ Неверно. Текст:"} <em>${np.listening_sample}</em></div>`;
    };
  });
  const ta = document.getElementById("writeExamBox");
  ta.oninput = () => {
    const txt = ta.value.trim();
    const wc = txt ? txt.split(/\s+/).length : 0;
    document.getElementById("wordCountLbl").textContent = `Слов: ${wc} (рекомендуем 40–100)`;
    const connBox = document.getElementById("autoConnCheck");
    if (connBox) connBox.checked = /\b(fordi|derfor|men|dessuten|likevel|selv om|i tillegg)\b/i.test(txt);
  };
  let secs = 600, running = false;
  document.getElementById("examTimerBtn").onclick = (e) => {
    running = !running;
    e.target.textContent = running ? t("pauseBtn") : t("startBtn");
    clearInterval(window._examTimer);
    if (running) {
      window._examTimer = setInterval(() => {
        if (secs <= 0) { clearInterval(window._examTimer); return; }
        secs -= 1;
        const m = String(Math.floor(secs / 60)).padStart(2, "0");
        const s = String(secs % 60).padStart(2, "0");
        const lbl = document.getElementById("examTimerLbl");
        if (lbl) lbl.textContent = `${m}:${s}`;
      }, 1000);
    }
  };
}

async function renderTab() {
  updateTopBackButton();
  const root = document.getElementById("content");
  if (state.tab === "home") await renderHome(root);
  else if (state.tab === "read") await renderReading(root);
  else if (state.tab === "grammar") await renderGrammar(root);
  else if (state.tab === "practice") await renderPractice(root);
  else if (state.tab === "verbs") await renderVerbs(root);
  else if (state.tab === "dict") await renderDictionary(root);
  else if (state.tab === "saved") await renderSaved(root);
  else if (state.tab === "phonetics") await renderPhonetics(root);
  else if (state.tab === "gender") await renderGender(root);
  else if (state.tab === "preps") await renderPreps(root);
  else if (state.tab === "exam") await renderExam(root);
  else if (state.tab === "trainers") await renderTrainers(root);
  else if (state.tab === "real") await renderReal(root);
  else if (state.tab === "life") await renderLife(root);
  else if (state.tab === "mistakes") renderMistakes(root);
  else if (state.tab === "matching") await renderMatching(root);
  else if (state.tab === "sprint") await renderSprint(root);
}

document.querySelectorAll(".lang-btn").forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll(".lang-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    state.lang = btn.dataset.lang;
    updateLabels();
    renderLevels();
    renderTab();
  };
});

document.querySelectorAll(".nav-btn").forEach(btn => {
  btn.onclick = () => {
    document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));
    btn.classList.add("active");
    state.tab = btn.dataset.tab;
    renderTab();
  };
});

document.getElementById("drawerBackdrop").onclick = (e) => {
  if (e.target.id === "drawerBackdrop") closeDrawer();
};

function updateAuthBtn() {
  const b = document.getElementById("authBtn");
  if (b) b.textContent = state.user ? `👤 ${state.user.name.split(" ")[0]}` : "👤";
}

function syncAuthModal() {
  const loggedIn = Boolean(state.user);
  document.getElementById("authName").style.display = !loggedIn && state.authMode === "register" ? "block" : "none";
  document.getElementById("authEmail").style.display = loggedIn ? "none" : "block";
  document.getElementById("authPassword").style.display = loggedIn ? "none" : "block";
  document.getElementById("authSubmitBtn").style.display = loggedIn ? "none" : "block";
  document.getElementById("googleAuthWrap").style.display = loggedIn ? "none" : "block";
  document.querySelector(".auth-tabs").style.display = loggedIn ? "none" : "grid";
  document.getElementById("authUserPanel").style.display = loggedIn ? "block" : "none";
  document.getElementById("authError").textContent = "";
  document.getElementById("authTabReg").textContent = t("authReg");
  document.getElementById("authTabLogin").textContent = t("authLogin");
  document.getElementById("authLogoutBtn").textContent = t("authLogout");
  document.getElementById("authName").placeholder = state.lang === "uk" ? "Ваше ім'я" : (state.lang === "en" ? "Your name" : "Ваше имя");
  document.getElementById("authPassword").placeholder = state.lang === "uk" ? "Пароль (мін. 6 символів)" : (state.lang === "en" ? "Password (min 6 chars)" : "Пароль (мин. 6 символов)");
  const gfb = document.getElementById("googleFallbackBtn");
  if (gfb) {
    const gTxt = state.lang === "uk" ? "Увійти через Google" : (state.lang === "en" ? "Continue with Google" : "Войти через Google");
    gfb.lastChild.textContent = " " + gTxt;
  }
  document.getElementById("authTabReg").classList.toggle("active", state.authMode === "register");
  document.getElementById("authTabLogin").classList.toggle("active", state.authMode === "login");
  document.getElementById("authTitle").textContent = loggedIn ? state.user.name : (state.authMode === "register" ? t("authReg") : t("authLogin"));
  document.getElementById("authSubmitBtn").textContent = state.authMode === "register" ? t("authCreate") : t("authLogin");
  if (loggedIn) {
    document.getElementById("authUserInfo").textContent = `${state.user.name} · ${state.user.email}`;
    const dg = document.getElementById("dailyGoalSel");
    const sr = document.getElementById("speechRateSel");
    if (dg) {
      dg.value = localStorage.getItem("norsk_daily_goal") || "10";
      dg.onchange = () => { localStorage.setItem("norsk_daily_goal", dg.value); showToast(`🎯 ${dg.value} min`); };
    }
    if (sr) {
      sr.value = localStorage.getItem("norsk_speech_rate") || "0.93";
      sr.onchange = () => { localStorage.setItem("norsk_speech_rate", sr.value); showToast(`🔊 ${sr.value}x`); };
    }
    const tv = document.getElementById("ttsVoiceSel");
    if (tv) {
      tv.value = localStorage.getItem("norsk_tts_voice") || "pernille";
      tv.onchange = () => { localStorage.setItem("norsk_tts_voice", tv.value); showToast(`🎙 ${tv.options[tv.selectedIndex].text}`); };
    }
    const expBtn = document.getElementById("exportLocalBtn");
    if (expBtn) {
      expBtn.onclick = () => {
        const dump = {
          lang: localStorage.getItem("norsk_lang"),
          daily_goal: localStorage.getItem("norsk_daily_goal"),
          speech_rate: localStorage.getItem("norsk_speech_rate"),
          tts_voice: localStorage.getItem("norsk_tts_voice"),
          read_size: localStorage.getItem("norsk_read_size"),
          srs: JSON.parse(localStorage.getItem("norsk_srs") || "{}"),
          mistakes: JSON.parse(localStorage.getItem("norsk_mistakes") || "[]"),
        };
        const blob = new Blob([JSON.stringify(dump, null, 2)], {type: "application/json"});
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "norsklearn_backup.json";
        a.click();
        URL.revokeObjectURL(url);
        showToast("norsklearn_backup.json saved!");
      };
    }
    const impInp = document.getElementById("importLocalInp");
    if (impInp) {
      impInp.onchange = async () => {
        const file = impInp.files?.[0];
        if (!file) return;
        try {
          const data = JSON.parse(await file.text());
          if (data.lang) localStorage.setItem("norsk_lang", data.lang);
          if (data.daily_goal) localStorage.setItem("norsk_daily_goal", data.daily_goal);
          if (data.speech_rate) localStorage.setItem("norsk_speech_rate", data.speech_rate);
          if (data.tts_voice) localStorage.setItem("norsk_tts_voice", data.tts_voice);
          if (data.read_size) localStorage.setItem("norsk_read_size", data.read_size);
          if (data.srs) localStorage.setItem("norsk_srs", JSON.stringify(data.srs));
          if (Array.isArray(data.mistakes)) localStorage.setItem("norsk_mistakes", JSON.stringify(data.mistakes));
          showToast("✅ Backup imported!");
          syncAuthModal();
          renderTab();
        } catch {
          showToast("❌ Invalid JSON file");
        }
      };
    }
    const rbtn = document.getElementById("resetLocalBtn");
    if (rbtn) {
      rbtn.onclick = () => {
        if (!confirm(t("confirmResetLocal"))) return;
        localStorage.removeItem("norsk_srs");
        localStorage.removeItem("norsk_mistakes");
        showToast(t("localResetDone"));
        renderTab();
      };
    }
  }
}

(async () => {
  const themeBtn = document.getElementById("themeBtn");
  const applyTheme = (th) => {
    document.documentElement.setAttribute("data-theme", th);
    localStorage.setItem("norsk_theme", th);
    if (themeBtn) themeBtn.textContent = th === "light" ? "☀️" : "🌙";
  };
  applyTheme(localStorage.getItem("norsk_theme") || "dark");
  if (themeBtn) themeBtn.onclick = () => applyTheme((localStorage.getItem("norsk_theme") || "dark") === "light" ? "dark" : "light");

  const langMenu = document.getElementById("langDropdownMenu");
  const levelMenu = document.getElementById("levelDropdownMenu");
  document.getElementById("globeBtn").onclick = (e) => {
    e.stopPropagation();
    levelMenu.classList.remove("open");
    langMenu.classList.toggle("open");
  };
  document.getElementById("levelDropdownBtn").onclick = (e) => {
    e.stopPropagation();
    langMenu.classList.remove("open");
    levelMenu.classList.toggle("open");
  };
  document.addEventListener("click", () => {
    langMenu.classList.remove("open");
    levelMenu.classList.remove("open");
  });

  function applyLang(lang) {
    localStorage.setItem("norsk_lang", lang);
    state.lang = lang;
    document.getElementById("globeLangLbl").textContent = lang === "uk" ? "UA" : lang.toUpperCase();
    document.querySelectorAll("[data-dd-lang]").forEach(b => b.classList.toggle("active", b.dataset.ddLang === lang));
    updateLabels();
    renderLevels();
    renderTab();
  }

  document.querySelectorAll("[data-dd-lang]").forEach(btn => {
    btn.onclick = () => {
      langMenu.classList.remove("open");
      applyLang(btn.dataset.ddLang);
    };
  });

  if (!savedLang) {
    document.getElementById("langModal").classList.add("open");
  }
  document.querySelectorAll("[data-pick-lang]").forEach(btn => {
    btn.onclick = () => {
      document.getElementById("langModal").classList.remove("open");
      applyLang(btn.dataset.pickLang);
    };
  });

  // Auth modal wiring
  let googleClientId = "";
  async function initGoogleAuth() {
    const cfg = await api("/api/auth/config");
    if (cfg?.google_enabled && cfg.google_client_id && window.google?.accounts?.id) {
      googleClientId = cfg.google_client_id;
      window.google.accounts.id.initialize({
        client_id: googleClientId,
        callback: async (response) => {
          const res = await fetch("/api/auth/google", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({id_token: response.credential, preferred_lang: state.lang}),
          });
          const data = await res.json();
          if (!res.ok) {
            document.getElementById("authError").textContent = data.detail || "Google login failed";
            return;
          }
          localStorage.setItem("norsk_user", JSON.stringify(data));
          state.user = data;
          state.userId = data.user_id;
          updateAuthBtn();
          document.getElementById("authModal").classList.remove("open");
          await loadMeta();
          renderLevels();
          renderTab();
        },
      });
      document.getElementById("googleFallbackBtn").style.display = "none";
      window.google.accounts.id.renderButton(document.getElementById("googleBtnContainer"), {
        theme: "filled_blue", size: "large", width: 320, text: "continue_with",
      });
    }
  }
  document.getElementById("googleFallbackBtn").onclick = () => {
    document.getElementById("authError").textContent =
      "Для активации Google-входа добавьте GOOGLE_CLIENT_ID в файл .env (Google Cloud Console → OAuth 2.0 Web Client ID).";
  };

  document.getElementById("authBtn").onclick = () => {
    syncAuthModal();
    document.getElementById("authModal").classList.add("open");
    initGoogleAuth();
  };
  document.getElementById("authCloseBtn").onclick = () => document.getElementById("authModal").classList.remove("open");
  document.getElementById("authTabReg").onclick = () => { state.authMode = "register"; syncAuthModal(); };
  document.getElementById("authTabLogin").onclick = () => { state.authMode = "login"; syncAuthModal(); };
  document.getElementById("authLogoutBtn").onclick = async () => {
    localStorage.removeItem("norsk_user");
    state.user = null;
    state.userId = "demo";
    updateAuthBtn();
    syncAuthModal();
    await loadMeta();
    renderLevels();
    renderTab();
  };
  document.getElementById("authSubmitBtn").onclick = async () => {
    const errEl = document.getElementById("authError");
    errEl.textContent = "";
    const email = document.getElementById("authEmail").value.trim();
    const password = document.getElementById("authPassword").value;
    const endpoint = state.authMode === "register" ? "/api/auth/register" : "/api/auth/login";
    const body = state.authMode === "register"
      ? {name: document.getElementById("authName").value.trim(), email, password, preferred_lang: state.lang}
      : {email, password};
    const res = await fetch(endpoint, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      errEl.textContent = data.detail || "Error";
      return;
    }
    localStorage.setItem("norsk_user", JSON.stringify(data));
    state.user = data;
    state.userId = data.user_id;
    updateAuthBtn();
    document.getElementById("authModal").classList.remove("open");
    await loadMeta();
    renderLevels();
    renderTab();
  };

  const backAction = () => {
    if (state.tab === "read" && state.selectedTextId) {
      state.selectedTextId = null;
      state.quizAnswers = {};
      state.quizResult = null;
      renderTab();
      return;
    }
    if (state.tab === "practice" && state.selectedPackId) {
      state.selectedPackId = null;
      state.packAnswers = {};
      state.packResult = null;
      renderTab();
      return;
    }
    switchTab("home");
  };
  document.getElementById("backHomeBtn").onclick = backAction;
  try { window.Telegram?.WebApp?.BackButton?.onClick?.(backAction); } catch {}

  document.getElementById("globeLangLbl").textContent = state.lang === "uk" ? "UA" : state.lang.toUpperCase();
  document.querySelectorAll("[data-dd-lang]").forEach(b => b.classList.toggle("active", b.dataset.ddLang === state.lang));
  updateAuthBtn();
  await loadMeta();
  updateLabels();
  renderLevels();
  await renderTab();
})();
