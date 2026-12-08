"use strict";

const $ = (id) => document.getElementById(id);
const tabs = [...document.querySelectorAll("[data-stream]")];
const log = $("log");
const emptyLogs = { app: "No activity yet.", Serena: "No Serena output yet.", Tunnel: "No Tunnel output yet." };
let api;
let profiles = new Map();
let manualFolder = "";
let editingProfile = "";
let currentTab = tabs[0];
let serenaView = "overview";
let dashboardUrl = "";
let cursor = 0;
let revision = Date.now() * 1000;
let keyEditRevision = -1;
let busyAction = false;
let polling = false;
let state;

function currentInputs() {
  return {
    project: $("project-folder").value,
    project_profile: $("project-profile").value,
    tunnel_id: $("tunnel-id").value,
    api_key: $("api-key").value,
    allow_edits: $("allow-edits").checked,
  };
}

function stage() {
  updateProjectControls();
  return api.stage_settings(currentInputs(), ++revision);
}

function updateProjectControls() {
  const selected = $("project-profile").value !== "";
  $("edit-project").disabled = !selected;
  $("project-folder").readOnly = selected;
  $("browse-project").disabled = selected;
  $("access-mode").textContent = $("allow-edits").checked ? "Project edits enabled" : "Read-only";
}

function loadProfiles(form) {
  profiles = new Map(form.profiles.map((profile) => [profile.name, profile]));
  $("project-profile").replaceChildren(
    new Option("Manual folder", ""),
    ...form.profiles.map((profile) => new Option(profile.name, profile.name)),
  );
  $("project-profile").value = form.settings.project_profile;
  $("project-folder").value = form.settings.project;
  updateProjectControls();
}

function showError(title, error, target) {
  const message = error.message || String(error);
  if (target) {
    $(target).textContent = message;
    $(target).hidden = false;
  } else {
    $("message-title").textContent = title;
    $("message-text").textContent = message;
    if (!$("message").open) $("message").showModal();
  }
}

async function runAction(title, action, errorTarget) {
  if (busyAction) return;
  busyAction = true;
  updateActionControls();
  if (errorTarget) $(errorTarget).hidden = true;
  try {
    await action();
  } catch (error) {
    showError(title, error, errorTarget);
  } finally {
    busyAction = false;
    updateActionControls();
    void poll();
  }
}

function updateActionControls() {
  $("connect").disabled = busyAction || !state || state.running;
  $("diagnostics").disabled = $("connect").disabled;
  $("restart").disabled = busyAction || !state?.restart_ready;
  $("stop").disabled = !state?.running || state.stopping;
}

function updateDashboard() {
  const candidate = state?.dashboard_url || "";
  const valid = /^http:\/\/127\.0\.0\.1:[0-9]{1,5}\/dashboard\/index\.html$/.test(candidate);
  const url = valid && state.running && !state.stopping ? candidate : "";
  const active = currentTab.dataset.stream === "Serena";
  const overview = active && serenaView === "overview";
  $("serena-controls").hidden = !active;
  $("serena-overview").hidden = !overview;
  log.hidden = overview;
  $("console-content").setAttribute("aria-labelledby", currentTab.id);
  log.setAttribute("role", active ? "tabpanel" : "region");
  log.setAttribute("aria-labelledby", active ? "serena-logs-tab" : currentTab.id);
  for (const [id, view] of [["serena-overview-tab", "overview"], ["serena-logs-tab", "logs"]]) {
    $(id).setAttribute("aria-selected", String(serenaView === view));
    $(id).tabIndex = serenaView === view ? 0 : -1;
  }
  $("open-dashboard").disabled = !url;
  $("reload-dashboard").disabled = !url || !overview;
  $("dashboard-empty").hidden = Boolean(url);
  $("dashboard-frame").hidden = !url;
  $("dashboard-message").textContent = state?.running && !state?.stopping
    ? "Waiting for Serena's dashboard. If it remains unavailable, check Process logs."
    : "Connect to a project to view Serena's live configuration, tools and activity.";
  const frame = $("dashboard-frame");
  const visibleUrl = overview ? url : "";
  if (dashboardUrl !== visibleUrl) {
    dashboardUrl = visibleUrl;
    if (dashboardUrl) frame.src = dashboardUrl;
    else frame.removeAttribute("src");
  }
}

