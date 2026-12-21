/* ==========================================================================
   FSLab Desk — Lightweight Vanilla Client Interactions
   - Collapsible sidebar persistence
   - Cmd/Ctrl+K global search dropdown
   - Modal helpers
   - Kanban drag-and-drop status transitions (CSRF-protected)
   - Live duplicate lead check on lead form
   - Smooth AJAX chat polling & send without full page reloads
   - Unread badge background sync
   ========================================================================== */

(function () {
  "use strict";

  function getCookie(name) {
    const cookies = document.cookie ? document.cookie.split(";") : [];
    for (let i = 0; i < cookies.length; i++) {
      const c = cookies[i].trim();
      if (c.startsWith(name + "=")) {
        return decodeURIComponent(c.substring(name.length + 1));
      }
    }
    return "";
  }

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content) return meta.content;
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input && input.value) return input.value;
    return getCookie("fslab_csrftoken") || getCookie("csrftoken");
  }

  // ---------- Sidebar Collapse & Mobile Drawer ----------
  const SIDEBAR_KEY = "fslab_sidebar_collapsed";
  if (window.innerWidth > 860 && localStorage.getItem(SIDEBAR_KEY) === "1") {
    document.body.classList.add("sidebar-collapsed");
  }

  document.querySelectorAll("[data-sidebar-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (window.innerWidth <= 860) {
        document.body.classList.toggle("sidebar-mobile-open");
      } else {
        document.body.classList.toggle("sidebar-collapsed");
        localStorage.setItem(
          SIDEBAR_KEY,
          document.body.classList.contains("sidebar-collapsed") ? "1" : "0"
        );
      }
    });
  });

  const mobileBackdrop = document.querySelector("[data-mobile-backdrop]");
  if (mobileBackdrop) {
    mobileBackdrop.addEventListener("click", () => {
      document.body.classList.remove("sidebar-mobile-open");
    });
  }

  // ---------- Global Search (Cmd/Ctrl + K) ----------
  const searchInput = document.getElementById("globalSearchInput");
  const searchDropdown = document.getElementById("globalSearchDropdown");
  let searchTimer = null;

  if (searchInput && searchDropdown) {
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInput.focus();
      } else if (e.key === "Escape") {
        searchDropdown.classList.remove("open");
      }
    });

    searchInput.addEventListener("input", () => {
      const q = searchInput.value.trim();
      clearTimeout(searchTimer);
      if (q.length < 2) {
        searchDropdown.classList.remove("open");
        searchDropdown.innerHTML = "";
        return;
      }
      searchTimer = setTimeout(async () => {
        try {
          const resp = await fetch(`/api/search/?q=${encodeURIComponent(q)}`, {
            headers: { "X-Requested-With": "XMLHttpRequest" },
          });
          if (!resp.ok) return;
          const data = await resp.json();
          if (!data.results || data.results.length === 0) {
            searchDropdown.innerHTML =
              '<div class="search-result-item"><span class="text-muted">No matching records found.</span></div>';
          } else {
            searchDropdown.innerHTML = data.results
              .map(
                (item) => `
              <a class="search-result-item" href="${item.url}">
                <div>
                  <div style="font-weight:500;color:var(--text-primary)">${escapeHtml(item.title)}</div>
                  <div class="mono text-muted" style="font-size:11px">${escapeHtml(item.subtitle)}</div>
                </div>
                <span class="badge badge-slate">${escapeHtml(item.type)}</span>
              </a>`
              )
              .join("");
          }
          searchDropdown.classList.add("open");
        } catch (_) {}
      }, 220);
    });

    document.addEventListener("click", (e) => {
      if (!searchInput.contains(e.target) && !searchDropdown.contains(e.target)) {
        searchDropdown.classList.remove("open");
      }
    });
  }

  // ---------- One-Click Copy Helpers (Credentials & Handles) ----------
  async function copyTextToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }

  document.querySelectorAll("[data-copy-target], [data-copy-text]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      let text = btn.getAttribute("data-copy-text") || "";
      const targetId = btn.getAttribute("data-copy-target");
      if (targetId) {
        const el = document.getElementById(targetId);
        if (el) {
          text = el.tagName === "TEXTAREA" || el.tagName === "INPUT" ? el.value : el.textContent;
        }
      }
      text = (text || "").trim();
      if (!text) return;

      const originalLabel = btn.textContent;
      try {
        await copyTextToClipboard(text);
        btn.textContent = "Copied!";
        setTimeout(() => {
          btn.textContent = originalLabel;
        }, 1800);
      } catch (_) {}
    });
  });

  // ---------- Modals ----------
  document.querySelectorAll("[data-open-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-open-modal");
      const modal = document.getElementById(id);
      if (modal) modal.classList.add("open");
    });
  });

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const modal = btn.closest(".modal-backdrop");
      if (modal) modal.classList.remove("open");
    });
  });

  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.classList.remove("open");
    });
  });

  // ---------- Chat Notification Sound (Optional, Subtle Web Audio Ping) ----------
  const SOUND_MUTED_KEY = "fslab_chat_sound_muted";
  let audioCtx = null;
  let lastPingAt = 0;

  function isSoundMuted() {
    return localStorage.getItem(SOUND_MUTED_KEY) === "1";
  }

  function syncSoundToggleButtons() {
    const muted = isSoundMuted();
    document.querySelectorAll("[data-chat-sound-toggle]").forEach((btn) => {
      btn.classList.toggle("is-muted", muted);
      btn.setAttribute("aria-pressed", muted ? "true" : "false");
      btn.setAttribute(
        "title",
        muted ? "Chat sound muted (click to unmute)" : "Chat sound on (click to mute)"
      );
      const label = btn.querySelector("[data-sound-label]");
      if (label) label.textContent = muted ? "Muted" : "Sound On";
    });
  }

  function playNotificationPing() {
    if (isSoundMuted()) return;
    const nowMs = Date.now();
    if (nowMs - lastPingAt < 1500) return;
    lastPingAt = nowMs;

    try {
      const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextCtor) return;
      if (!audioCtx) audioCtx = new AudioContextCtor();
      if (audioCtx.state === "suspended") {
        audioCtx.resume().catch(() => {});
      }

      const t0 = audioCtx.currentTime;
      const gain = audioCtx.createGain();
      gain.gain.setValueAtTime(0.0001, t0);
      gain.gain.exponentialRampToValueAtTime(0.055, t0 + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.22);
      gain.connect(audioCtx.destination);

      const osc1 = audioCtx.createOscillator();
      osc1.type = "sine";
      osc1.frequency.setValueAtTime(660, t0);
      osc1.frequency.exponentialRampToValueAtTime(880, t0 + 0.09);
      osc1.connect(gain);
      osc1.start(t0);
      osc1.stop(t0 + 0.23);
    } catch (_) {}
  }

  document.querySelectorAll("[data-chat-sound-toggle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextMuted = !isSoundMuted();
      localStorage.setItem(SOUND_MUTED_KEY, nextMuted ? "1" : "0");
      syncSoundToggleButtons();
      if (!nextMuted) {
        lastPingAt = 0;
        playNotificationPing();
      }
    });
  });
  syncSoundToggleButtons();

  // ---------- WhatsApp-Style Tick & Presence Helpers ----------
  function renderTickHtml(status, deliveredAt, readAt) {
    if (status === "read") {
      const tip = readAt ? `Read · ${readAt} UTC` : "Read";
      return `<span class="msg-tick-wrap msg-tick-read" data-msg-tick data-status="read" title="${escapeHtml(tip)}"><svg class="msg-tick" viewBox="0 0 20 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-label="Read"><path d="M1.5 6.5L5 10L12.5 2.5"/><path d="M6.5 6.5L10 10L17.5 2.5"/></svg></span>`;
    }
    if (status === "delivered") {
      const tip = deliveredAt ? `Delivered · ${deliveredAt} UTC` : "Delivered";
      return `<span class="msg-tick-wrap msg-tick-delivered" data-msg-tick data-status="delivered" title="${escapeHtml(tip)}"><svg class="msg-tick" viewBox="0 0 20 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-label="Delivered"><path d="M1.5 6.5L5 10L12.5 2.5"/><path d="M6.5 6.5L10 10L17.5 2.5"/></svg></span>`;
    }
    return `<span class="msg-tick-wrap msg-tick-sent" data-msg-tick data-status="sent" title="Sent"><svg class="msg-tick msg-tick-single" viewBox="0 0 16 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-label="Sent"><path d="M2.5 6.5L6 10L13.5 2.5"/></svg></span>`;
  }

  function updatePresenceContainer(el, presence) {
    if (!el || !presence) return;
    const isOnline = !!presence.is_online;
    if (el.classList.contains("presence-pill")) {
      el.classList.toggle("online", isOnline);
      el.classList.toggle("offline", !isOnline);
    }
    const dot = el.querySelector(".presence-dot");
    if (dot) {
      dot.classList.toggle("online", isOnline);
      dot.classList.toggle("offline", !isOnline);
    }
    const label = el.querySelector(".presence-label");
    if (label) {
      label.textContent = presence.label || (isOnline ? "Online" : "Offline");
      label.classList.toggle("online", isOnline);
    }
  }

  function applyThreadPresenceMap(threadPresence) {
    if (!threadPresence) return;
    Object.keys(threadPresence).forEach((tid) => {
      const info = threadPresence[tid];
      if (!info) return;
      const el = document.querySelector(`[data-thread-presence="${tid}"]`);
      if (el) updatePresenceContainer(el, info);
      const avatarDot = document.querySelector(`[data-thread-dot="${tid}"]`);
      if (avatarDot) {
        avatarDot.classList.toggle("online", !!info.is_online);
        avatarDot.classList.toggle("offline", !info.is_online);
      }
    });
  }

  // ---------- Tabs ----------
  document.querySelectorAll("[data-tab-group]").forEach((group) => {
    const buttons = group.querySelectorAll("[data-tab-target]");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.getAttribute("data-tab-target");
        buttons.forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const container = group.closest(".panel") || document;
        container.querySelectorAll(".tab-pane").forEach((pane) => {
          const isActive = pane.id === targetId;
          pane.classList.toggle("active", isActive);
          if (isActive && typeof pane._fslabPollNow === "function") {
            pane._fslabPollNow();
          }
        });
      });
    });
  });

  // ---------- Kanban Drag & Drop ----------
  const kanbanBoard = document.querySelector("[data-kanban-board]");
  if (kanbanBoard) {
    let draggedCard = null;

    kanbanBoard.querySelectorAll(".kanban-card").forEach((card) => {
      card.addEventListener("dragstart", () => {
        draggedCard = card;
        card.classList.add("dragging");
      });
      card.addEventListener("dragend", () => {
        card.classList.remove("dragging");
        draggedCard = null;
      });
    });

    kanbanBoard.querySelectorAll(".kanban-column").forEach((col) => {
      col.addEventListener("dragover", (e) => {
        e.preventDefault();
        col.classList.add("drag-over");
      });
      col.addEventListener("dragleave", () => {
        col.classList.remove("drag-over");
      });
      col.addEventListener("drop", async (e) => {
        e.preventDefault();
        col.classList.remove("drag-over");
        if (!draggedCard) return;

        const targetStatus = col.getAttribute("data-status");
        const currentStatus = draggedCard.getAttribute("data-status");
        const leadId = draggedCard.getAttribute("data-lead-id");
        if (!leadId || targetStatus === currentStatus) return;

        const cardsContainer = col.querySelector(".kanban-col-cards");
        cardsContainer.prepend(draggedCard);
        draggedCard.setAttribute("data-status", targetStatus);

        const body = new URLSearchParams();
        body.append("status", targetStatus);
        try {
          const resp = await fetch(`/leads/${leadId}/status/`, {
            method: "POST",
            headers: {
              "X-CSRFToken": getCsrfToken(),
              "X-Requested-With": "XMLHttpRequest",
              "Content-Type": "application/x-www-form-urlencoded",
            },
            body: body.toString(),
          });
          if (!resp.ok) {
            window.location.reload();
          }
        } catch (_) {
          window.location.reload();
        }
      });
    });
  }

  // ---------- Live Duplicate Lead Guard ----------
  const dupWarningBox = document.getElementById("duplicateGuardAlert");
  const emailField = document.getElementById("id_email");
  const websiteField = document.getElementById("id_website_url");
  if (dupWarningBox && (emailField || websiteField)) {
    let dupTimer = null;
    const excludeId = dupWarningBox.getAttribute("data-exclude-id") || "";

    const runDupCheck = () => {
      clearTimeout(dupTimer);
      dupTimer = setTimeout(async () => {
        const emailVal = emailField ? emailField.value.trim() : "";
        const webVal = websiteField ? websiteField.value.trim() : "";
        if (!emailVal && !webVal) {
          dupWarningBox.style.display = "none";
          return;
        }
        try {
          const params = new URLSearchParams({
            email: emailVal,
            website_url: webVal,
            exclude_id: excludeId,
          });
          const resp = await fetch(`/api/leads/duplicate-check/?${params.toString()}`, {
            headers: { "X-Requested-With": "XMLHttpRequest" },
          });
          if (!resp.ok) return;
          const data = await resp.json();
          if (data.duplicate) {
            let linkHtml = data.lead_url
              ? ` <a href="${data.lead_url}" style="text-decoration:underline;font-weight:600">View lead →</a>`
              : "";
            dupWarningBox.innerHTML = `<strong>Duplicate Guard:</strong> ${escapeHtml(data.message)}${linkHtml}`;
            dupWarningBox.style.display = "flex";
          } else {
            dupWarningBox.style.display = "none";
          }
        } catch (_) {}
      }, 320);
    };

    if (emailField) emailField.addEventListener("blur", runDupCheck);
    if (websiteField) websiteField.addEventListener("blur", runDupCheck);
  }

  // ---------- Live Chat Thread Polling & AJAX Submit ----------
  document.querySelectorAll("[data-chat-widget]").forEach((widget) => {
    const threadId = widget.getAttribute("data-thread-id");
    const messagesBox = widget.querySelector("[data-chat-messages]");
    const headerPresenceEl = widget.querySelector("[data-header-presence]");
    const form = widget.querySelector("[data-chat-form]");
    const bodyInput = form ? form.querySelector('input[name="body"], textarea[name="body"]') : null;
    const fileInput = form ? form.querySelector('input[type="file"]') : null;
    const fileLabel = form ? form.querySelector("[data-file-label]") : null;
    let lastMsgId = parseInt(widget.getAttribute("data-last-msg-id") || "0", 10);

    function scrollToBottom() {
      if (messagesBox) messagesBox.scrollTop = messagesBox.scrollHeight;
    }

    function appendMessage(m) {
      if (!messagesBox) return false;
      if (messagesBox.querySelector(`[data-msg-id="${m.id}"]`)) return false;
      const emptyState = messagesBox.querySelector("[data-chat-empty]");
      if (emptyState) emptyState.remove();

      const row = document.createElement("div");
      row.className = `chat-bubble-row ${m.is_own ? "own" : ""}`;
      row.setAttribute("data-msg-id", m.id);

      let attachmentHtml = "";
      if (m.attachment_url) {
        attachmentHtml = `
          <div style="margin-top:6px;">
            <a class="btn btn-sm" href="${m.attachment_url}">
              Attachment: ${escapeHtml(m.attachment_name || "Download")}
            </a>
          </div>`;
      }

      const tickHtml = m.is_own
        ? renderTickHtml(m.delivery_status || "sent", m.delivered_at, m.read_at)
        : "";

      row.innerHTML = `
        <div class="chat-meta">
          <strong>${escapeHtml(m.sender_name)}</strong>
          <span class="mono">${escapeHtml(m.created_at)}</span>
          ${tickHtml}
        </div>
        <div class="chat-bubble">${escapeHtml(m.body || "")}${attachmentHtml}</div>
      `;
      messagesBox.appendChild(row);
      if (m.id > lastMsgId) lastMsgId = m.id;
      scrollToBottom();
      return true;
    }

    function applyReceipts(receipts) {
      if (!receipts || !messagesBox) return;
      Object.keys(receipts).forEach((msgId) => {
        const info = receipts[msgId];
        const row = messagesBox.querySelector(`.chat-bubble-row.own[data-msg-id="${msgId}"]`);
        if (!row) return;
        const currentTick = row.querySelector("[data-msg-tick]");
        if (currentTick && currentTick.getAttribute("data-status") === info.status) {
          return;
        }
        const temp = document.createElement("span");
        temp.innerHTML = renderTickHtml(info.status, info.delivered_at, info.read_at);
        const nextTick = temp.firstElementChild;
        if (currentTick && nextTick) {
          currentTick.replaceWith(nextTick);
        } else if (nextTick) {
          const meta = row.querySelector(".chat-meta");
          if (meta) meta.appendChild(nextTick);
        }
      });
    }

    async function pollThread() {
      if (document.hidden) return;
      if (widget.offsetParent === null) return;
      try {
        const resp = await fetch(
          `/communications/api/threads/${threadId}/messages/?after_id=${lastMsgId}`,
          { headers: { "X-Requested-With": "XMLHttpRequest" } }
        );
        if (!resp.ok) return;
        const data = await resp.json();
        let hasIncomingNew = false;
        if (data.messages && data.messages.length) {
          data.messages.forEach((m) => {
            const added = appendMessage(m);
            if (added && !m.is_own) hasIncomingNew = true;
          });
        }
        if (hasIncomingNew) {
          playNotificationPing();
        }
        if (data.receipts) {
          applyReceipts(data.receipts);
        }
        if (data.counterparty_presence) {
          updatePresenceContainer(headerPresenceEl, data.counterparty_presence);
          const listItemEl = document.querySelector(`[data-thread-presence="${threadId}"]`);
          if (listItemEl) updatePresenceContainer(listItemEl, data.counterparty_presence);
          const listDot = document.querySelector(`[data-thread-dot="${threadId}"]`);
          if (listDot) {
            listDot.classList.toggle("online", !!data.counterparty_presence.is_online);
            listDot.classList.toggle("offline", !data.counterparty_presence.is_online);
          }
        }
      } catch (_) {}
    }

    widget._fslabPollNow = pollThread;
    scrollToBottom();

    if (fileInput && fileLabel) {
      fileInput.addEventListener("change", () => {
        fileLabel.textContent = fileInput.files.length ? fileInput.files[0].name : "";
      });
    }

    if (form) {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(form);
        try {
          const resp = await fetch(`/communications/api/threads/${threadId}/send/`, {
            method: "POST",
            headers: {
              "X-CSRFToken": getCsrfToken(),
              "X-Requested-With": "XMLHttpRequest",
            },
            body: fd,
          });
          const data = await resp.json();
          if (resp.ok && data.message) {
            appendMessage(data.message);
            if (bodyInput) bodyInput.value = "";
            if (fileInput) fileInput.value = "";
            if (fileLabel) fileLabel.textContent = "";
          } else if (data.error) {
            alert(data.error);
          }
        } catch (_) {}
      });
    }

    // Smooth background poll every 4 seconds while visible
    setInterval(pollThread, 4000);
  });

  // ---------- Periodic Unread Badge, Presence & Sound Ping Refresh ----------
  const chatBadge = document.getElementById("sidebarChatBadge");
  const notifBadge = document.getElementById("topbarNotifBadge");
  let lastUnreadChat = chatBadge ? parseInt(chatBadge.textContent.trim() || "0", 10) || 0 : 0;

  if (chatBadge || notifBadge) {
    setInterval(async () => {
      if (document.hidden) return;
      try {
        const resp = await fetch("/communications/api/unread-counts/", {
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
        if (!resp.ok) return;
        const data = await resp.json();
        const nextUnreadChat = Number(data.unread_chat || 0);
        if (nextUnreadChat > lastUnreadChat) {
          playNotificationPing();
        }
        lastUnreadChat = nextUnreadChat;

        if (chatBadge) {
          chatBadge.textContent = nextUnreadChat;
          chatBadge.classList.toggle("hidden", !nextUnreadChat);
        }
        if (notifBadge) {
          notifBadge.textContent = data.unread_notifications;
          notifBadge.classList.toggle("hidden", !data.unread_notifications);
        }
        if (data.thread_presence) {
          applyThreadPresenceMap(data.thread_presence);
        }
      } catch (_) {}
    }, 15000);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
})();
