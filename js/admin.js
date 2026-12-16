"use strict";

let csrfToken = null;
let orders = [];
let historyPage = 1;
let ordersPage = 1;
let historyRequest = 0;
let listRequest = 0;
let qrRequest = 0;

const $ = selector => document.querySelector(selector);

const moneyFormatter = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL"
});
const money = cents => moneyFormatter.format(cents / 100);

/* Comunicação com a API */

async function api(path, method = "GET", body = null, headers = {}) {

  if (body !== null) {
    headers["Content-Type"] = "application/json";
  }

  if (csrfToken && !["GET", "HEAD"].includes(method)) {
    headers["X-CSRF-Token"] = csrfToken;
  }

  const session = csrfToken;
  const response = await fetch(path, {
    method,
    headers,
    cache: "no-store",
    credentials: "same-origin",
    signal: AbortSignal.timeout(15000),
    body: body === null ? undefined : JSON.stringify(body)
  }).catch(() => {
    throw new Error("Falha de conexão. Verifique a rede e tente novamente.");
  });

  const data = await response.json().catch(() => null);
  if (session !== csrfToken) {
    throw new Error("A sessão mudou. Atualize a página.");
  }

  if (!response.ok) {
    const detail = data?.detail;
    let message = typeof detail === "string"
      ? detail
      : `Erro HTTP ${response.status}`;

    if (response.status === 401 && session) {
      message = "Sessão expirada ou inválida. Entre novamente.";
      showLogin(message);
    } else if (response.status === 403) {
      message = "Operação recusada. Atualize a página para validar sua sessão.";
    } else if (response.status === 429) {
      const seconds = Number(response.headers.get("Retry-After"));
      message = "Muitas tentativas. " + (seconds > 0
        ? `Tente novamente em ${Math.ceil(seconds)} segundos.`
        : "Tente novamente mais tarde.");
    }
    throw Object.assign(new Error(message), {
      status: response.status, conflict: response.headers.get("X-Checkout-Conflict")
    });
  }

  if (!data) throw new Error("Resposta inválida do servidor.");
  return data;
}

/* Mensagens e navegação */

function showMessage(message, error = false) {
  const element = $("#admin-message");

  element.textContent = message;
  element.className = error
    ? "status-message error"
    : "status-message success";
}

function showLogin(message = "") {
  $("#receipt-dialog").close();
  csrfToken = null;
  orders = [];
  ordersPage = 1;
  $("#orders-page").textContent = "";
  $("#orders-prev").disabled = $("#orders-next").disabled = true;
  listRequest++;
  historyRequest++;
  qrRequest++;
  $("#history-list").replaceChildren();
  $("#orders-list").replaceChildren();
  $("#order-pix-content").replaceChildren();
  $("#pix-form").reset();
  catalogRevision++;
  manualOperation = null;
  if (manualStorage) {
    try { sessionStorage.removeItem(manualStorage); } catch {}
  }
  manualStorage = "";
  $("#pix-options").replaceChildren();
  updateManualForm();
  $("#admin-pass").value = "";
  $("#login-error").textContent = message;
  $("#login-error").hidden = !message;
  for (const id of ["total-orders", "total-received", "pending-orders"]) {
    $("#" + id).textContent = "—";
  }

  $("#login-screen").hidden = false;
  $("#dashboard-screen").hidden = true;
}

async function showDashboard() {
  showMessage("");
  $("#login-screen").hidden = true;
  $("#dashboard-screen").hidden = false;

  changeTab("orders");
  try {
    await loadOrders();
  } catch (error) {
    showMessage("Não foi possível carregar os atendimentos. " + error.message, true);
  }
}

const dashboardTabs = ["orders", "history", "pix"];

function changeTab(tab) {
  for (const name of dashboardTabs) {
    const active = name === tab;
    $("#" + name + "-section").hidden = !active;
    const button = $("#" + name + "-tab");
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  }
  showMessage("");
  hideOrderPix();
  if (tab === "history") loadHistory(1);
  if (tab === "pix" && !$("#pix-options input") && $("#pix-mode").value === "services") {
    loadManualCatalog();
  }
}

function hideOrderPix() {
  qrRequest++;
  $("#order-pix-section").hidden = true;
  $("#order-pix-content").replaceChildren();
}