function displayState() {
  $("connect").textContent = state.installed ? "Connect" : "Set up and connect";
  $("connection-status").textContent = state.status;
  const failed = state.status.startsWith("Connection failed");
  const ready = state.status === "Tunnel is ready for ChatGPT";
  $("status-dot").dataset.state = failed ? "error" : ready ? "ready" : state.running ? "busy" : "idle";
  $("runtime-state").hidden = state.running;
  $("runtime-state").textContent = state.installed ? "Portable runtime ready" : "Setup required";
  $("active-project").hidden = !state.active_project;
  $("active-project").textContent = state.active_project ? "Active project · " + state.active_project : "";
  $("pending").hidden = !state.pending;
  $("language-status").textContent = state.language_status;
  if (state.saved_key_revision >= 0 && state.saved_key_revision >= keyEditRevision) {
    $("api-key").value = "";
  }
  for (const id of ["tunnel-id", "api-key", "allow-edits", "save-settings"]) $(id).disabled = state.running;
  $("settings-locked").hidden = !state.running;
  updateActionControls();
  updateDashboard();
}

function displayLogs(lines) {
  if (!lines.length) {
    if (!log.firstChild) {
      const empty = document.createElement("p");
      empty.className = "log-empty";
      empty.textContent = emptyLogs[currentTab.dataset.stream];
      log.append(empty);
    }
    return;
  }

  log.querySelector(".log-empty")?.remove();
  const follow = log.scrollHeight - log.scrollTop - log.clientHeight < 16;
  const previousTop = log.scrollTop;
  const previousFirst = log.firstElementChild;
  const previousOffset = previousFirst?.offsetTop ?? 0;
  const batch = document.createDocumentFragment();
  for (const [sequence, stamp, text] of lines) {
    const row = document.createElement("div");
    row.className = "log-line";
    const time = document.createElement("time");
    time.textContent = stamp;
    const line = document.createElement("span");
    line.textContent = text;
    row.append(time, line);
    batch.append(row);
    cursor = sequence;
  }
  log.append(batch);
  if (log.childElementCount > 1200) {
    const excess = log.childElementCount - 1200;
    const newFirst = log.children[excess];
    const removed = newFirst.offsetTop - previousOffset;
    for (let index = 0; index < excess; index += 1) log.firstElementChild.remove();
    if (!follow) log.scrollTop = Math.max(0, previousTop - removed);
  }
  if (follow) log.scrollTop = log.scrollHeight;
}

async function poll() {
  if (!api || polling) return;
  const tab = currentTab;
  polling = true;
  try {
    state = await api.snapshot(tab.dataset.stream, cursor);
    displayState();
    if (tab === currentTab) displayLogs(state.logs);
  } catch (error) {
    $("connection-status").textContent = "Unable to read app status";
  } finally {
    polling = false;
    if (tab !== currentTab) void poll();
  }
}

function selectTab(tab) {
  if (tab === currentTab) return;
  currentTab = tab;
  cursor = 0;
  log.replaceChildren();
  updateDashboard();
  for (const item of tabs) {
    item.setAttribute("aria-selected", String(item === tab));
    item.tabIndex = item === tab ? 0 : -1;
  }
  void poll();
}

for (const [index, tab] of tabs.entries()) {
  tab.addEventListener("click", () => selectTab(tab));
  tab.addEventListener("keydown", (event) => {
    const next = { ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length,
      Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    tabs[next].focus();
    selectTab(tabs[next]);
  });
}

function openEditor(original) {
  editingProfile = original?.name || "";
  $("editor-title").textContent = original ? "Edit project" : "New project";
  $("editor-name").value = original?.name || "";
  $("editor-path").value = original?.path || $("project-folder").value;
  $("editor-servers").value = original?.language_servers.join(", ") || "";
  $("server-picker").value = "";
  $("project-error").hidden = true;
  $("project-editor").showModal();
}

async function browse(input) {
  const folder = await api.browse_folder(input.value);
  if (folder) input.value = folder;
  return folder;
}

function confirmSetup() {
  const dialog = $("setup");
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "continue"), { once: true });
  });
}

function connect(checkOnly) {
  return runAction(checkOnly ? "Run diagnostics" : "Connect", async () => {
    await stage();
    let result = await api.start_connection(checkOnly, false);
    if (result.confirm_setup && await confirmSetup()) result = await api.start_connection(checkOnly, true);
    if (result.stream) {
      $("api-key").value = "";
      selectTab(tabs.find((tab) => tab.dataset.stream === result.stream));
    }
  });
}

