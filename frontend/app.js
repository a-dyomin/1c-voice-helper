const STORAGE_KEY = "onec_ai_control_hub_auth_v1";

const els = {
  tenantId: document.getElementById("tenantId"),
  authEmail: document.getElementById("authEmail"),
  authPassword: document.getElementById("authPassword"),
  loginBtn: document.getElementById("loginBtn"),
  registerBtn: document.getElementById("registerBtn"),
  logoutBtn: document.getElementById("logoutBtn"),
  authStatus: document.getElementById("authStatus"),

  form: document.getElementById("connectionForm"),
  name: document.getElementById("name"),
  baseUrl: document.getElementById("baseUrl"),
  infobaseName: document.getElementById("infobaseName"),
  channel: document.getElementById("channel"),
  servicePath: document.getElementById("servicePath"),
  username: document.getElementById("username"),
  password: document.getElementById("password"),
  apiToken: document.getElementById("apiToken"),
  agentEndpoint: document.getElementById("agentEndpoint"),
  connectionStatus: document.getElementById("connectionStatus"),

  refreshBtn: document.getElementById("refreshBtn"),
  connectionsList: document.getElementById("connectionsList"),
  connectionItemTpl: document.getElementById("connectionItemTpl"),

  jobsList: document.getElementById("jobsList"),
  jobItemTpl: document.getElementById("jobItemTpl"),

  voiceConnection: document.getElementById("voiceConnection"),
  commandText: document.getElementById("commandText"),
  sendCommandBtn: document.getElementById("sendCommandBtn"),
  confirmActionId: document.getElementById("confirmActionId"),
  confirmBtn: document.getElementById("confirmBtn"),
  voiceStatus: document.getElementById("voiceStatus"),
  voiceResult: document.getElementById("voiceResult"),
  voiceBtn: document.getElementById("voiceBtn"),

  inspectionConnection: document.getElementById("inspectionConnection"),
  inspectionStatus: document.getElementById("inspectionStatus"),
  inspectionReport: document.getElementById("inspectionReport"),
  scenariosList: document.getElementById("scenariosList"),
  scenarioItemTpl: document.getElementById("scenarioItemTpl"),
};

let accessToken = "";
let currentUser = null;
let connections = [];
let pollingTimer = null;
let recognition = null;

init();

function init() {
  bindEvents();
  restoreAuth();
  initVoiceRecognition();
  renderAuthState();
  if (isAuthed()) {
    refreshAll();
    startPolling();
  }
}

function bindEvents() {
  els.loginBtn.addEventListener("click", login);
  els.registerBtn.addEventListener("click", register);
  els.logoutBtn.addEventListener("click", logout);

  els.form.addEventListener("submit", onCreateConnection);
  els.refreshBtn.addEventListener("click", refreshAll);

  els.sendCommandBtn.addEventListener("click", sendVoiceCommand);
  els.confirmBtn.addEventListener("click", confirmAction);

  els.voiceConnection.addEventListener("change", () => {
    els.inspectionConnection.value = els.voiceConnection.value;
    renderInspection();
  });
  els.inspectionConnection.addEventListener("change", () => {
    els.voiceConnection.value = els.inspectionConnection.value;
    renderInspection();
  });
}

function startPolling() {
  if (pollingTimer) clearInterval(pollingTimer);
  pollingTimer = setInterval(() => {
    if (!isAuthed()) return;
    refreshAll();
  }, 4000);
}

function stopPolling() {
  if (pollingTimer) {
    clearInterval(pollingTimer);
    pollingTimer = null;
  }
}

function initVoiceRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    els.voiceBtn.disabled = true;
    els.voiceBtn.textContent = "Голос недоступен";
    return;
  }

  recognition = new SpeechRecognition();
  recognition.lang = "ru-RU";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;

  els.voiceBtn.addEventListener("click", () => recognition.start());
  recognition.onresult = (event) => {
    const text = event.results[0][0].transcript.trim();
    if (text) {
      els.commandText.value = text;
      setVoiceStatus("Голос распознан.");
    }
  };
  recognition.onerror = (event) => setVoiceStatus(`Ошибка распознавания: ${event.error}`);
}

function isAuthed() {
  return Boolean(accessToken);
}

