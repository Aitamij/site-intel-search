/**
 * Встраиваемый чат-виджет интеллектуального поиска информации на веб-сайтах.
 * Изолирован в Shadow DOM, подключается одним тегом <script data-widget-key="..." data-api-url="...">.
 * Реализует ВИ-02, ВИ-05, ВИ-06, ВИ-07, ФТ-13..ФТ-17.
 */
(function () {
  "use strict";

  const FORMAT_LABELS = {
    html: "Веб-страница",
    pdf: "PDF",
    doc: "DOC",
    docx: "DOCX",
    odt: "ODT",
    rtf: "RTF",
  };

  function generateSessionId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return "ses_" + window.crypto.randomUUID();
    }
    return "ses_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 10);
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text == null ? "" : String(text);
    return div.innerHTML;
  }

  function buildStyles(accentColor) {
    const accent = accentColor || "#1D4ED8";
    return `
      :host {
        --sis-accent: ${accent};
        --sis-bg: #FFFFFF;
        --sis-surface: #F8FAFC;
        --sis-border: #E2E8F0;
        --sis-text: #0F172A;
        --sis-muted: #64748B;
        --sis-danger: #DC2626;
        --sis-warn-bg: #FEF3C7;
        --sis-warn-text: #92400E;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
        all: initial;
      }
      * { box-sizing: border-box; font-family: inherit; }

      .sis-root {
        position: fixed;
        right: 22px;
        bottom: 22px;
        z-index: 2147483000;
        display: flex;
        flex-direction: column;
        align-items: flex-end;
        gap: 12px;
      }

      .sis-fab {
        display: inline-flex;
        align-items: center;
        gap: 10px;
        background: var(--sis-accent);
        color: #FFFFFF;
        border: none;
        border-radius: 999px;
        padding: 13px 20px;
        font-size: 14px;
        font-weight: 600;
        cursor: pointer;
        box-shadow: 0 10px 28px rgba(15, 23, 42, 0.22);
        transition: transform 0.16s ease, box-shadow 0.16s ease, opacity 0.16s ease;
      }
      .sis-fab:hover {
        transform: translateY(-2px);
        box-shadow: 0 14px 32px rgba(15, 23, 42, 0.28);
      }
      .sis-fab svg { width: 20px; height: 20px; flex-shrink: 0; }

      .sis-panel {
        width: 410px;
        max-width: calc(100vw - 24px);
        height: 600px;
        max-height: calc(100vh - 96px);
        background: var(--sis-bg);
        border: 1px solid var(--sis-border);
        border-radius: 16px;
        box-shadow: 0 20px 50px rgba(15, 23, 42, 0.22);
        display: none;
        flex-direction: column;
        overflow: hidden;
      }
      .sis-panel.open { display: flex; }

      .sis-header {
        background: var(--sis-accent);
        color: #FFFFFF;
        padding: 14px 16px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
      }
      .sis-header-title {
        font-size: 15px;
        font-weight: 600;
        line-height: 1.25;
      }
      .sis-header-sub {
        font-size: 11px;
        opacity: 0.88;
        margin-top: 2px;
      }
      .sis-header-actions {
        display: flex;
        align-items: center;
        gap: 6px;
      }
      .sis-icon-btn {
        background: rgba(255, 255, 255, 0.16);
        color: #FFFFFF;
        border: none;
        border-radius: 8px;
        padding: 6px 8px;
        font-size: 12px;
        cursor: pointer;
        transition: background 0.15s ease;
      }
      .sis-icon-btn:hover { background: rgba(255, 255, 255, 0.28); }

      .sis-messages {
        flex: 1;
        overflow-y: auto;
        padding: 14px;
        background: var(--sis-surface);
        display: flex;
        flex-direction: column;
        gap: 12px;
      }

      .sis-msg {
        max-width: 92%;
        padding: 10px 13px;
        border-radius: 12px;
        font-size: 13.5px;
        line-height: 1.45;
        color: var(--sis-text);
        word-wrap: break-word;
      }
      .sis-msg-user {
        align-self: flex-end;
        background: var(--sis-accent);
        color: #FFFFFF;
        border-bottom-right-radius: 4px;
      }
      .sis-msg-bot {
        align-self: flex-start;
        background: #FFFFFF;
        border: 1px solid var(--sis-border);
        border-bottom-left-radius: 4px;
        width: 100%;
      }
      .sis-badge {
        display: inline-block;
        font-size: 11px;
        font-weight: 600;
        padding: 2px 7px;
        border-radius: 999px;
        margin-bottom: 6px;
      }
      .sis-badge-clarify {
        background: var(--sis-warn-bg);
        color: var(--sis-warn-text);
      }
      .sis-badge-empty {
        background: #E2E8F0;
        color: #334155;
      }
      .sis-badge-error {
        background: #FEE2E2;
        color: var(--sis-danger);
      }

      .sis-sources {
        display: flex;
        flex-direction: column;
        gap: 9px;
        margin-top: 10px;
      }
      .sis-source-card {
        display: block;
        text-decoration: none;
        background: #F8FAFC;
        border: 1px solid var(--sis-border);
        border-radius: 10px;
        padding: 10px 12px;
        transition: border-color 0.15s ease, background 0.15s ease;
        color: inherit;
      }
      .sis-source-card:hover {
        border-color: var(--sis-accent);
        background: #FFFFFF;
      }
      .sis-source-meta {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        margin-bottom: 4px;
      }
      .sis-fmt-pill {
        font-size: 10.5px;
        font-weight: 700;
        padding: 2px 6px;
        border-radius: 5px;
        background: #DBEAFE;
        color: #1E40AF;
        text-transform: uppercase;
      }
      .sis-fmt-pdf { background: #FEE2E2; color: #991B1B; }
      .sis-fmt-docx, .sis-fmt-doc { background: #E0E7FF; color: #3730A3; }
      .sis-fmt-odt, .sis-fmt-rtf { background: #DCFCE7; color: #166534; }
      .sis-page-pill {
        font-size: 10.5px;
        padding: 2px 6px;
        border-radius: 5px;
        background: #F1F5F9;
        color: #475569;
      }
      .sis-source-title {
        font-size: 13.5px;
        font-weight: 600;
        color: var(--sis-accent);
        margin-bottom: 4px;
        line-height: 1.3;
      }
      .sis-source-snippet {
        font-size: 12.5px;
        color: #334155;
        line-height: 1.4;
        margin-bottom: 6px;
      }
      .sis-source-link {
        font-size: 11px;
        color: var(--sis-muted);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        display: block;
      }

      .sis-typing {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 4px 2px;
      }
      .sis-dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: var(--sis-muted);
        animation: sis-pulse 1.2s infinite ease-in-out;
      }
      .sis-dot:nth-child(2) { animation-delay: 0.2s; }
      .sis-dot:nth-child(3) { animation-delay: 0.4s; }
      @keyframes sis-pulse {
        0%, 80%, 100% { opacity: 0.3; transform: scale(0.85); }
        40% { opacity: 1; transform: scale(1.1); }
      }

      .sis-form {
        display: flex;
        gap: 8px;
        padding: 12px;
        background: #FFFFFF;
        border-top: 1px solid var(--sis-border);
      }
      .sis-input {
        flex: 1;
        border: 1px solid #CBD5E1;
        border-radius: 10px;
        padding: 10px 12px;
        font-size: 13.5px;
        color: var(--sis-text);
        outline: none;
      }
      .sis-input:focus {
        border-color: var(--sis-accent);
        box-shadow: 0 0 0 3px rgba(29, 78, 216, 0.14);
      }
      .sis-input:disabled { background: #F1F5F9; cursor: not-allowed; }

      .sis-send {
        background: var(--sis-accent);
        color: #FFFFFF;
        border: none;
        border-radius: 10px;
        padding: 0 15px;
        font-size: 13.5px;
        font-weight: 600;
        cursor: pointer;
        transition: opacity 0.15s ease;
      }
      .sis-send:disabled { opacity: 0.5; cursor: not-allowed; }

      .sis-footer-note {
        font-size: 10.5px;
        color: var(--sis-muted);
        text-align: center;
        padding: 5px 12px 8px;
        background: #FFFFFF;
      }
    `;
  }

  class SiteIntelWidget {
    constructor(options) {
      this.widgetKey = options.widgetKey;
      this.apiBaseUrl = (options.apiBaseUrl || window.location.origin).replace(/\/+$/, "");
      this.storageKey = "sis_session_" + this.widgetKey;
      this.sessionId = sessionStorage.getItem(this.storageKey) || generateSessionId();
      sessionStorage.setItem(this.storageKey, this.sessionId);

      this.config = null;
      this.isOpen = Boolean(options.startOpen);
      this.isBusy = false;
      this.isUnavailable = false;

      this.host = document.createElement("div");
      this.host.id = "site-intel-search-widget-host";
      document.body.appendChild(this.host);
      this.shadow = this.host.attachShadow({ mode: "open" });

      this.init();
    }

    async init() {
      try {
        const resp = await fetch(`${this.apiBaseUrl}/api/v1/widget/${encodeURIComponent(this.widgetKey)}/config`);
        if (!resp.ok) {
          this.isUnavailable = true;
          this.config = {
            title: "Поиск по сайту",
            site_name: "",
            accent_color: "#475569",
            welcome_message: "Поиск для данного сайта временно недоступен (проверьте привязку виджета).",
            placeholder_text: "Поиск недоступен",
          };
        } else {
          this.config = await resp.json();
        }
      } catch (_err) {
        this.isUnavailable = true;
        this.config = {
          title: "Поиск по сайту",
          site_name: "",
          accent_color: "#475569",
          welcome_message: "Не удалось подключиться к серверу поиска. Попробуйте обновить страницу позже.",
          placeholder_text: "Сервер недоступен",
        };
      }
      this.render();
    }

    render() {
      const cfg = this.config;
      this.shadow.innerHTML = `
        <style>${buildStyles(cfg.accent_color)}</style>
        <div class="sis-root">
          <section class="sis-panel ${this.isOpen ? "open" : ""}" role="dialog" aria-label="${escapeHtml(cfg.title)}">
            <header class="sis-header">
              <div>
                <div class="sis-header-title">${escapeHtml(cfg.title)}</div>
                <div class="sis-header-sub">Только проверенные ссылки на материалы сайта</div>
              </div>
              <div class="sis-header-actions">
                <button type="button" class="sis-icon-btn" id="sis-reset" title="Начать новый диалог">Сброс</button>
                <button type="button" class="sis-icon-btn" id="sis-close" aria-label="Закрыть">✕</button>
              </div>
            </header>
            <div class="sis-messages" id="sis-messages"></div>
            <form class="sis-form" id="sis-form">
              <input
                type="text"
                class="sis-input"
                id="sis-input"
                placeholder="${escapeHtml(cfg.placeholder_text)}"
                autocomplete="off"
                ${this.isUnavailable ? "disabled" : ""}
              />
              <button type="submit" class="sis-send" id="sis-send" ${this.isUnavailable ? "disabled" : ""}>Найти</button>
            </form>
            <div class="sis-footer-note">Интеллектуальный поиск по проиндексированным страницам и документам</div>
          </section>
          <button type="button" class="sis-fab" id="sis-fab" aria-expanded="${this.isOpen}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="11" cy="11" r="7"></circle>
              <line x1="20" y1="20" x2="16.65" y2="16.65"></line>
            </svg>
            <span>${escapeHtml(cfg.title)}</span>
          </button>
        </div>
      `;

      this.panelEl = this.shadow.getElementById("sis-panel") || this.shadow.querySelector(".sis-panel");
      this.messagesEl = this.shadow.getElementById("sis-messages");
      this.inputEl = this.shadow.getElementById("sis-input");
      this.sendEl = this.shadow.getElementById("sis-send");
      this.fabEl = this.shadow.getElementById("sis-fab");

      this.fabEl.addEventListener("click", () => this.toggle());
      this.shadow.getElementById("sis-close").addEventListener("click", () => this.toggle(false));
      this.shadow.getElementById("sis-reset").addEventListener("click", () => this.resetDialog());
      this.shadow.getElementById("sis-form").addEventListener("submit", (e) => {
        e.preventDefault();
        this.submitMessage();
      });

      this.appendBotNotice(cfg.welcome_message, this.isUnavailable ? "error" : null);
    }

    toggle(forceState) {
      this.isOpen = typeof forceState === "boolean" ? forceState : !this.isOpen;
      this.panelEl.classList.toggle("open", this.isOpen);
      this.fabEl.setAttribute("aria-expanded", String(this.isOpen));
      if (this.isOpen && !this.isUnavailable) {
        setTimeout(() => this.inputEl.focus(), 50);
      }
    }

    async resetDialog() {
      if (this.isUnavailable) return;
      try {
        await fetch(
          `${this.apiBaseUrl}/api/v1/widget/${encodeURIComponent(this.widgetKey)}/sessions/${encodeURIComponent(this.sessionId)}`,
          { method: "DELETE" }
        );
      } catch (_err) {
        // Игнорируем сетевой сбой при сбросе старой сессии
      }
      this.sessionId = generateSessionId();
      sessionStorage.setItem(this.storageKey, this.sessionId);
      this.messagesEl.innerHTML = "";
      this.appendBotNotice(this.config.welcome_message, null);
    }

    appendUserMessage(text) {
      const el = document.createElement("div");
      el.className = "sis-msg sis-msg-user";
      el.textContent = text;
      this.messagesEl.appendChild(el);
      this.scrollToBottom();
    }

    appendBotNotice(text, badgeType) {
      const el = document.createElement("div");
      el.className = "sis-msg sis-msg-bot";
      let badgeHtml = "";
      if (badgeType === "clarification") {
        badgeHtml = '<div class="sis-badge sis-badge-clarify">Уточнение запроса</div>';
      } else if (badgeType === "empty") {
        badgeHtml = '<div class="sis-badge sis-badge-empty">Материалы не найдены</div>';
      } else if (badgeType === "error") {
        badgeHtml = '<div class="sis-badge sis-badge-error">Ошибка</div>';
      }
      el.innerHTML = `${badgeHtml}<div>${escapeHtml(text)}</div>`;
      this.messagesEl.appendChild(el);
      this.scrollToBottom();
    }

    appendResultsMessage(data) {
      const el = document.createElement("div");
      el.className = "sis-msg sis-msg-bot";
      const cardsHtml = (data.sources || [])
        .map((src) => {
          const fmtKey = String(src.source_format || "html").toLowerCase();
          const fmtLabel = FORMAT_LABELS[fmtKey] || fmtKey.toUpperCase();
          const pagesHtml =
            src.page_numbers && src.page_numbers.length
              ? `<span class="sis-page-pill">Стр. ${escapeHtml(src.page_numbers.join(", "))}</span>`
              : "";
          return `
            <a class="sis-source-card" href="${escapeHtml(src.url)}" target="_blank" rel="noopener noreferrer">
              <div class="sis-source-meta">
                <span class="sis-fmt-pill sis-fmt-${escapeHtml(fmtKey)}">${escapeHtml(fmtLabel)}</span>
                ${pagesHtml}
              </div>
              <div class="sis-source-title">${escapeHtml(src.title)}</div>
              <div class="sis-source-snippet">${escapeHtml(src.snippet)}</div>
              <span class="sis-source-link">${escapeHtml(src.url)} ↗</span>
            </a>
          `;
        })
        .join("");

      el.innerHTML = `
        <div>${escapeHtml(data.message)}</div>
        <div class="sis-sources">${cardsHtml}</div>
      `;
      this.messagesEl.appendChild(el);
      this.scrollToBottom();
    }

    showTyping() {
      const el = document.createElement("div");
      el.className = "sis-msg sis-msg-bot";
      el.id = "sis-typing-indicator";
      el.innerHTML = `
        <div class="sis-typing" aria-label="Поиск материалов">
          <span class="sis-dot"></span>
          <span class="sis-dot"></span>
          <span class="sis-dot"></span>
        </div>
      `;
      this.messagesEl.appendChild(el);
      this.scrollToBottom();
      return el;
    }

    scrollToBottom() {
      this.messagesEl.scrollTop = this.messagesEl.scrollHeight;
    }

    async submitMessage() {
      if (this.isBusy || this.isUnavailable) return;
      const text = this.inputEl.value.trim();
      if (!text) return;

      this.inputEl.value = "";
      this.appendUserMessage(text);
      this.isBusy = true;
      this.sendEl.disabled = true;
      const typingEl = this.showTyping();

      try {
        const resp = await fetch(
          `${this.apiBaseUrl}/api/v1/widget/${encodeURIComponent(this.widgetKey)}/chat`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: this.sessionId,
              message: text,
            }),
          }
        );
        typingEl.remove();

        if (!resp.ok) {
          this.appendBotNotice(
            "Сервис поиска временно недоступен. Попробуйте повторить запрос позже.",
            "error"
          );
          return;
        }
        const data = await resp.json();
        if (data.response_type === "results" && data.sources && data.sources.length > 0) {
          this.appendResultsMessage(data);
        } else if (data.response_type === "clarification") {
          this.appendBotNotice(data.message, "clarification");
        } else if (data.response_type === "empty") {
          this.appendBotNotice(data.message, "empty");
        } else {
          this.appendBotNotice(
            data.message || "Произошла техническая ошибка при обработке запроса.",
            "error"
          );
        }
      } catch (_err) {
        typingEl.remove();
        this.appendBotNotice(
          "Не удалось связаться с API-сервером поиска. Проверьте сетевое подключение.",
          "error"
        );
      } finally {
        this.isBusy = false;
        this.sendEl.disabled = false;
        this.inputEl.focus();
      }
    }
  }

  function autoMount() {
    const currentScript =
      document.currentScript ||
      document.querySelector("script[data-widget-key]");
    if (!currentScript) return;
    const widgetKey = currentScript.getAttribute("data-widget-key");
    if (!widgetKey) return;
    const apiBaseUrl =
      currentScript.getAttribute("data-api-url") ||
      new URL(currentScript.src, window.location.href).origin;
    const startOpen = currentScript.getAttribute("data-start-open") === "true";

    const mount = () => new SiteIntelWidget({ widgetKey, apiBaseUrl, startOpen });
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", mount);
    } else {
      mount();
    }
  }

  window.SiteIntelWidget = {
    init: function (options) {
      return new SiteIntelWidget(options);
    },
  };

  autoMount();
})();