function bindControls() {
  const selectSerenaView = (view) => {
    serenaView = view;
    updateDashboard();
    if (view === "logs") log.scrollTop = log.scrollHeight;
  };
  $("serena-overview-tab").addEventListener("click", () => selectSerenaView("overview"));
  $("serena-logs-tab").addEventListener("click", () => selectSerenaView("logs"));
  for (const id of ["serena-overview-tab", "serena-logs-tab"]) {
    $(id).addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const view = event.key === "Home" ? "overview" : event.key === "End" ? "logs"
        : serenaView === "overview" ? "logs" : "overview";
      selectSerenaView(view);
      $(view === "overview" ? "serena-overview-tab" : "serena-logs-tab").focus();
    });
  }
  $("reload-dashboard").addEventListener("click", () => {
    if (dashboardUrl) $("dashboard-frame").src = dashboardUrl;
  });
  $("open-dashboard").addEventListener("click", () =>
    runAction("Open Serena dashboard", () => api.open_serena_dashboard()));
  for (const id of ["project-folder", "tunnel-id", "api-key", "allow-edits"]) {
    $(id).addEventListener("input", () => {
      if (id === "project-folder") manualFolder = $(id).value;
      if (id === "api-key") keyEditRevision = revision + 1;
      void stage();
    });
  }
  $("project-profile").addEventListener("change", () => {
    $("project-folder").value = profiles.get($("project-profile").value)?.path ?? manualFolder;
    void stage();
  });
  $("settings-button").addEventListener("click", () => {
    $("settings-error").hidden = true;
    $("settings").showModal();
  });
  $("tray-button").addEventListener("click", () => runAction("Minimize to tray", async () => {
    await stage();
    await api.minimize_to_tray();
  }));
  $("browse-project").addEventListener("click", () => runAction("Select project folder", async () => {
    const folder = await browse($("project-folder"));
    if (folder) {
      manualFolder = folder;
      await stage();
    }
  }));
  $("new-project").addEventListener("click", () => openEditor());
  $("edit-project").addEventListener("click", () => openEditor(profiles.get($("project-profile").value)));
  $("editor-browse").addEventListener("click", () =>
    runAction("Select project folder", () => browse($("editor-path")), "project-error"));
  $("add-server").addEventListener("click", () => {
    const servers = [$("editor-servers").value, $("server-picker").value].join(",")
      .split(",").map((id) => id.trim().toLowerCase()).filter(Boolean);
    if (servers.some((id) => !/^[a-z0-9][a-z0-9_-]*$/.test(id))) {
      showError("Language servers", new Error("Enter comma-separated IDs such as python or typescript."), "project-error");
      return;
    }
    $("editor-servers").value = [...new Set(servers)].join(", ");
    $("server-picker").value = "";
    $("project-error").hidden = true;
  });
  $("project-form").addEventListener("submit", (event) => {
    event.preventDefault();
    void runAction("Save project", async () => {
      await stage();
      loadProfiles(await api.save_project(
        editingProfile, $("editor-name").value, $("editor-path").value, $("editor-servers").value,
      ));
      $("project-editor").close();
    }, "project-error");
  });
  $("settings-form").addEventListener("submit", (event) => {
    event.preventDefault();
    void runAction("Save settings", async () => {
      await stage();
      await api.save_settings();
      $("api-key").value = "";
      $("settings").close();
      selectTab(tabs[0]);
    }, "settings-error");
  });
  $("connect").addEventListener("click", () => connect(false));
  $("diagnostics").addEventListener("click", () => connect(true));
  $("stop").addEventListener("click", () => runAction("Stop", () => api.stop()));
  $("restart").addEventListener("click", () => runAction("Restart Serena", async () => {
    await stage();
    if (await api.restart_serena()) selectTab(tabs[1]);
  }));
  for (const button of document.querySelectorAll("[data-help]")) {
    button.addEventListener("click", () => runAction("Open browser", () => api.open_help(button.dataset.help)));
  }
  for (const button of document.querySelectorAll("[data-close]")) {
    button.addEventListener("click", () => $(button.dataset.close).close());
  }
}

window.addEventListener("pywebviewready", async () => {
  api = window.pywebview.api;
  try {
    const form = await api.initial_state();
    loadProfiles(form);
    manualFolder = form.settings.project;
    $("tunnel-id").value = form.settings.tunnel_id;
    $("allow-edits").checked = form.settings.allow_edits;
    updateProjectControls();
    bindControls();
    await poll();
    setInterval(poll, 400);
  } catch (error) {
    showError("Open Serena Tunnel", error);
  }
}, { once: true });