function restoreAuth() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw);
    accessToken = parsed.accessToken || "";
    currentUser = parsed.currentUser || null;
    els.tenantId.value = parsed.tenantId || "";
    els.authEmail.value = parsed.email || "";
  } catch (_) {
    accessToken = "";
    currentUser = null;
  }
}

function persistAuth() {
  const payload = {
    accessToken,
    currentUser,
    tenantId: els.tenantId.value.trim(),
    email: els.authEmail.value.trim(),
  };
  localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
}

function clearAuthStorage() {
  localStorage.removeItem(STORAGE_KEY);
}

function renderAuthState() {
  const authed = isAuthed();
  els.logoutBtn.disabled = !authed;
  els.form.querySelectorAll("input,select,button").forEach((node) => {
    node.disabled = !authed;
  });
  els.refreshBtn.disabled = !authed;
  els.sendCommandBtn.disabled = !authed;
  els.confirmBtn.disabled = !authed;
  els.voiceConnection.disabled = !authed;
  els.inspectionConnection.disabled = !authed;
  if (authed && currentUser) {
    setAuthStatus(`Вы вошли как ${currentUser.email} (tenant: ${currentUser.tenant_id}).`);
  } else {
    setAuthStatus("Войдите или зарегистрируйтесь, чтобы работать с вашим контуром.");
    els.connectionsList.innerHTML = `<li class="list-item"><p class="item-sub">Нет авторизации.</p></li>`;
    els.jobsList.innerHTML = `<li class="list-item"><p class="item-sub">Нет авторизации.</p></li>`;
    els.scenariosList.innerHTML = `<li class="list-item"><p class="item-sub">Нет авторизации.</p></li>`;
    els.inspectionReport.textContent = "";
  }
}

async function register() {
  const payload = authPayload();
  if (!payload) return;
  try {
    const data = await apiPost("/api/v1/auth/register", payload, false);
    applySession(data);
    await refreshAll();
    startPolling();
  } catch (error) {
    setAuthStatus(`Ошибка регистрации: ${error.message}`);
  }
}

async function login() {
  const payload = authPayload();
  if (!payload) return;
  try {
    const data = await apiPost("/api/v1/auth/login", payload, false);
    applySession(data);
    await refreshAll();
    startPolling();
  } catch (error) {
    setAuthStatus(`Ошибка входа: ${error.message}`);
  }
}

function logout() {
  accessToken = "";
  currentUser = null;
  clearAuthStorage();
  stopPolling();
  renderAuthState();
}

function authPayload() {
  const tenantId = els.tenantId.value.trim();
  const email = els.authEmail.value.trim();
  const password = els.authPassword.value;
  if (!tenantId || !email || !password) {
    setAuthStatus("Нужны tenant, email и пароль.");
    return null;
  }
  return { tenant_id: tenantId, email, password };
}

function applySession(session) {
  accessToken = session.access_token || "";
  currentUser = session.user || null;
  persistAuth();
  renderAuthState();
}

async function refreshAll() {
  if (!isAuthed()) {
    renderAuthState();
    return;
  }
  await Promise.all([refreshConnections(), refreshJobs()]);
}

async function refreshConnections() {
  try {
    const data = await apiGet("/api/v1/connections");
    connections = Array.isArray(data) ? data : [];
  } catch (error) {
    if (error.status === 401) {
      logout();
      setAuthStatus("Сессия истекла. Войдите снова.");
      return;
    }
    setConnectionStatus(`Ошибка получения подключений: ${error.message}`);
    return;
  }

  renderConnections();
  renderConnectionSelectors();
  renderInspection();
}

function renderConnections() {
  els.connectionsList.innerHTML = "";
  if (!connections.length) {
    els.connectionsList.innerHTML = `<li class="list-item"><p class="item-sub">Подключений пока нет.</p></li>`;
    return;
  }

  connections.forEach((connection) => {
    const node = els.connectionItemTpl.content.firstElementChild.cloneNode(true);
    node.querySelector(".item-title").textContent = connection.name;
    node.querySelector(".item-sub").textContent = [
      connection.base_url,
      `channel=${connection.channel}`,
      `training=${connection.training_status}`,
      `discovery=${connection.discovery_status || "idle"}`,
    ].join(" | ");
    node.querySelector(".badge").textContent = connection.discovery_status || connection.training_status;
    node.querySelector(".train-btn").addEventListener("click", () => startTraining(connection.id));
    els.connectionsList.appendChild(node);
  });
}

