(() => {
  const SESSION_STORAGE_KEY = "agm_session_id";
  const EXAMPLE_COMMANDS = [
    "look around",
    "take the brass lantern",
    "take brass lantern and go north",
  ];

  let sessionId = localStorage.getItem(SESSION_STORAGE_KEY) || `web_${Date.now()}`;
  let lastFailedCommand = null;
  let timerInterval = null;
  let lastCompositionEndAt = null;
  let isBusy = false;

  const workspaceEl = document.querySelector(".workspace");
  const storyLogEl = document.getElementById("story-log");
  const commandForm = document.getElementById("command-form");
  const commandInput = document.getElementById("command-input");
  const sendBtn = document.getElementById("send-btn");

  const thinkingBanner = document.getElementById("thinking-banner");
  const elapsedTimerEl = document.getElementById("elapsed-timer");
  const errorBanner = document.getElementById("error-banner");
  const errorTextEl = document.getElementById("error-text");
  const retryBtn = document.getElementById("retry-btn");
  const gameoverBanner = document.getElementById("gameover-banner");
  const gameoverTextEl = document.getElementById("gameover-text");
  const gameoverNewBtn = document.getElementById("gameover-new-btn");

  const newGameBtn = document.getElementById("new-game-btn");
  const saveBtn = document.getElementById("save-btn");
  const loadBtn = document.getElementById("load-btn");
  const debugToggleBtn = document.getElementById("debug-toggle-btn");
  const debugPanel = document.getElementById("debug-panel");
  const debugEntriesEl = document.getElementById("debug-entries");
  const debugSessionIdEl = document.getElementById("debug-session-id");

  const statRoomEl = document.getElementById("stat-room");
  const statStatusEl = document.getElementById("stat-status");
  const statHealthEl = document.getElementById("stat-health");
  const statCoinsEl = document.getElementById("stat-coins");
  const roomDescEl = document.getElementById("room-description");
  const exitsListEl = document.getElementById("exits-list");
  const roomItemsListEl = document.getElementById("room-items-list");
  const invCountEl = document.getElementById("inv-count");
  const invListEl = document.getElementById("inventory-list");
  const shopPanelEl = document.getElementById("shop-panel");
  const shopNoteEl = document.getElementById("shop-note");
  const shopListEl = document.getElementById("shop-list");
  const flagsListEl = document.getElementById("flags-list");

  const saveDialog = document.getElementById("save-dialog");
  const saveForm = document.getElementById("save-form");
  const saveNameInput = document.getElementById("save-name-input");
  const saveCancelBtn = document.getElementById("save-cancel-btn");
  const loadDialog = document.getElementById("load-dialog");
  const savesContainer = document.getElementById("saves-container");

  function setBusy(busy) {
    isBusy = busy;
    commandInput.disabled = busy;
    sendBtn.disabled = busy;
    if (busy) {
      errorBanner.hidden = true;
      thinkingBanner.hidden = false;
      const start = performance.now();
      elapsedTimerEl.textContent = "0.0s";
      clearInterval(timerInterval);
      timerInterval = setInterval(() => {
        elapsedTimerEl.textContent = `${((performance.now() - start) / 1000).toFixed(1)}s`;
      }, 100);
    } else {
      clearInterval(timerInterval);
      thinkingBanner.hidden = true;
    }
  }

  function renderIntro() {
    storyLogEl.replaceChildren();
    const card = document.createElement("div");
    card.className = "intro-card";

    const title = document.createElement("h3");
    title.textContent = "Welcome to Tidecrest Isle";
    const p = document.createElement("p");
    p.textContent =
      "A fierce gale has snuffed out the Brassbell Lighthouse beacon. " +
      "Explore the eight rooms, gather supplies, trade with Bramwell the tinker, " +
      "unlock the upper tower, and relight the bronze brazier before your health gives out.";

    const chips = document.createElement("div");
    chips.className = "example-chips";
    for (const cmd of EXAMPLE_COMMANDS) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip-btn";
      btn.textContent = cmd;
      btn.addEventListener("click", () => {
        if (!isBusy) {
          submitCommand(cmd);
        }
      });
      chips.appendChild(btn);
    }

    card.append(title, p, chips);
    storyLogEl.appendChild(card);
  }

  function appendTurn(playerText, turnResp) {
    const entry = document.createElement("div");
    entry.className = "turn-entry";

    const playerDiv = document.createElement("div");
    playerDiv.className = "player-bubble";
    playerDiv.textContent = playerText;

    const gmDiv = document.createElement("div");
    gmDiv.className = "gm-bubble";

    const hasRejected = (turnResp.actions || []).some((a) => !a.valid);
    if (turnResp.needs_clarification) {
      gmDiv.classList.add("clarification");
      const tag = document.createElement("span");
      tag.className = "bubble-tag";
      tag.textContent = "Clarification needed";
      gmDiv.appendChild(tag);
    } else if (hasRejected) {
      gmDiv.classList.add("rejected");
      const tag = document.createElement("span");
      tag.className = "bubble-tag";
      tag.textContent = "Action blocked";
      gmDiv.appendChild(tag);
    }

    const textP = document.createElement("div");
    textP.textContent = turnResp.narration;
    gmDiv.appendChild(textP);

    entry.append(playerDiv, gmDiv);
    storyLogEl.appendChild(entry);
    storyLogEl.scrollTop = storyLogEl.scrollHeight;
  }

  function renderSessionDetail(detail) {
    const st = detail.state;
    const room = detail.room;

    statRoomEl.textContent = room.name;
    statStatusEl.textContent = st.status;
    statStatusEl.className = `stat-value status-pill ${st.status}`;
    statHealthEl.textContent = `${st.health} / 10`;
    statCoinsEl.textContent = String(st.coins);
    roomDescEl.textContent = room.description;
    debugSessionIdEl.textContent = `session: ${detail.session_id}`;

    exitsListEl.replaceChildren();
    for (const ex of room.exits) {
      const li = document.createElement("li");
      li.className = "chip";
      li.textContent = ex.locked
        ? `${ex.direction} -> ${ex.room_name} (locked)`
        : `${ex.direction} -> ${ex.room_name}`;
      exitsListEl.appendChild(li);
    }

    roomItemsListEl.replaceChildren();
    if (room.items.length === 0) {
      const li = document.createElement("li");
      li.className = "chip";
      li.textContent = "None";
      roomItemsListEl.appendChild(li);
    } else {
      for (const it of room.items) {
        const li = document.createElement("li");
        li.className = "chip";
        li.textContent = it.portable ? it.name : `${it.name} (fixed)`;
        roomItemsListEl.appendChild(li);
      }
    }

    invCountEl.textContent = `${st.inventory.length} / 5`;
    invListEl.replaceChildren();
    if (detail.inventory_details.length === 0) {
      const li = document.createElement("li");
      li.className = "hint-text";
      li.textContent = "Your pack is empty.";
      invListEl.appendChild(li);
    } else {
      for (const it of detail.inventory_details) {
        const li = document.createElement("li");
        li.className = "item-row";
        const nameSpan = document.createElement("span");
        nameSpan.textContent = it.name;
        const idSpan = document.createElement("span");
        idSpan.className = "mono-tag";
        idSpan.textContent = it.id;
        li.append(nameSpan, idSpan);
        invListEl.appendChild(li);
      }
    }

    if (detail.shop) {
      shopPanelEl.hidden = false;
      shopNoteEl.textContent = `${detail.shop.name} (${detail.shop.buys_at})`;
      shopListEl.replaceChildren();
      if (detail.shop.stock.length === 0) {
        const li = document.createElement("li");
        li.className = "hint-text";
        li.textContent = "Sold out.";
        shopListEl.appendChild(li);
      } else {
        for (const s of detail.shop.stock) {
          const li = document.createElement("li");
          li.className = "item-row";
          const n = document.createElement("span");
          n.textContent = s.name;
          const p = document.createElement("strong");
          p.textContent = `${s.price} coins`;
          li.append(n, p);
          shopListEl.appendChild(li);
        }
      }
    } else {
      shopPanelEl.hidden = true;
    }

    flagsListEl.replaceChildren();
    const flagEntries = Object.entries(st.flags || {});
    if (flagEntries.length === 0) {
      const li = document.createElement("li");
      li.className = "chip";
      li.textContent = "None yet";
      flagsListEl.appendChild(li);
    } else {
      for (const [k, v] of flagEntries) {
        const li = document.createElement("li");
        li.className = "chip";
        li.textContent = `${k}: ${v}`;
        flagsListEl.appendChild(li);
      }
    }

    if (st.status === "won" || st.status === "lost") {
      gameoverBanner.hidden = false;
      gameoverTextEl.textContent =
        st.status === "won"
          ? `Victory! You relit the Brassbell Lighthouse with ${st.health}/10 health and ${st.coins} coins.`
          : "Game Over: Your health reached 0 in the storm.";
      commandInput.disabled = true;
      sendBtn.disabled = true;
    } else {
      gameoverBanner.hidden = true;
      if (!isBusy) {
        commandInput.disabled = false;
        sendBtn.disabled = false;
      }
    }

    renderDebugLogs(detail.debug_logs || []);
  }

  function renderDebugLogs(logs) {
    debugEntriesEl.replaceChildren();
    if (logs.length === 0) {
      const p = document.createElement("p");
      p.className = "hint-text";
      p.textContent = "No turns logged yet.";
      debugEntriesEl.appendChild(p);
      return;
    }

    for (const log of [...logs].reverse()) {
      const card = document.createElement("div");
      card.className = "debug-card";

      const header = document.createElement("div");
      const t = log.timings_ms || {};
      header.innerHTML = "";
      const title = document.createElement("strong");
      title.textContent = `Turn ${log.turn}: "${log.input}"`;
      const timing = document.createElement("div");
      timing.className = "mono-tag";
      timing.textContent =
        `parser=${t.parser_ms ?? 0}ms | engine=${t.engine_ms ?? 0}ms | narrator=${t.narrator_ms ?? 0}ms | total=${t.total_ms ?? 0}ms`;
      header.append(title, timing);

      const pre = document.createElement("pre");
      pre.textContent = JSON.stringify(
        {
          needs_clarification: log.needs_clarification,
          actions: log.actions,
          raw_parser: log.raw_parser,
          raw_narrator: log.raw_narrator,
        },
        null,
        2
      );

      card.append(header, pre);
      debugEntriesEl.appendChild(card);
    }
  }

  async function refreshSession() {
    const resp = await fetch(`/api/session/${encodeURIComponent(sessionId)}`);
    if (!resp.ok) {
      return false;
    }
    const detail = await resp.json();
    renderSessionDetail(detail);
    return true;
  }

  async function startNewGame() {
    sessionId = `web_${Date.now()}`;
    localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
    lastFailedCommand = null;
    errorBanner.hidden = true;
    gameoverBanner.hidden = true;

    await fetch("/api/new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId }),
    });
    renderIntro();
    await refreshSession();
    commandInput.disabled = false;
    sendBtn.disabled = false;
    commandInput.focus();
  }

  async function submitCommand(rawText) {
    const text = rawText.trim();
    if (!text || isBusy) return;

    setBusy(true);
    try {
      const resp = await fetch("/api/turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId, input: text }),
      });
      if (!resp.ok) {
        lastFailedCommand = text;
        errorTextEl.textContent = "The storyteller lost their train of thought. Try again.";
        errorBanner.hidden = false;
        return;
      }
      const data = await resp.json();
      lastFailedCommand = null;
      appendTurn(text, data);
      await refreshSession();
      commandInput.value = "";
    } catch (_err) {
      lastFailedCommand = text;
      errorTextEl.textContent = "The storyteller lost their train of thought. Try again.";
      errorBanner.hidden = false;
    } finally {
      setBusy(false);
      if (!commandInput.disabled) {
        commandInput.focus();
      }
    }
  }

  // IME-safe Enter handling
  commandInput.addEventListener("compositionend", (event) => {
    lastCompositionEndAt = event.timeStamp;
  });

  commandInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      if (event.isComposing || event.keyCode === 229) {
        return;
      }
      if (
        lastCompositionEndAt !== null &&
        Math.abs(event.timeStamp - lastCompositionEndAt) < 50
      ) {
        return;
      }
      event.preventDefault();
      commandForm.requestSubmit();
    }
  });

  commandForm.addEventListener("submit", (event) => {
    event.preventDefault();
    submitCommand(commandInput.value);
  });

  retryBtn.addEventListener("click", () => {
    if (lastFailedCommand) {
      submitCommand(lastFailedCommand);
    }
  });

  newGameBtn.addEventListener("click", startNewGame);
  gameoverNewBtn.addEventListener("click", startNewGame);

  debugToggleBtn.addEventListener("click", () => {
    const isHidden = debugPanel.hidden;
    debugPanel.hidden = !isHidden;
    workspaceEl.classList.toggle("debug-open", isHidden);
    debugToggleBtn.setAttribute("aria-expanded", String(isHidden));
  });

  // Save dialog
  saveBtn.addEventListener("click", () => {
    saveNameInput.value = `save_${new Date().toISOString().slice(11, 19).replace(/:/g, "-")}`;
    saveDialog.showModal();
  });

  saveCancelBtn.addEventListener("click", () => {
    saveDialog.close("cancel");
  });

  saveDialog.addEventListener("close", () => {
    saveDialog.returnValue = "";
  });

  saveForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const saveName = saveNameInput.value.trim();
    if (!saveName) return;
    await fetch("/api/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, save_name: saveName }),
    });
    saveDialog.close("saved");
  });

  // Load dialog
  loadBtn.addEventListener("click", async () => {
    const resp = await fetch("/api/saves");
    const data = await resp.json();
    savesContainer.replaceChildren();
    if (!data.saves || data.saves.length === 0) {
      const p = document.createElement("p");
      p.className = "hint-text";
      p.textContent = "No saved games yet.";
      savesContainer.appendChild(p);
    } else {
      for (const s of data.saves) {
        const row = document.createElement("div");
        row.className = "save-slot-row";
        const info = document.createElement("div");
        const name = document.createElement("strong");
        name.textContent = s.save_name;
        const meta = document.createElement("div");
        meta.className = "hint-text";
        meta.textContent = s.created_at.slice(0, 19).replace("T", " ");
        info.append(name, meta);

        const loadSlotBtn = document.createElement("button");
        loadSlotBtn.type = "button";
        loadSlotBtn.className = "btn btn-primary btn-small";
        loadSlotBtn.textContent = "Load";
        loadSlotBtn.addEventListener("click", async () => {
          await fetch("/api/load", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ session_id: sessionId, save_name: s.save_name }),
          });
          loadDialog.close("loaded");
          renderIntro();
          await refreshSession();
          commandInput.focus();
        });
        row.append(info, loadSlotBtn);
        savesContainer.appendChild(row);
      }
    }
    loadDialog.showModal();
  });

  loadDialog.addEventListener("close", () => {
    loadDialog.returnValue = "";
  });

  // Boot: restore existing session or create a fresh one
  (async () => {
    renderIntro();
    const ok = await refreshSession();
    if (!ok) {
      await startNewGame();
    } else {
      commandInput.focus();
    }
  })();
})();

