(() => {
  "use strict";

  const el = {
    card: document.getElementById("card"),
    avatar: document.getElementById("avatar"),
    avatarMark: document.getElementById("avatarMark"),
    name: document.getElementById("name"),
    handle: document.getElementById("handle"),
    verified: document.getElementById("verified"),
    bio: document.getElementById("bio"),
    followers: document.getElementById("followers"),
    niche: document.getElementById("niche"),
    stamp: document.getElementById("stamp"),
    puzzleBadge: document.getElementById("puzzleBadge"),
    puzzleNumber: document.getElementById("puzzleNumber"),
    form: document.getElementById("guessForm"),
    field: document.getElementById("field"),
    input: document.getElementById("guessInput"),
    list: document.getElementById("guessList"),
    guessBtn: document.getElementById("guessBtn"),
    statusRow: document.getElementById("statusRow"),
    status: document.getElementById("status"),
    attempts: document.getElementById("attempts"),
    result: document.getElementById("result"),
    resultLine: document.getElementById("resultLine"),
    reportLink: document.getElementById("reportLink"),
    copyBtn: document.getElementById("copyBtn"),
    loadError: document.getElementById("loadError"),
    retryBtn: document.getElementById("retryBtn"),
    howBtn: document.getElementById("howBtn"),
    howDialog: document.getElementById("howDialog"),
    confetti: document.getElementById("confetti"),
  };

  const DEFAULT_STATUS = "Five guesses. Every miss uncovers a little more.";
  const STORAGE_PREFIX = "whosebio:v1:";
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  const state = {
    puzzle: null,
    bio: "",
    maxAttempts: 5,
    creators: [],
    wrong: 0,
    hints: [],
    result: null,
    busy: false,
    loading: true,
    failed: false,
    prelaunch: false,
    closed: false,
    selected: null,
    filtered: [],
    activeIndex: -1,
    storageKey: null,
  };

  let copyTimer = null;

  // Helpers

  function normalize(value) {
    return String(value)
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[\u2019\u2018]/g, "'")
      .trim();
  }

  function redactBar(className) {
    const span = document.createElement("span");
    span.className = "redact " + className;
    return span;
  }

  function hintOf(type) {
    return state.hints.find((hint) => hint && hint.type === type);
  }

  function formatCount(count) {
    const value = Number(count);
    if (!Number.isFinite(value)) return "";
    return new Intl.NumberFormat("en", {
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  }

  function initials(name) {
    return String(name)
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((word) => word[0].toUpperCase())
      .join("");
  }

  function usedAttempts() {
    if (!state.result) return state.wrong;
    return state.result.correct ? state.wrong + 1 : state.maxAttempts;
  }

  function statusForState() {
    if (state.wrong === 0) return DEFAULT_STATUS;
    const left = state.maxAttempts - state.wrong;
    return left <= 1 ? "Not them. Last guess." : `Not them. ${left} guesses left.`;
  }

  function setStatus(text) {
    el.status.textContent = text;
  }

  // Rendering

  function renderCard() {
    const result = state.result;

    el.name.replaceChildren();
    if (result && result.answer) {
      el.name.textContent = result.answer.name;
    } else {
      const firstLetter = hintOf("first_letter");
      if (firstLetter) {
        const initial = document.createElement("span");
        initial.className = "initial";
        initial.textContent = String(firstLetter.value).slice(0, 1).toUpperCase();
        el.name.append(initial, redactBar("redact-name-rest"));
      } else {
        el.name.append(redactBar("redact-name"));
      }
    }

    el.handle.replaceChildren();
    if (result && result.answer) {
      el.handle.textContent = "@" + result.answer.handle;
    } else {
      el.handle.append(redactBar("redact-handle"));
    }

    el.followers.replaceChildren();
    el.followers.className = "stat-value";
    const range = hintOf("follower_range");
    if (result && result.answer && Number.isFinite(Number(result.answer.followers))) {
      el.followers.textContent = formatCount(result.answer.followers);
    } else if (range) {
      el.followers.textContent = String(range.value);
    } else {
      el.followers.append(redactBar("redact-followers"));
    }

    const niche = hintOf("niche");
    if (niche) {
      el.niche.className = "tag";
      el.niche.textContent = String(niche.value);
      el.niche.hidden = false;
    } else if (result) {
      el.niche.hidden = true;
    } else {
      el.niche.hidden = false;
      el.niche.className = "redact redact-niche";
      el.niche.textContent = "";
    }

    const verified = hintOf("verified");
    if (!verified) {
      el.verified.hidden = true;
    } else {
      const isVerified = verified.value === true;
      el.verified.hidden = false;
      el.verified.textContent = isVerified ? "✓" : "✕";
      el.verified.className = isVerified ? "verified" : "verified is-unverified";
      el.verified.setAttribute(
        "aria-label",
        isVerified ? "Verified account" : "Not verified"
      );
    }

    if (result && result.answer) {
      el.avatar.classList.add("is-revealed");
      el.avatarMark.textContent = initials(result.answer.name);
    } else {
      el.avatar.classList.remove("is-revealed");
      el.avatarMark.textContent = "?";
    }

    if (result) {
      el.stamp.hidden = false;
      el.stamp.textContent = result.correct ? "solved" : "unsolved";
      el.stamp.className = "stamp" + (result.correct ? "" : " is-loss");
    } else {
      el.stamp.hidden = true;
    }
  }

  function ensurePips(count) {
    if (el.attempts.querySelectorAll(".pip").length === count) return;
    const pips = [];
    for (let i = 0; i < count; i += 1) {
      const pip = document.createElement("span");
      pip.className = "pip";
      pips.push(pip);
    }
    el.attempts.replaceChildren(...pips);
  }

  function renderAttempts() {
    ensurePips(state.maxAttempts);
    const used = usedAttempts();
    const pips = el.attempts.querySelectorAll(".pip");

    pips.forEach((pip, index) => {
      pip.classList.remove("is-wrong", "is-right");
      if (index < used) {
        const isWinning =
          state.result && state.result.correct && index === used - 1;
        pip.classList.add(isWinning ? "is-right" : "is-wrong");
      }
    });

    el.attempts.setAttribute(
      "aria-label",
      `${used} of ${state.maxAttempts} guesses used`
    );
  }

  function renderResult() {
    if (!state.result) return;
    const used = usedAttempts();
    el.resultLine.textContent = state.result.correct
      ? `Got it in ${used}.`
      : "Out of guesses.";
  }

  function render() {
    const over = Boolean(state.result);

    renderCard();
    renderAttempts();
    renderResult();

    el.form.hidden = over || state.failed || state.prelaunch;
    el.loadError.hidden = !state.failed;
    el.statusRow.hidden = state.failed || state.prelaunch;
    el.status.hidden = over;
    el.result.hidden = !over;
    el.puzzleBadge.hidden = state.puzzle === null;

    el.input.disabled = state.loading || state.busy || state.closed;
    el.guessBtn.disabled = state.loading || state.busy || state.closed;
  }

  // Persistence

  function restore() {
    state.storageKey = STORAGE_PREFIX + state.puzzle;

    try {
      for (let i = localStorage.length - 1; i >= 0; i -= 1) {
        const key = localStorage.key(i);
        if (key && key.startsWith(STORAGE_PREFIX) && key !== state.storageKey) {
          localStorage.removeItem(key);
        }
      }
    } catch {
      // Storage can be unavailable; the game still works for this visit.
    }

    let saved = null;
    try {
      saved = JSON.parse(localStorage.getItem(state.storageKey) || "null");
    } catch {
      return;
    }
    if (!saved || typeof saved !== "object") return;

    if (Number.isInteger(saved.wrong)) {
      state.wrong = Math.min(Math.max(saved.wrong, 0), state.maxAttempts);
    }
    if (Array.isArray(saved.hints)) {
      state.hints = saved.hints.filter(
        (hint) => hint && typeof hint.type === "string"
      );
    }
    if (saved.result && typeof saved.result === "object" && saved.result.answer) {
      state.result = {
        correct: Boolean(saved.result.correct),
        answer: {
          name: String(saved.result.answer.name || ""),
          handle: String(saved.result.answer.handle || ""),
          followers: Number(saved.result.answer.followers),
        },
      };
      if (!state.result.correct) {
        state.wrong = state.maxAttempts;
      }
    }
  }

  function persist() {
    if (!state.storageKey) return;
    try {
      localStorage.setItem(
        state.storageKey,
        JSON.stringify({
          wrong: state.wrong,
          hints: state.hints,
          result: state.result,
        })
      );
    } catch {
      // Ignore quota and privacy-mode failures.
    }
  }

  // Network

  async function requestJSON(url, options) {
    const response = await fetch(url, options);
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (!response.ok) {
      const error = new Error(
        (data && data.error) || `Request failed (${response.status})`
      );
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function launchMessage(launchDate) {
    const start = new Date(`${launchDate}T00:00:00Z`);
    if (Number.isNaN(start.getTime())) return "The first puzzle starts soon.";
    const when = new Intl.DateTimeFormat(undefined, {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short",
    }).format(start);
    return `The first puzzle starts ${when}.`;
  }

  async function init() {
    state.loading = true;
    state.failed = false;
    render();

    try {
      const [daily, creators] = await Promise.all([
        requestJSON("/api/daily"),
        requestJSON("/api/creators"),
      ]);

      state.creators = Array.isArray(creators) ? creators : [];

      if (daily.prelaunch) {
        state.prelaunch = true;
        state.loading = false;
        el.bio.textContent = launchMessage(daily.launch_date);
        render();
        return;
      }

      state.puzzle = daily.puzzle;
      state.bio = daily.bio;
      state.maxAttempts = daily.max_attempts || 5;

      el.puzzleNumber.textContent = String(daily.puzzle);
      el.bio.textContent = daily.bio;
      el.reportLink.href = `/report?puzzle=${daily.puzzle}&from=result`;
      document.title = `WhoseBio #${daily.puzzle}`;

      restore();
      state.loading = false;
      render();
      setStatus(statusForState());

      if (!state.result) {
        el.input.disabled = false;
        el.guessBtn.disabled = false;
      }
    } catch {
      state.loading = false;
      state.failed = true;
      el.bio.textContent = "Today's bio is unavailable.";
      render();
    }
  }

  // Autocomplete

  function matchRank(creator, query) {
    const name = normalize(creator.name);
    const aliases = Array.isArray(creator.aliases)
      ? creator.aliases.map(normalize)
      : [];

    if (name.startsWith(query)) return 0;
    if (aliases.some((alias) => alias.startsWith(query))) return 1;
    if (name.includes(query)) return 2;
    if (aliases.some((alias) => alias.includes(query))) return 3;
    return null;
  }

  function updateSuggestions() {
    const query = normalize(el.input.value);
    if (!query) {
      closeList();
      return;
    }

    state.filtered = state.creators
      .map((creator) => ({ creator, rank: matchRank(creator, query) }))
      .filter((entry) => entry.rank !== null)
      .sort(
        (a, b) =>
          a.rank - b.rank || a.creator.name.localeCompare(b.creator.name)
      )
      .slice(0, 8)
      .map((entry) => entry.creator);

    state.activeIndex = -1;
    renderSuggestions();
  }

  function renderSuggestions() {
    el.list.replaceChildren();

    if (state.filtered.length === 0) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = "Nobody by that name. Try another spelling.";
      el.list.append(empty);
    } else {
      state.filtered.forEach((creator, index) => {
        const item = document.createElement("li");
        item.id = `guess-option-${creator.id}`;
        item.dataset.index = String(index);
        item.setAttribute("role", "option");
        item.setAttribute("aria-selected", "false");
        item.textContent = creator.name;
        el.list.append(item);
      });
    }

    el.list.hidden = false;
    el.input.setAttribute("aria-expanded", "true");
    el.input.removeAttribute("aria-activedescendant");
  }

  function closeList() {
    el.list.hidden = true;
    el.input.setAttribute("aria-expanded", "false");
    el.input.removeAttribute("aria-activedescendant");
    state.activeIndex = -1;
  }

  function moveActive(direction) {
    const count = state.filtered.length;
    if (count === 0) return;

    state.activeIndex =
      (state.activeIndex + direction + count) % count;

    const items = el.list.querySelectorAll('li[role="option"]');
    items.forEach((item, index) => {
      item.setAttribute(
        "aria-selected",
        index === state.activeIndex ? "true" : "false"
      );
    });

    const active = items[state.activeIndex];
    if (active) {
      el.input.setAttribute("aria-activedescendant", active.id);
      active.scrollIntoView({ block: "nearest" });
    }
  }

  function choose(creator) {
    if (!creator) return;
    state.selected = creator;
    el.input.value = creator.name;
    closeList();
    setStatus(statusForState());
    el.input.focus();
  }

  function resolveGuess() {
    if (state.selected) return state.selected;

    const query = normalize(el.input.value);
    if (!query) return null;

    const exact = state.creators.find((creator) => {
      if (normalize(creator.name) === query) return true;
      return Array.isArray(creator.aliases)
        ? creator.aliases.some((alias) => normalize(alias) === query)
        : false;
    });
    if (exact) return exact;

    return state.filtered.length === 1 ? state.filtered[0] : null;
  }

  // Game

  function setBusy(busy) {
    state.busy = busy;
    el.form.setAttribute("aria-busy", busy ? "true" : "false");
    el.input.disabled = busy || state.loading || state.closed;
    el.guessBtn.disabled = busy || state.loading || state.closed;
  }

  async function submitGuess(event) {
    event.preventDefault();
    if (state.busy || state.result || state.loading || state.failed) return;

    const creator = resolveGuess();
    if (!creator) {
      setStatus("Pick a creator from the list.");
      if (normalize(el.input.value)) updateSuggestions();
      el.input.focus();
      return;
    }

    setBusy(true);
    const attempt = state.wrong + 1;
    let refocus = false;

    try {
      const data = await requestJSON("/api/guess", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          puzzle: state.puzzle,
          creator_id: creator.id,
          attempt,
        }),
      });

      if (data.game_over) {
        if (!data.correct) state.wrong = attempt;
        state.result = { correct: Boolean(data.correct), answer: data.answer };
        persist();
        render();
        if (data.correct) celebrate();
      } else {
        state.wrong = attempt;
        if (data.hint) state.hints.push(data.hint);
        persist();
        render();
        setStatus(statusForState());
        el.input.value = "";
        state.selected = null;
        closeList();
        refocus = true;
      }
    } catch (error) {
      if (error.status === 404) {
        state.closed = true;
        setStatus("This puzzle has closed. Refresh for today's bio.");
      } else {
        setStatus("That guess did not go through. Try again.");
      }
    } finally {
      setBusy(false);
      if (refocus && !state.result && !state.closed) el.input.focus();
    }
  }

  // Share

  function buildShareText() {
    if (!state.result) return "";

    const used = usedAttempts();
    const marks = [];
    for (let i = 0; i < used; i += 1) {
      marks.push(
        state.result.correct && i === used - 1 ? "\u{1F7E9}" : "\u{1F7E5}"
      );
    }
    const tail = state.result.correct
      ? `got it in ${used}`
      : `X/${state.maxAttempts}`;

    return `WhoseBio #${state.puzzle} ${marks.join("")} ${tail}`;
  }

  function legacyCopy(text) {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.top = "-1000px";
    document.body.append(textarea);
    textarea.select();
    try {
      document.execCommand("copy");
    } catch {
      // Nothing else we can do.
    }
    textarea.remove();
  }

  async function copyResult() {
    if (!state.result) return;
    const text = buildShareText();

    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        legacyCopy(text);
      }
    } catch {
      legacyCopy(text);
    }

    el.copyBtn.textContent = "Copied";
    el.copyBtn.classList.add("is-copied");
    clearTimeout(copyTimer);
    copyTimer = window.setTimeout(() => {
      el.copyBtn.textContent = "Copy";
      el.copyBtn.classList.remove("is-copied");
    }, 2000);
  }

  function celebrate() {
    if (reduceMotion.matches) return;

    const colors = ["#D4F24C", "#FF4B3E", "#FFFCF2", "#17B26A"];
    const rect = el.card.getBoundingClientRect();
    const originX = rect.left + rect.width / 2;
    const originY = rect.top + rect.height / 2;

    for (let i = 0; i < 28; i += 1) {
      const piece = document.createElement("span");
      piece.className = "confetti-piece";
      piece.style.background = colors[i % colors.length];
      piece.style.left = `${originX}px`;
      piece.style.top = `${originY}px`;
      piece.style.width = `${6 + Math.random() * 6}px`;
      piece.style.height = `${9 + Math.random() * 8}px`;
      el.confetti.append(piece);

      const drift = (Math.random() - 0.5) * rect.width * 1.25;
      const fall = window.innerHeight * (0.35 + Math.random() * 0.45);
      const spin = Math.random() * 720 - 360;

      const animation = piece.animate(
        [
          { transform: "translate(0, 0) rotate(0deg)", opacity: 1 },
          {
            transform: `translate(${drift}px, ${fall}px) rotate(${spin}deg)`,
            opacity: 0,
          },
        ],
        {
          duration: 700 + Math.random() * 500,
          delay: Math.random() * 120,
          easing: "cubic-bezier(0.2, 0.6, 0.3, 1)",
          fill: "forwards",
        }
      );
      animation.onfinish = () => piece.remove();
    }
  }

  // Events

  el.input.addEventListener("input", () => {
    if (state.selected && el.input.value !== state.selected.name) {
      state.selected = null;
    }
    updateSuggestions();
  });

  el.input.addEventListener("focus", () => {
    if (el.input.value.trim()) updateSuggestions();
  });

  el.input.addEventListener("keydown", (event) => {
    const open = !el.list.hidden;

    if (event.key === "ArrowDown") {
      if (!open) {
        updateSuggestions();
        if (el.list.hidden) return;
      }
      event.preventDefault();
      moveActive(1);
    } else if (event.key === "ArrowUp") {
      if (!open) return;
      event.preventDefault();
      moveActive(-1);
    } else if (event.key === "Enter") {
      if (open && state.activeIndex >= 0) {
        event.preventDefault();
        choose(state.filtered[state.activeIndex]);
      }
    } else if (event.key === "Escape") {
      if (open) {
        event.preventDefault();
        closeList();
      }
    } else if (event.key === "Tab") {
      closeList();
    }
  });

  el.list.addEventListener("pointerdown", (event) => {
    const item = event.target.closest('li[data-index]');
    if (!item) return;
    event.preventDefault();
    const creator = state.filtered[Number(item.dataset.index)];
    choose(creator);
  });

  document.addEventListener("pointerdown", (event) => {
    if (!el.field.contains(event.target)) closeList();
  });

  el.form.addEventListener("submit", submitGuess);
  el.copyBtn.addEventListener("click", copyResult);
  el.retryBtn.addEventListener("click", () => window.location.reload());

  el.howBtn.addEventListener("click", () => {
    el.howDialog.showModal();
  });

  el.howDialog.addEventListener("click", (event) => {
    if (event.target === el.howDialog) el.howDialog.close();
  });

  init();
})();