function renderConnectionSelectors() {
  const selectedVoice = els.voiceConnection.value;
  const selectedInspection = els.inspectionConnection.value;
  els.voiceConnection.innerHTML = "";
  els.inspectionConnection.innerHTML = "";

  connections.forEach((connection) => {
    const label = `${connection.name} (${connection.discovery_status || "idle"})`;
    const optionA = document.createElement("option");
    optionA.value = connection.id;
    optionA.textContent = label;
    const optionB = optionA.cloneNode(true);
    els.voiceConnection.appendChild(optionA);
    els.inspectionConnection.appendChild(optionB);
  });

  const fallback = connections[0]?.id || "";
  els.voiceConnection.value = connections.find((c) => c.id === selectedVoice)?.id || fallback;
  els.inspectionConnection.value = connections.find((c) => c.id === selectedInspection)?.id || els.voiceConnection.value || fallback;
}

async function refreshJobs() {
  if (!isAuthed()) return;
  try {
    const data = await apiGet("/api/v1/training-jobs");
    const jobs = Array.isArray(data) ? data : [];
    renderJobs(jobs);
  } catch (error) {
    if (error.status === 401) {
      logout();
      setAuthStatus("Сессия истекла. Войдите снова.");
      return;
    }
    els.jobsList.innerHTML = `<li class="list-item"><p class="item-sub">Ошибка загрузки job: ${error.message}</p></li>`;
  }
}

function renderJobs(jobs) {
  els.jobsList.innerHTML = "";
  if (!jobs.length) {
    els.jobsList.innerHTML = `<li class="list-item"><p class="item-sub">Задачи обучения еще не запускались.</p></li>`;
    return;
  }
  jobs.slice(0, 8).forEach((job) => {
    const node = els.jobItemTpl.content.firstElementChild.cloneNode(true);
    node.querySelector(".item-title").textContent = `Job ${job.id.slice(0, 8)} | ${job.stage}`;
    node.querySelector(".item-sub").textContent = `connection=${job.connection_id} | logs=${job.logs?.length || 0}`;
    node.querySelector(".badge").textContent = job.status;
    node.querySelector(".bar").style.width = `${job.progress || 0}%`;
    els.jobsList.appendChild(node);
  });
}

function renderInspection() {
  els.scenariosList.innerHTML = "";
  const connectionId = els.inspectionConnection.value || els.voiceConnection.value;
  const connection = connections.find((item) => item.id === connectionId);

  if (!connection) {
    els.inspectionStatus.textContent = "Выберите подключение.";
    els.inspectionReport.textContent = "";
    els.scenariosList.innerHTML = `<li class="list-item"><p class="item-sub">Сценарии появятся после исследования базы.</p></li>`;
    return;
  }

  els.inspectionStatus.textContent = connection.discovery_summary || "Исследование еще не завершено.";
  const compactReport = {
    status: connection.discovery_status,
    last_discovery_at: connection.last_discovery_at,
    odata: connection.discovery_report?.odata || {},
    probes: connection.discovery_report?.probes || {},
    errors: connection.discovery_report?.errors || [],
  };
  els.inspectionReport.textContent = JSON.stringify(compactReport, null, 2);

  const scenarios = Array.isArray(connection.standard_voice_scenarios) ? connection.standard_voice_scenarios : [];
  if (!scenarios.length) {
    els.scenariosList.innerHTML = `<li class="list-item"><p class="item-sub">Сценарии будут сформированы автоматически после исследования базы.</p></li>`;
    return;
  }

  scenarios.forEach((scenario) => {
    const node = els.scenarioItemTpl.content.firstElementChild.cloneNode(true);
    node.querySelector(".item-title").textContent = scenario.name;
    node.querySelector(".scenario-desc").textContent = scenario.description;
    node.querySelector(".scenario-reason").textContent = `Почему: ${scenario.reason || "без комментария"}`;
    node.querySelector(".scenario-example").textContent = `Пример: ${(scenario.sample_commands || []).join(" | ")}`;
    node.querySelector(".badge").textContent = scenario.availability;
    els.scenariosList.appendChild(node);
  });
}