function updatePagination(section, page, pages) {
  $("#" + section + "-page").textContent = "Página " + page + " de " + pages;
  $("#" + section + "-prev").disabled = page <= 1;
  $("#" + section + "-next").disabled = page >= pages;
}

async function loadHistory(page) {
  const request = ++historyRequest;
  const list = $("#history-list");
  $("#history-prev").disabled = $("#history-next").disabled = true;
  $("#history-page").textContent = "";
  list.textContent = "Carregando pagamentos…";
  try {
    const data = await api("/api/admin/payments?page=" + page);
    if (request !== historyRequest) return;
    historyPage = data.page;
    list.replaceChildren();
    if (!data.payments.length) list.textContent = "Nenhum pagamento confirmado.";
    for (const payment of data.payments) {
      const card = createElement("article", "", "order-card");
      const when = payment.paid_at
        ? new Date(payment.paid_at).toLocaleString("pt-BR") : "Data não registrada";
      card.append(
        createElement("h3", "#" + payment.id + " — " + payment.customer_name),
        chargeDetails(payment),
        createElement("p", "Recebido: " + money(payment.total_cents), "order-total"),
        createElement("p", "Confirmação: " + when),
        createElement("p", "Referência bancária: " + (payment.bank_reference || "Não informada")),
        createElement("p", "Administrador: " + (payment.confirmed_by || "Não registrado"))
      );
      list.append(card);
    }
    updatePagination("history", page, data.pages);
  } catch (error) {
    if (request === historyRequest) list.textContent = "Falha ao carregar pagamentos. " + error.message;
  }
}

/* Login */

async function authenticate(restore) {

  const button = $("#login-button");
  const error = $("#login-error");

  button.disabled = true;
  error.hidden = true;

  try {
    const result = restore ? await api("/api/admin/session")
      : await api("/api/admin/login", "POST", {
      username: $("#admin-user").value.trim(),
      password: $("#admin-pass").value
    });

    if (!result.csrf_token || (restore && !result.authenticated)) {
      throw new Error("Não foi possível validar a sessão.");
    }
    csrfToken = result.csrf_token;
    manualStorage = "mauro-manual-" + result.username;
    $("#admin-pass").value = "";

  } catch (exception) {
    showLogin(restore && exception.status === 401 ? "" : exception.message);
    return;

  } finally {
    button.disabled = false;
  }
  await showDashboard();
}

async function logout() {
  const button = $("#logout-button");
  button.disabled = true;
  try {
    const result = await api("/api/admin/logout", "POST");
    if (!result.message) throw new Error("Resposta inesperada.");
    showLogin();

  } catch (error) {
    showMessage("Não foi possível confirmar a saída. " + error.message, true);

  } finally {
    button.disabled = false;
  }
}

/* Atendimentos */

function statusLabel(status) {
  const labels = {
    PAID: "Confirmado",
    PENDING: "Pendente",
    NEEDS_REVIEW: "Revisar valor"
  };

  return labels[status] || status;
}

function statusClass(status) {
  if (status === "PAID") return "status-paid";
  if (status === "PENDING") return "status-pending";
  return "status-review";
}

function createElement(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;

  return element;
}

