/**
 * SPA-клиент административной панели программного комплекса интеллектуального поиска.
 * Реализует ВИ-01..ВИ-04, ФТ-01..ФТ-04, ФТ-18.
 */
(function () {
  "use strict";

  const TOKEN_KEY = "sis_admin_jwt";
  const STATUS_LABELS = {
    pending: "В очереди",
    running: "Выполняется",
    completed: "Завершено",
    completed_with_errors: "С ошибками",
    failed: "Сбой",
    cancelled: "Отменено",
  };

  const state = {
    token: localStorage.getItem(TOKEN_KEY) || "",
    admin: null,
    sites: [],
    users: [],
    selectedSiteId: null,
    activeTab: "settings",
    jobsPollTimer: null,
  };

  function isSuperAdmin() {
    return Boolean(state.admin && state.admin.role === "admin");
  }

  function roleBadge(role) {
    if (role === "admin") {
      return '<span class="status-pill role-admin">Администратор</span>';
    }
    return '<span class="status-pill role-user">Пользователь</span>';
  }

  const $ = (id) => document.getElementById(id);

  function showToast(text) {
    const container = $("toast-container");
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = text;
    container.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  function escapeHtml(value) {
    const div = document.createElement("div");
    div.textContent = value == null ? "" : String(value);
    return div.innerHTML;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    try {
      return new Date(iso).toLocaleString("ru-RU");
    } catch (_e) {
      return iso;
    }
  }

  function statusBadge(status) {
    if (!status) return '<span class="status-pill status-none">Не запускалась</span>';
    const label = STATUS_LABELS[status] || status;
    return `<span class="status-pill status-${escapeHtml(status)}">${escapeHtml(label)}</span>`;
  }

  async function apiFetch(path, options = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (state.token) {
      headers["Authorization"] = `Bearer ${state.token}`;
    }
    const resp = await fetch(path, Object.assign({}, options, { headers }));
    if (resp.status === 401) {
      logout();
      throw new Error("Требуется повторная авторизация.");
    }
    if (resp.status === 204) return null;
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const msg =
        typeof data.detail === "string"
          ? data.detail
          : Array.isArray(data.detail)
          ? data.detail.map((d) => d.msg).join("; ")
          : `Ошибка запроса (HTTP ${resp.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function stopPolling() {
    if (state.jobsPollTimer) {
      clearInterval(state.jobsPollTimer);
      state.jobsPollTimer = null;
    }
  }

  function resetJobErrorsPanel() {
    $("job-errors-panel").classList.add("hidden");
    $("job-errors-title").textContent = "Журнал ошибок задания";
    $("job-errors-summary").textContent = "";
    $("job-errors-body").innerHTML = "";
  }

  function logout() {
    stopPolling();
    resetJobErrorsPanel();
    state.token = "";
    state.admin = null;
    localStorage.removeItem(TOKEN_KEY);
    $("app-shell").classList.add("hidden");
    $("login-screen").classList.remove("hidden");
  }

  function applyRolePermissions() {
    const adminMode = isSuperAdmin();
    $("btn-open-create-site").classList.toggle("hidden", !adminMode);
    $("btn-dashboard-add").classList.toggle("hidden", !adminMode);
    $("btn-delete-site").classList.toggle("hidden", !adminMode);
    $("nav-profile").textContent = adminMode ? "Профиль и пользователи" : "Мой профиль";
    $("btn-open-create-user").classList.toggle("hidden", !adminMode);
    $("users-management-panel").classList.toggle("hidden", !adminMode);
  }

  async function bootstrapSession() {
    if (!state.token) {
      $("login-screen").classList.remove("hidden");
      return;
    }
    try {
      state.admin = await apiFetch("/api/v1/admin/auth/me");
      const roleLabel = state.admin.role === "admin" ? "Администратор" : "Пользователь";
      $("admin-name").textContent = `${state.admin.full_name || state.admin.username} (${roleLabel})`;
      applyRolePermissions();
      $("login-screen").classList.add("hidden");
      $("app-shell").classList.remove("hidden");
      await Promise.all([refreshHealth(), refreshSites()]);
      renderDashboard();
    } catch (_err) {
      logout();
    }
  }

  async function refreshHealth() {
    try {
      const h = await fetch("/api/v1/health").then((r) => r.json());
      $("health-pill").textContent = `API: ${h.status} · ${h.opensearch_mode}`;
    } catch (_e) {
      $("health-pill").textContent = "API: недоступен";
    }
  }

  async function refreshSites() {
    state.sites = await apiFetch("/api/v1/admin/sites");
    renderSidebarSites();
    if (state.selectedSiteId) {
      const current = state.sites.find((s) => s.id === state.selectedSiteId);
      if (current) {
        updateSiteDetailHeader(current);
      }
    }
  }

  function renderSidebarSites() {
    const container = $("sidebar-sites");
    if (!state.sites.length) {
      container.innerHTML = '<div class="muted small" style="padding:8px 12px;">Сайты ещё не добавлены</div>';
      return;
    }
    container.innerHTML = state.sites
      .map(
        (site) => `
          <button
            type="button"
            class="nav-item ${state.selectedSiteId === site.id ? "active" : ""}"
            data-site-id="${escapeHtml(site.id)}"
            title="${escapeHtml(site.start_url)}"
          >
            ${escapeHtml(site.name)}
          </button>
        `
      )
      .join("");
    container.querySelectorAll("[data-site-id]").forEach((btn) => {
      btn.addEventListener("click", () => openSiteDetail(btn.dataset.siteId, "settings"));
    });
  }

  function renderDashboard() {
    stopPolling();
    resetJobErrorsPanel();
    state.selectedSiteId = null;
    $("nav-dashboard").classList.add("active");
    $("nav-profile").classList.remove("active");
    renderSidebarSites();
    $("view-site-detail").classList.add("hidden");
    $("view-profile").classList.add("hidden");
    $("view-dashboard").classList.remove("hidden");

    const totalChunks = state.sites.reduce((acc, s) => acc + (s.indexed_chunks_count || 0), 0);
    const activeSites = state.sites.filter((s) => s.is_active).length;

    $("dashboard-kpis").innerHTML = `
      <div class="kpi-card">
        <div class="kpi-label">Подключённых сайтов</div>
        <div class="kpi-value">${state.sites.length}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Активных для поиска</div>
        <div class="kpi-value">${activeSites}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Всего фрагментов в индексах</div>
        <div class="kpi-value">${totalChunks}</div>
      </div>
    `;

    const tbody = $("sites-table-body");
    if (!state.sites.length) {
      tbody.innerHTML =
        '<tr><td colspan="5" class="muted">Нет подключённых сайтов. Нажмите «+ Подключить сайт».</td></tr>';
      return;
    }

    tbody.innerHTML = state.sites
      .map(
        (site) => `
          <tr>
            <td><strong>${escapeHtml(site.name)}</strong></td>
            <td><a href="${escapeHtml(site.start_url)}" target="_blank" rel="noopener">${escapeHtml(site.start_url)}</a></td>
            <td><strong>${site.indexed_chunks_count}</strong></td>
            <td>${statusBadge(site.last_job_status)}</td>
            <td>
              <div class="btn-row">
                <button class="btn btn-secondary btn-sm" data-open-site="${escapeHtml(site.id)}" data-open-tab="settings">Настройки</button>
                <button class="btn btn-secondary btn-sm" data-open-site="${escapeHtml(site.id)}" data-open-tab="widget">Виджет</button>
                <button class="btn btn-primary btn-sm" data-open-site="${escapeHtml(site.id)}" data-open-tab="jobs">Индексация</button>
              </div>
            </td>
          </tr>
        `
      )
      .join("");

    tbody.querySelectorAll("[data-open-site]").forEach((btn) => {
      btn.addEventListener("click", () =>
        openSiteDetail(btn.dataset.openSite, btn.dataset.openTab || "settings")
      );
    });
  }

  function updateSiteDetailHeader(site) {
    $("detail-site-name").textContent = site.name;
    $("detail-index-name").textContent = site.index_name;
    $("detail-chunks-count").textContent = String(site.indexed_chunks_count || 0);
  }

  async function openSiteDetail(siteId, tabName) {
    stopPolling();
    resetJobErrorsPanel();
    $("active-job-banner").classList.add("hidden");
    $("active-job-banner").innerHTML = "";
    $("jobs-table-body").innerHTML =
      '<tr><td colspan="8" class="muted">Загрузка журнала заданий...</td></tr>';
    state.selectedSiteId = siteId;
    $("nav-dashboard").classList.remove("active");
    $("nav-profile").classList.remove("active");
    renderSidebarSites();
    $("view-dashboard").classList.add("hidden");
    $("view-profile").classList.add("hidden");
    $("view-site-detail").classList.remove("hidden");

    const site = await apiFetch(`/api/v1/admin/sites/${encodeURIComponent(siteId)}`);
    updateSiteDetailHeader(site);
    fillSettingsForm(site);
    await loadWidgetTab(siteId);
    switchTab(tabName || "settings");
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    if (tabName !== "jobs") {
      resetJobErrorsPanel();
    }
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    ["settings", "widget", "jobs"].forEach((t) => {
      $(`tab-${t}`).classList.toggle("hidden", t !== tabName);
    });
    if (tabName === "jobs" && state.selectedSiteId) {
      loadJobsTab(state.selectedSiteId);
    } else {
      stopPolling();
    }
  }

  function fillSettingsForm(site) {
    $("edit-site-name").value = site.name;
    $("edit-start-url").value = site.start_url;
    $("edit-allowed-hosts").value = (site.allowed_hosts || []).join("\n");
    $("edit-exclude-patterns").value = (site.exclude_patterns || []).join("\n");
    $("edit-max-depth").value = site.max_depth;
    $("edit-max-pages").value = site.max_pages;
    $("edit-max-file-mb").value = site.max_file_size_mb;
    $("edit-robots").checked = Boolean(site.respect_robots_txt);
    $("edit-sitemap").checked = Boolean(site.use_sitemap);
    $("edit-active").checked = Boolean(site.is_active);
    $("settings-error").classList.add("hidden");
  }

  function updateWidgetPreview() {
    const title = $("wgt-title").value || "Поиск по сайту";
    const color = $("wgt-color").value || "#1D4ED8";
    const welcome = $("wgt-welcome").value || "";
    const placeholder = $("wgt-placeholder").value || "";
    $("wp-title").textContent = title;
    $("wp-welcome").textContent = welcome;
    $("wp-placeholder").textContent = placeholder;
    $("wp-header").style.background = color;
    $("wp-send").style.background = color;
  }

  async function loadWidgetTab(siteId) {
    const [wgt, embed] = await Promise.all([
      apiFetch(`/api/v1/admin/sites/${encodeURIComponent(siteId)}/widget`),
      apiFetch(`/api/v1/admin/sites/${encodeURIComponent(siteId)}/widget/embed-code`),
    ]);
    $("wgt-title").value = wgt.title;
    $("wgt-color").value = wgt.accent_color;
    $("wgt-color-picker").value = wgt.accent_color;
    $("wgt-welcome").value = wgt.welcome_message;
    $("wgt-placeholder").value = wgt.placeholder_text;
    $("wgt-enabled").checked = Boolean(wgt.is_enabled);
    $("embed-code-box").textContent = embed.embed_html;
    $("btn-open-widget-preview").href = `/widget/preview.html?key=${encodeURIComponent(embed.public_key)}`;
    updateWidgetPreview();
  }

  async function loadJobsTab(siteId) {
    const jobs = await apiFetch(`/api/v1/admin/sites/${encodeURIComponent(siteId)}/jobs`);
    const activeJob = jobs.find((j) => j.status === "pending" || j.status === "running");
    const banner = $("active-job-banner");

    if (activeJob) {
      banner.classList.remove("hidden");
      banner.innerHTML = `
        <div class="panel-header" style="margin-bottom:0;">
          <div>
            <strong>Активное задание индексации</strong> ${statusBadge(activeJob.status)}
            <div class="muted small">ID: <code>${escapeHtml(activeJob.id)}</code></div>
          </div>
          <button class="btn btn-danger-outline btn-sm" id="btn-cancel-active-job">Отменить</button>
        </div>
        <div class="job-counters">
          <span>Обойдено страниц: <strong>${activeJob.pages_crawled}</strong></span>
          <span>HTML проиндексировано: <strong>${activeJob.pages_indexed}</strong></span>
          <span>Документов: <strong>${activeJob.documents_indexed}/${activeJob.documents_discovered}</strong></span>
          <span>OCR страниц: <strong>${activeJob.ocr_pages_processed}</strong></span>
          <span>Фрагментов: <strong>${activeJob.chunks_indexed}</strong></span>
          <span>Ошибок: <strong>${activeJob.errors_count}</strong></span>
        </div>
      `;
      $("btn-cancel-active-job").addEventListener("click", async () => {
        await apiFetch(`/api/v1/admin/jobs/${encodeURIComponent(activeJob.id)}/cancel`, { method: "POST" });
        showToast("Задание отменено.");
        loadJobsTab(siteId);
      });
      if (!state.jobsPollTimer) {
        state.jobsPollTimer = setInterval(async () => {
          if (state.selectedSiteId === siteId && state.activeTab === "jobs") {
            await loadJobsTab(siteId);
            await refreshSites();
          } else {
            stopPolling();
          }
        }, 2000);
      }
    } else {
      banner.classList.add("hidden");
      stopPolling();
    }

    const tbody = $("jobs-table-body");
    if (!jobs.length) {
      tbody.innerHTML =
        '<tr><td colspan="8" class="muted">Задания индексации для этого сайта ещё не запускались.</td></tr>';
      return;
    }

    tbody.innerHTML = jobs
      .map(
        (j) => `
          <tr>
            <td>${statusBadge(j.status)}</td>
            <td>${j.trigger_type === "reindex" ? "Повторная" : "Первичная"}</td>
            <td>${j.pages_indexed} / ${j.pages_crawled} (перечней: ${j.pages_skipped_listing})</td>
            <td>${j.documents_indexed} / ${j.documents_discovered} (OCR: ${j.ocr_pages_processed})</td>
            <td><strong>${j.chunks_indexed}</strong></td>
            <td>${j.errors_count > 0 ? `<strong style="color:var(--danger)">${j.errors_count}</strong>` : "0"}</td>
            <td>${formatDate(j.started_at || j.created_at)}</td>
            <td>
              <button class="btn btn-secondary btn-sm" data-view-errors="${escapeHtml(j.id)}">
                Ошибки (${j.errors_count})
              </button>
            </td>
          </tr>
        `
      )
      .join("");

    tbody.querySelectorAll("[data-view-errors]").forEach((btn) => {
      btn.addEventListener("click", () => openJobErrors(btn.dataset.viewErrors));
    });
  }

  async function openJobErrors(jobId) {
    const [job, errors] = await Promise.all([
      apiFetch(`/api/v1/admin/jobs/${encodeURIComponent(jobId)}`),
      apiFetch(`/api/v1/admin/jobs/${encodeURIComponent(jobId)}/errors`),
    ]);
    $("job-errors-panel").classList.remove("hidden");
    $("job-errors-title").textContent = `Журнал ошибок задания (${errors.length})`;
    $("job-errors-summary").textContent = job.summary_message || `Статус задания: ${job.status}`;

    const tbody = $("job-errors-body");
    if (!errors.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="muted">Ошибок при выполнении задания не зафиксировано.</td></tr>';
      return;
    }
    tbody.innerHTML = errors
      .map(
        (err) => `
          <tr>
            <td><code>${escapeHtml(err.stage)}</code></td>
            <td><code>${escapeHtml(err.error_code)}</code></td>
            <td style="word-break:break-all;">${escapeHtml(err.url)}</td>
            <td>${escapeHtml(err.message)}</td>
          </tr>
        `
      )
      .join("");
  }

  async function triggerJob(triggerType) {
    if (!state.selectedSiteId) return;
    try {
      const job = await apiFetch(
        `/api/v1/admin/sites/${encodeURIComponent(state.selectedSiteId)}/jobs`,
        {
          method: "POST",
          body: JSON.stringify({ trigger_type: triggerType }),
        }
      );
      showToast(`Задание индексации запущено (статус: ${STATUS_LABELS[job.status] || job.status}).`);
      switchTab("jobs");
      await loadJobsTab(state.selectedSiteId);
      await refreshSites();
    } catch (err) {
      showToast(err.message);
    }
  }

  function parseLines(text) {
    return text
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
  }

  // --- Привязка событий ---
  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("login-error").classList.add("hidden");
    try {
      const resp = await fetch("/api/v1/admin/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: $("login-username").value.trim(),
          password: $("login-password").value,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || "Ошибка авторизации.");
      }
      state.token = data.access_token;
      localStorage.setItem(TOKEN_KEY, state.token);
      await bootstrapSession();
    } catch (err) {
      $("login-error").textContent = err.message;
      $("login-error").classList.remove("hidden");
    }
  });

  $("btn-logout").addEventListener("click", logout);
  $("nav-dashboard").addEventListener("click", async () => {
    await refreshSites();
    renderDashboard();
  });
  $("btn-back-dashboard").addEventListener("click", async () => {
    await refreshSites();
    renderDashboard();
  });
  $("btn-refresh-sites").addEventListener("click", async () => {
    await refreshSites();
    renderDashboard();
    showToast("Список сайтов обновлён.");
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Модальное окно создания сайта
  function openCreateModal() {
    $("create-site-error").classList.add("hidden");
    $("create-site-form").reset();
    $("create-site-modal").classList.remove("hidden");
  }
  function closeCreateModal() {
    $("create-site-modal").classList.add("hidden");
  }
  $("btn-open-create-site").addEventListener("click", openCreateModal);
  $("btn-dashboard-add").addEventListener("click", openCreateModal);
  $("btn-close-modal").addEventListener("click", closeCreateModal);
  $("btn-cancel-modal").addEventListener("click", closeCreateModal);

  $("create-site-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("create-site-error").classList.add("hidden");
    try {
      const created = await apiFetch("/api/v1/admin/sites", {
        method: "POST",
        body: JSON.stringify({
          name: $("new-site-name").value.trim(),
          start_url: $("new-start-url").value.trim(),
          allowed_hosts: parseLines($("new-allowed-hosts").value),
          max_depth: Number($("new-max-depth").value || 3),
          max_pages: Number($("new-max-pages").value || 500),
          exclude_patterns: parseLines($("new-exclude-patterns").value),
        }),
      });
      closeCreateModal();
      await refreshSites();
      showToast(`Сайт «${created.name}» зарегистрирован.`);
      openSiteDetail(created.id, "jobs");
    } catch (err) {
      $("create-site-error").textContent = err.message;
      $("create-site-error").classList.remove("hidden");
    }
  });

  // Сохранение настроек обхода сайта
  $("site-settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("settings-error").classList.add("hidden");
    try {
      const updated = await apiFetch(
        `/api/v1/admin/sites/${encodeURIComponent(state.selectedSiteId)}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            name: $("edit-site-name").value.trim(),
            start_url: $("edit-start-url").value.trim(),
            allowed_hosts: parseLines($("edit-allowed-hosts").value),
            exclude_patterns: parseLines($("edit-exclude-patterns").value),
            max_depth: Number($("edit-max-depth").value),
            max_pages: Number($("edit-max-pages").value),
            max_file_size_mb: Number($("edit-max-file-mb").value),
            respect_robots_txt: $("edit-robots").checked,
            use_sitemap: $("edit-sitemap").checked,
            is_active: $("edit-active").checked,
          }),
        }
      );
      await refreshSites();
      updateSiteDetailHeader(updated);
      showToast("Настройки обхода сохранены.");
    } catch (err) {
      $("settings-error").textContent = err.message;
      $("settings-error").classList.remove("hidden");
    }
  });

  // Удаление сайта
  $("btn-delete-site").addEventListener("click", async () => {
    if (!state.selectedSiteId) return;
    if (!window.confirm("Удалить сайт, настройки виджета и поисковый индекс?")) return;
    await apiFetch(`/api/v1/admin/sites/${encodeURIComponent(state.selectedSiteId)}`, {
      method: "DELETE",
    });
    showToast("Сайт удалён.");
    await refreshSites();
    renderDashboard();
  });

  // Настройки виджета
  $("wgt-color-picker").addEventListener("input", (e) => {
    $("wgt-color").value = e.target.value.toUpperCase();
    updateWidgetPreview();
  });
  ["wgt-title", "wgt-color", "wgt-welcome", "wgt-placeholder"].forEach((id) => {
    $(id).addEventListener("input", updateWidgetPreview);
  });

  $("widget-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("widget-error").classList.add("hidden");
    try {
      await apiFetch(`/api/v1/admin/sites/${encodeURIComponent(state.selectedSiteId)}/widget`, {
        method: "PATCH",
        body: JSON.stringify({
          title: $("wgt-title").value.trim(),
          accent_color: $("wgt-color").value.trim(),
          welcome_message: $("wgt-welcome").value.trim(),
          placeholder_text: $("wgt-placeholder").value.trim(),
          is_enabled: $("wgt-enabled").checked,
        }),
      });
      await loadWidgetTab(state.selectedSiteId);
      showToast("Настройки виджета сохранены.");
    } catch (err) {
      $("widget-error").textContent = err.message;
      $("widget-error").classList.remove("hidden");
    }
  });

  $("btn-copy-embed").addEventListener("click", async () => {
    const code = $("embed-code-box").textContent;
    try {
      await navigator.clipboard.writeText(code);
      showToast("Код встраивания скопирован в буфер обмена.");
    } catch (_err) {
      showToast("Выделите и скопируйте код вручную.");
    }
  });

  // Запуск заданий индексации
  $("btn-quick-reindex").addEventListener("click", () => triggerJob("reindex"));
  $("btn-run-initial").addEventListener("click", () => triggerJob("initial"));
  $("btn-run-reindex").addEventListener("click", () => triggerJob("reindex"));
  $("btn-close-errors").addEventListener("click", () =>
    $("job-errors-panel").classList.add("hidden")
  );

  // --- Профиль администратора и управление пользователями (RBAC) ---

  async function openProfileView() {
    stopPolling();
    resetJobErrorsPanel();
    state.selectedSiteId = null;
    $("nav-dashboard").classList.remove("active");
    $("nav-profile").classList.add("active");
    renderSidebarSites();
    $("view-dashboard").classList.add("hidden");
    $("view-site-detail").classList.add("hidden");
    $("view-profile").classList.remove("hidden");

    const adminMode = isSuperAdmin();
    $("profile-view-title").textContent = adminMode
      ? "Профиль и управление пользователями"
      : "Мой профиль";
    $("profile-username").innerHTML = `<strong>${escapeHtml(state.admin.username)}</strong>`;
    $("profile-fullname").innerHTML = `<strong>${escapeHtml(state.admin.full_name || "—")}</strong>`;
    $("profile-role-badge").innerHTML = roleBadge(state.admin.role);

    if (adminMode) {
      $("profile-sites-summary").innerHTML =
        '<span class="site-chip">Все подключённые сайты</span>';
      await Promise.all([refreshSites(), loadUsersTable()]);
    } else {
      await refreshSites();
      if (!state.sites.length) {
        $("profile-sites-summary").innerHTML = '<span class="muted small">Сайты ещё не назначены</span>';
      } else {
        $("profile-sites-summary").innerHTML = `<div class="site-chip-list">${state.sites
          .map((s) => `<span class="site-chip">${escapeHtml(s.name)}</span>`)
          .join("")}</div>`;
      }
    }
  }

  async function loadUsersTable() {
    if (!isSuperAdmin()) return;
    state.users = await apiFetch("/api/v1/admin/users");
    const tbody = $("users-table-body");
    if (!state.users.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="muted">Пользователи отсутствуют.</td></tr>';
      return;
    }
    tbody.innerHTML = state.users
      .map((u) => {
        const sitesHtml =
          u.role === "admin"
            ? '<span class="site-chip">Все сайты</span>'
            : u.sites && u.sites.length
            ? `<div class="site-chip-list">${u.sites
                .map((s) => `<span class="site-chip">${escapeHtml(s.name)}</span>`)
                .join("")}</div>`
            : '<span class="muted small">Не назначены</span>';
        const statusHtml = u.is_active
          ? '<span class="status-pill status-completed">Активен</span>'
          : '<span class="status-pill status-failed">Отключён</span>';
        const isSelf = state.admin && u.id === state.admin.id;
        return `
          <tr>
            <td><strong>${escapeHtml(u.username)}</strong>${isSelf ? ' <span class="muted small">(вы)</span>' : ""}</td>
            <td>${escapeHtml(u.full_name)}</td>
            <td>${roleBadge(u.role)}</td>
            <td>${statusHtml}</td>
            <td>${sitesHtml}</td>
            <td>
              <div class="btn-row">
                <button class="btn btn-secondary btn-sm" data-edit-user="${escapeHtml(u.id)}">Настроить</button>
                ${
                  isSelf
                    ? ""
                    : `<button class="btn btn-danger-outline btn-sm" data-delete-user="${escapeHtml(u.id)}">Удалить</button>`
                }
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll("[data-edit-user]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const user = state.users.find((u) => u.id === btn.dataset.editUser);
        if (user) openUserModal(user);
      });
    });
    tbody.querySelectorAll("[data-delete-user]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const user = state.users.find((u) => u.id === btn.dataset.deleteUser);
        if (!user) return;
        if (!window.confirm(`Удалить пользователя «${user.username}»?`)) return;
        try {
          await apiFetch(`/api/v1/admin/users/${encodeURIComponent(user.id)}`, {
            method: "DELETE",
          });
          showToast(`Пользователь «${user.username}» удалён.`);
          await loadUsersTable();
        } catch (err) {
          showToast(err.message);
        }
      });
    });
  }

  function syncUserRoleFields() {
    const isAdminRole = $("user-role").value === "admin";
    $("user-sites-section").classList.toggle("hidden", isAdminRole);
    $("user-admin-note").classList.toggle("hidden", !isAdminRole);
  }

  function renderUserSitesChecklist(selectedIds) {
    const selectedSet = new Set(selectedIds || []);
    const box = $("user-sites-checklist");
    if (!state.sites.length) {
      box.innerHTML = '<div class="muted small">Нет зарегистрированных сайтов. Сначала подключите сайт.</div>';
      return;
    }
    box.innerHTML = state.sites
      .map(
        (site) => `
          <label class="check-row">
            <input type="checkbox" name="user-site-id" value="${escapeHtml(site.id)}" ${
              selectedSet.has(site.id) ? "checked" : ""
            } />
            <span><strong>${escapeHtml(site.name)}</strong> <span class="muted small">(${escapeHtml(site.start_url)})</span></span>
          </label>
        `
      )
      .join("");
  }

  function openUserModal(user) {
    $("user-form-error").classList.add("hidden");
    $("user-form").reset();
    if (user) {
      $("user-modal-title").textContent = `Редактирование: ${user.username}`;
      $("user-edit-id").value = user.id;
      $("user-username").value = user.username;
      $("user-username").disabled = true;
      $("user-fullname").value = user.full_name || "";
      $("user-password").value = "";
      $("user-password").required = false;
      $("user-password-label").textContent = "Новый пароль (оставьте пустым, чтобы не менять)";
      $("user-role").value = user.role;
      $("user-active").checked = Boolean(user.is_active);
      renderUserSitesChecklist(user.site_ids || []);
    } else {
      $("user-modal-title").textContent = "Создание нового пользователя";
      $("user-edit-id").value = "";
      $("user-username").disabled = false;
      $("user-password").required = true;
      $("user-password-label").textContent = "Пароль *";
      $("user-role").value = "user";
      $("user-active").checked = true;
      renderUserSitesChecklist([]);
    }
    syncUserRoleFields();
    $("user-modal").classList.remove("hidden");
  }

  function closeUserModal() {
    $("user-modal").classList.add("hidden");
  }

  $("nav-profile").addEventListener("click", openProfileView);
  $("btn-open-create-user").addEventListener("click", () => openUserModal(null));
  $("btn-refresh-users").addEventListener("click", async () => {
    await loadUsersTable();
    showToast("Список пользователей обновлён.");
  });
  $("btn-close-user-modal").addEventListener("click", closeUserModal);
  $("btn-cancel-user-modal").addEventListener("click", closeUserModal);
  $("user-role").addEventListener("change", syncUserRoleFields);

  $("user-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("user-form-error").classList.add("hidden");
    const editId = $("user-edit-id").value.trim();
    const role = $("user-role").value;
    const selectedSiteIds = Array.from(
      $("user-sites-checklist").querySelectorAll('input[name="user-site-id"]:checked')
    ).map((el) => el.value);

    try {
      if (editId) {
        const body = {
          full_name: $("user-fullname").value.trim(),
          role,
          is_active: $("user-active").checked,
          site_ids: role === "admin" ? [] : selectedSiteIds,
        };
        const pwd = $("user-password").value;
        if (pwd) body.password = pwd;
        await apiFetch(`/api/v1/admin/users/${encodeURIComponent(editId)}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        showToast("Права и данные пользователя обновлены.");
      } else {
        await apiFetch("/api/v1/admin/users", {
          method: "POST",
          body: JSON.stringify({
            username: $("user-username").value.trim(),
            password: $("user-password").value,
            full_name: $("user-fullname").value.trim(),
            role,
            is_active: $("user-active").checked,
            site_ids: role === "admin" ? [] : selectedSiteIds,
          }),
        });
        showToast("Новый пользователь создан.");
      }
      closeUserModal();
      await loadUsersTable();
    } catch (err) {
      $("user-form-error").textContent = err.message;
      $("user-form-error").classList.remove("hidden");
    }
  });

  $("change-password-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("pwd-error").classList.add("hidden");
    try {
      await apiFetch("/api/v1/admin/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: $("pwd-current").value,
          new_password: $("pwd-new").value,
        }),
      });
      $("change-password-form").reset();
      showToast("Пароль успешно изменён.");
    } catch (err) {
      $("pwd-error").textContent = err.message;
      $("pwd-error").classList.remove("hidden");
    }
  });

  bootstrapSession();
})();