async function onCreateConnection(event) {
  event.preventDefault();
  if (!isAuthed()) {
    setConnectionStatus("Нужна авторизация.");
    return;
  }
  const payload = {
    name: els.name.value.trim(),
    base_url: els.baseUrl.value.trim(),
    infobase_name: els.infobaseName.value.trim(),
    channel: els.channel.value,
    service_path: els.servicePath.value.trim(),
    username: els.username.value.trim(),
    password: els.password.value,
    api_token: els.apiToken.value.trim(),
    agent_endpoint: els.agentEndpoint.value.trim(),
  };
  try {
    await apiPost("/api/v1/connections", payload, true);
    els.form.reset();
    els.servicePath.value = "/hs/voice_assistant/command";
    setConnectionStatus("Подключение сохранено. Исследование базы запущено автоматически.");
    await refreshAll();
  } catch (error) {
    setConnectionStatus(`Ошибка сохранения: ${error.message}`);
  }
}

async function startTraining(connectionId) {
  if (!isAuthed()) {
    setConnectionStatus("Нужна авторизация.");
    return;
  }
  try {
    const data = await apiPost(`/api/v1/connections/${connectionId}/train`, {}, true);
    setConnectionStatus(`Переобучение запущено. job_id=${data.job_id}`);
    await refreshAll();
  } catch (error) {
    setConnectionStatus(`Не удалось запустить обучение: ${error.message}`);
  }
}

async function sendVoiceCommand() {
  if (!isAuthed()) {
    setVoiceStatus("Нужна авторизация.");
    return;
  }
  const connectionId = els.voiceConnection.value;
  const commandText = els.commandText.value.trim();
  if (!connectionId || !commandText) {
    setVoiceStatus("Выберите подключение и введите команду.");
    return;
  }
  try {
    const data = await apiPost(
      "/api/v1/voice/commands",
      {
        connection_id: connectionId,
        command_text: commandText,
      },
      true,
    );
    renderVoiceResult(data);
  } catch (error) {
    setVoiceStatus(`Ошибка отправки: ${error.message}`);
  }
}

async function confirmAction() {
  if (!isAuthed()) {
    setVoiceStatus("Нужна авторизация.");
    return;
  }
  const connectionId = els.voiceConnection.value;
  const actionId = els.confirmActionId.value.trim();
  if (!connectionId || !actionId) {
    setVoiceStatus("Нужны connection_id и confirm_action_id.");
    return;
  }
  try {
    const data = await apiPost(
      "/api/v1/voice/commands",
      {
        connection_id: connectionId,
        command_text: "",
        confirm_action_id: actionId,
      },
      true,
    );
    renderVoiceResult(data);
  } catch (error) {
    setVoiceStatus(`Ошибка подтверждения: ${error.message}`);
  }
}

function renderVoiceResult(data) {
  setVoiceStatus(data.message || "Операция выполнена.");
  if (data.status === "confirmation_required" && data.action_id) {
    els.confirmActionId.value = data.action_id;
  }
  els.voiceResult.textContent = JSON.stringify(data, null, 2);
}

function setAuthStatus(text) {
  els.authStatus.textContent = text;
}

function setConnectionStatus(text) {
  els.connectionStatus.textContent = text;
}

function setVoiceStatus(text) {
  els.voiceStatus.textContent = text;
}

async function apiGet(path) {
  const headers = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const response = await fetch(path, { headers });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    const err = new Error(data?.detail || `HTTP ${response.status}`);
    err.status = response.status;
    throw err;
  }
  return data;
}

async function apiPost(path, body, withAuth) {
  const headers = { "Content-Type": "application/json" };
  if (withAuth && accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const response = await fetch(path, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });
  const data = await parseJsonSafe(response);
  if (!response.ok) {
    const err = new Error(data?.detail || `HTTP ${response.status}`);
    err.status = response.status;
    throw err;
  }
  return data;
}

async function parseJsonSafe(response) {
  try {
    return await response.json();
  } catch (_) {
    return null;
  }
}