function createAction(label, handler) {
  const button = createElement(
    "button", label, "button outline"
  );

  button.type = "button";

  button.addEventListener("click", async () => {
    button.disabled = true;

    try {
      await handler();
    } catch (error) {
      showMessage(error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  return button;
}

async function loadOrders(page = ordersPage) {
  const request = ++listRequest;
  const path = "/api/admin/orders" + (page === 1 ? "" : "?page=" + page);
  const {orders: items, summary = {}, page: current, pages} = await api(path);
  if (request !== listRequest) return;
  hideOrderPix();
  if (!Array.isArray(items)) throw new Error("Lista de atendimentos inválida.");
  orders = items;
  ordersPage = current;
  updatePagination("orders", current, pages);

  // Os indicadores da API abrangem todas as páginas. Preserve o fallback de listas antigas.
  const received = summary.received_cents ?? orders.filter(order => order.status === "PAID").reduce(
    (sum, order) => sum + order.total_cents,
    0
  );

  $("#total-orders").textContent = summary.total ?? orders.length;
  $("#total-received").textContent =
    summary.received_cents == null && summary.total > orders.length
      ? "—" : money(received);

  $("#pending-orders").textContent = summary.pending ?? orders.filter(
    order => order.status !== "PAID"
  ).length;

  renderOrders();
}

function renderOrders() {
  const container = $("#orders-list");
  container.replaceChildren();

  if (!orders.length) {
    container.append(
      createElement("p", "Nenhum atendimento pendente.", "muted")
    );
    return;
  }

  orders.forEach(order => {
    const card = createElement("article", "", "order-card");

    const header = createElement("div", "", "order-header");

    header.append(
      createElement("h3", `#${order.id} — ${order.customer_name}`)
    );

    header.append(
      createElement(
        "span",
        statusLabel(order.status),
        `status ${statusClass(order.status)}`
      )
    );

    card.append(header);

    card.append(chargeDetails(order));

    card.append(
      createElement("p", "Valor final: " + money(order.total_cents), "order-total")
    );

    card.append(
      createElement(
        "p",
        `Criado em: ${new Date(order.created_at).toLocaleString("pt-BR")}`,
        "muted"
      )
    );

    if (order.bank_reference) {
      card.append(
        createElement(
          "p",
          `Referência bancária: ${order.bank_reference}`,
          "muted"
        )
      );
    }

    const actions = createElement("div", "", "order-actions");

    if (order.txid && order.status === "PENDING") {
      card.append(createElement("p", "TXID: " + order.txid, "muted"));
      actions.append(
        createAction("Ver QR Code", () => showOrderPix(order.id))
      );
    } else if (order.status !== "PAID") {
      actions.append(
        createAction(
          "Definir valor",
          () => updateOrderAmount(order)
        )
      );
    }

    if (order.status === "PENDING") {
      actions.append(
        createAction(
          "Aceitar pagamento",
          () => confirmPayment(order)
        )
      );
    }

    actions.append(createAction("Recusar atendimento", () => rejectOrder(order)));
    card.append(actions);
    container.append(card);
  });
}

/* Ajuste de valor em pedidos legados */

async function updateOrderAmount(order) {
  const value = prompt(
    "Informe o valor final em reais:",
    (order.total_cents / 100).toFixed(2).replace(".", ",")
  );

  if (value === null) return;

  const amount = parseAmount(value);

  await api(`/api/admin/orders/${order.id}/amount`, "PATCH", {
    amount
  });

  await loadOrders();

  showMessage(
    `Valor do atendimento #${order.id} atualizado.`
  );
}

/* Conferência bancária */

async function finishOrder(order, action, body, message) {
  let result;
  try {
    result = await api("/api/admin/orders/" + order.id + "/" + action, "POST", body);
  } catch (error) {
    if (error.conflict === "amount") {
      try {
        await loadOrders();
      } catch {
        throw new Error("Valor alterado. Atualize a lista e confira novamente antes de confirmar.");
      }
    } else if (!error.status || error.status >= 500) {
      throw new Error("Resultado desconhecido. Confira os pendentes e o histórico antes de agir novamente.");
    }
    throw error;
  }
  if (result.status !== (action === "confirm" ? "PAID" : "REJECTED")) {
    throw new Error("Não foi possível confirmar a operação.");
  }
  hideOrderPix();
  if ($("#pix-output").dataset.order === String(order.id)) resetManualForm();
  orders = orders.filter(item => item.id !== order.id);
  renderOrders();
  if (!$("#history-section").hidden) loadHistory(1);
  try {
    await loadOrders();
    showMessage(message);
  } catch (error) {
    showMessage(message + " Falha ao atualizar os indicadores. " + error.message, true);
  }
}

async function confirmPayment(order) {
  const dialog = $("#receipt-dialog");
  const form = $("#receipt-form");
  const verified = $("#receipt-verified");
  const accept = $("#receipt-accept");
  const input = $("#bank-reference");
  const total = money(order.total_cents);
  form.reset();
  input.setCustomValidity("");
  verified.checked = false;
  accept.disabled = true;
  dialog.returnValue = "";
  $("#receipt-title").textContent = "Atendimento #" + order.id;
  $("#receipt-customer").textContent = order.customer_name || "";
  $("#receipt-customer").hidden = !order.customer_name;
  $("#receipt-total").textContent = total;
  $("#receipt-statement").textContent =
    "Confirmo que verifiquei o recebimento de " + total + " na conta bancária.";

  verified.onchange = () => { accept.disabled = !verified.checked; };
  $("#receipt-cancel").onclick = () => dialog.close();
  input.oninput = () => input.setCustomValidity("");
  form.onsubmit = event => {
    event.preventDefault();
    if (!verified.checked || accept.disabled) return;
    const reference = input.value.normalize("NFKC").replace(/\s/g, "").toUpperCase();
    if (reference && !/^[A-Z0-9][A-Z0-9._/-]{2,149}$/.test(reference)) {
      input.setCustomValidity("Informe uma referência válida de 3 a 150 caracteres ou deixe em branco.");
      input.reportValidity();
      return;
    }
    accept.disabled = true;
    dialog.close("accepted");
  };
  await new Promise(resolve => {
    dialog.addEventListener("close", resolve, {once: true});
    dialog.showModal();
  });
  if (dialog.returnValue !== "accepted" || !verified.checked) return;
  await finishOrder(order, "confirm", {
    receipt_verified: verified.checked,
    bank_reference: input.value.trim() || null,
    expected_total_cents: order.total_cents
  }, "Pagamento do atendimento #" + order.id + " confirmado.");
}

async function rejectOrder(order) {
  if (!confirm("Recusar o atendimento #" + order.id + " de " + money(order.total_cents) +
    "?\n\nA recusa não cancela o QR Code Pix estático no banco e não realiza estornos.")) return;
  await finishOrder(order, "reject", null, "Atendimento #" + order.id + " recusado.");
}

/* Emissão de Pix */

function parseAmount(value) {
  const normalized = value.trim().replace(",", ".");

  if (!/^\d+(\.\d{1,2})?$/.test(normalized)) {
    throw new Error("Informe um valor válido. Ex.: 35,00");
  }

  const amount = Number(normalized);

  if (!Number.isFinite(amount) || amount <= 0) {
    throw new Error("O valor deve ser maior que zero.");
  }

  return amount;
}

function displayPix(data, container) {
  container.replaceChildren();

  const image = document.createElement("img");

  image.src = data.pix_qr_data_url;
  image.alt = "QR Code Pix para pagamento";
  image.style.cssText =
    "display:block;width:min(270px,100%);margin:20px auto;";

  container.append(image);
}

function chargeDetails(order) {
  const details = createElement("div");
  const source = order.origin === "admin" ? "Painel · " + order.issued_by : "Site";
  const items = order.mode === "custom" ? "Pix avulso" :
    order.items.map(item => item.name).join(" · ") || "Serviços não registrados";
  details.append(createElement("p", source + " · " + items, "muted"));
  if (order.discount_cents) {
    const rate = order.discount_type === "percent"
      ? " (" + (order.discount_value / 100).toLocaleString("pt-BR") + "%)" : "";
    details.append(createElement("p", "Original: " + money(order.original_cents) +
      " · Desconto" + rate + ": " + money(order.discount_cents), "muted"));
  }
  return details;
}

let manualRevision = 0;
let catalogRevision = 0;
let manualBody = null;
let manualStorage = "";
let manualOperation = null;
let previewTimer;
let issuing = false;

function units(value) {
  const match = /^(\d{1,5})(?:[.,](\d{1,2}))?$/.exec(value.trim());
  if (!match) throw new Error("Informe um valor com até duas casas decimais.");
  return Number(match[1]) * 100 + Number((match[2] || "").padEnd(2, "0"));
}

async function loadManualCatalog(changed = false) {
  const request = ++catalogRevision;
  const container = $("#pix-options");
  const selected = new Set([...container.querySelectorAll(":checked")].map(el => el.value));
  container.textContent = "Carregando serviços…";
  updateManualForm();
  try {
    const catalog = await api("/api/catalog");
    if (request !== catalogRevision) return;
    const fragment = document.createDocumentFragment();
    for (const item of catalog) {
      const label = createElement("label");
      const checkbox = createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = item.id;
      checkbox.dataset.cents = item.price_cents;
      checkbox.checked = selected.has(item.id);
      label.append(checkbox, createElement("span", item.name), createElement("span", money(item.price_cents)));
      fragment.append(label);
    }
    container.replaceChildren(fragment);
    if ($("#pix-mode").value === "services") updateManualForm(changed);
  } catch (error) {
    if (request === catalogRevision) container.textContent = "Catálogo indisponível. Reabra a aba para tentar novamente.";
  }
}

function manualPayload() {
  const mode = $("#pix-mode").value;
  const customer_name = $("#pix-customer").value.trim();
  if (customer_name.length < 2) throw new Error("Informe o nome do cliente.");
  if (mode === "custom") {
    const amount_cents = units($("#pix-amount").value);
    if (!amount_cents || amount_cents > 1000000) throw new Error("Informe de R$ 0,01 a R$ 10.000,00.");
    return {mode, customer_name, amount_cents};
  }
  const checked = [...document.querySelectorAll("#pix-options input:checked")];
  if (!checked.length) throw new Error("Selecione pelo menos um serviço.");
  const body = {
    mode, customer_name,
    service_ids: checked.map(el => el.value),
    expected_prices_cents: Object.fromEntries(checked.map(el => [el.value, Number(el.dataset.cents)]))
  };
  const type = $("#discount-type").value;
  if (type) {
    const value = units($("#discount-value").value);
    if (!value || (type === "percent" && value >= 10000)) throw new Error("Informe um desconto válido.");
    body.discount = {type, value};
  }
  return body;
}

function updateManualForm(changed = false) {
  clearTimeout(previewTimer);
  const revision = ++manualRevision;
  manualBody = null;
  $("#pix-output").hidden = true;
  $("#pix-placeholder").hidden = false;
  $("#pix-qr-image").removeAttribute("src");
  $("#pix-order-label").textContent = "";
  const custom = $("#pix-mode").value === "custom";
  $("#pix-custom").hidden = !custom;
  $("#pix-services").hidden = custom;
  const type = $("#discount-type").value;
  $("#discount-field").hidden = !type;
  $("#discount-label").textContent = type === "percent" ? "Desconto (%)" : "Desconto (R$)";
  for (const id of ["original", "reduction", "final"]) $("#pix-" + id).textContent = "—";
  const feedback = $("#pix-feedback");
  const button = $("#generate-pix-button");
  button.disabled = true;
  button.textContent = "Gerar QR Code";
  if (!csrfToken) return;
  let body;
  try {
    body = manualPayload();
  } catch (error) {
    feedback.textContent = error.message;
    return;
  }
  feedback.textContent = "Calculando…";
  previewTimer = setTimeout(async () => {
    try {
      const quote = await api("/api/admin/pix/preview", "POST", body);
      if (revision !== manualRevision) return;
      $("#pix-original").textContent = money(quote.original_cents);
      $("#pix-reduction").textContent = money(quote.discount_cents);
      $("#pix-final").textContent = money(quote.total_cents);
      manualBody = body;
      button.disabled = false;
      feedback.textContent = changed ? "Preços atualizados. Confira o total e confirme novamente." : "";
      if (changed) button.textContent = "Confirmar novo valor e gerar QR Code";
    } catch (error) {
      if (revision !== manualRevision) return;
      if (error.conflict === "prices" && !changed) return loadManualCatalog(true);
      feedback.textContent = error.message;
    }
  }, 200);
}

function resetManualForm() {
  manualOperation = null;
  try { sessionStorage.removeItem(manualStorage); } catch {}
  $("#pix-form").reset();
  delete $("#pix-output").dataset.order;
  updateManualForm();
}

function operationKey(body) {
  const signature = JSON.stringify(body);
  if (!manualOperation) {
    try { manualOperation = JSON.parse(sessionStorage.getItem(manualStorage)); } catch {}
  }
  if (manualOperation?.signature !== signature) {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const key = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
    manualOperation = {key, signature};
    try { sessionStorage.setItem(manualStorage, JSON.stringify(manualOperation)); } catch {}
  }
  return manualOperation.key;
}

async function generateManualPix(event) {
  event.preventDefault();
  if (!manualBody || issuing) return;
  const button = $("#generate-pix-button");
  const revision = manualRevision;
  const body = manualBody;
  issuing = true;
  button.disabled = true;
  $("#pix-form").inert = true;
  $("#pix-feedback").textContent = "Gerando Pix…";
  try {
    const result = await api("/api/admin/pix/manual", "POST", body, {
      "Idempotency-Key": operationKey(body)
    });
    if (revision !== manualRevision) return;
    $("#pix-placeholder").hidden = true;
    $("#pix-output").hidden = false;
    $("#pix-output").dataset.order = result.id;
    $("#pix-order-label").textContent = "Atendimento #" + result.id + " · " + money(result.total_cents);
    const pending = result.status === "PENDING" && result.pix_qr_data_url;
    $("#pix-qr-image").hidden = !pending;
    if (pending) $("#pix-qr-image").src = result.pix_qr_data_url;
    $("#pix-feedback").textContent = pending ? "Aguardando confirmação do recebimento." :
      "Atendimento encerrado. Inicie uma nova cobrança.";
    manualBody = null;
    $("#pix-output").scrollIntoView({block: "nearest"});
    try {
      await loadOrders(1);
    } catch (error) {
      showMessage("Cobrança registrada. Atualize os pendentes. " + error.message, true);
    }
  } catch (error) {
    if (revision !== manualRevision) return;
    if (error.conflict === "prices") await loadManualCatalog(true);
    else if (!error.status || error.status >= 500) {
      $("#pix-feedback").textContent =
        "Falha de conexão ou do servidor. A cobrança pode ter sido registrada mesmo sem resposta. " +
        "Consulte os atendimentos pendentes antes de emitir novamente. " +
        "Para recuperar a mesma operação, mantenha os dados e tente de novo nesta aba.";
    } else $("#pix-feedback").textContent = error.message;
  } finally {
    issuing = false;
    $("#pix-form").inert = false;
    button.disabled = !manualBody;
  }
}

async function showOrderPix(orderId) {
  const request = ++qrRequest;
  const data = await api(`/api/admin/orders/${orderId}/pix`);

  if (request !== qrRequest) return;
  const section = $("#order-pix-section");
  const content = $("#order-pix-content");

  displayPix(data, content);

  section.hidden = false;

  section.scrollIntoView({
    behavior: "smooth",
    block: "start"
  });
}

/* Inicialização */

document.addEventListener("DOMContentLoaded", () => {
  $("#login-form").addEventListener("submit", event => {
    event.preventDefault();
    if (!$("#login-button").disabled) authenticate(false);
  });
  $("#logout-button").addEventListener("click", logout);

  for (const tab of dashboardTabs) {
    $("#" + tab + "-tab").addEventListener("click", () => changeTab(tab));
  }

  $("#history-refresh").addEventListener("click", () => loadHistory(1));
  $("#history-prev").addEventListener("click", () => loadHistory(historyPage - 1));
  $("#history-next").addEventListener("click", () => loadHistory(historyPage + 1));

  for (const [id, step] of [["orders-prev", -1], ["orders-next", 1]]) {
    $("#" + id).addEventListener("click", () => {
      loadOrders(ordersPage + step).catch(error => showMessage(error.message, true));
    });
  }

  $("#refresh-button").addEventListener("click", async () => {
    try {
      await loadOrders();
      showMessage("Atendimentos atualizados.");
    } catch (error) {
      showMessage(error.message, true);
    }
  });

  $("#pix-form").addEventListener("submit", generateManualPix);

  $("#pix-form").addEventListener("input", event => {
    if (event.target.id === "pix-mode" && event.target.value === "services" && !$("#pix-options input")) {
      loadManualCatalog();
    } else {
      updateManualForm();
    }
  });
  $("#pix-qr-image").addEventListener("error", () => {
    if (!$("#pix-output").hidden) {
      $("#pix-feedback").textContent = "Falha ao exibir a imagem. Recupere o QR Code na aba Pendentes.";
    }
  });
  $("#new-manual-pix").addEventListener("click", () => {
    resetManualForm();
    $("#pix-customer").focus();
  });

  $("#close-order-pix").addEventListener("click", () => {
    $("#order-pix-section").hidden = true;
  });

  authenticate(true);
});
