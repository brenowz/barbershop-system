
"use strict";

let csrfToken = null;
let orders = [];

const $ = selector => document.querySelector(selector);

const money = cents => new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL"
}).format(cents / 100);

/* Requests to FastAPI */

async function api(path, method = "GET", body = null) {
  const headers = {};

  if (body !== null) {
    headers["Content-Type"] = "application/json";
  }

  if (csrfToken && !["GET", "HEAD"].includes(method)) {
    headers["X-CSRF-Token"] = csrfToken;
  }

  const response = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body === null ? undefined : JSON.stringify(body)
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === "string"
      ? detail
      : `Erro HTTP ${response.status}`;

    throw new Error(message);
  }

  return data;
}

/* Messages and screen navigation */

function showMessage(message, error = false) {
  const element = $("#admin-message");

  element.textContent = message;
  element.className = error
    ? "status-message error"
    : "status-message success";
}

function showLogin() {
  csrfToken = null;

  $("#login-screen").hidden = false;
  $("#dashboard-screen").hidden = true;
}

function showDashboard() {
  $("#login-screen").hidden = true;
  $("#dashboard-screen").hidden = false;

  changeTab("orders");
}

function changeTab(tab) {
  const showOrders = tab === "orders";

  $("#orders-section").hidden = !showOrders;
  $("#pix-section").hidden = showOrders;
  $("#order-pix-section").hidden = true;

  $("#orders-tab").classList.toggle("active", showOrders);
  $("#pix-tab").classList.toggle("active", !showOrders);

  $("#orders-tab").setAttribute(
    "aria-pressed",
    String(showOrders)
  );

  $("#pix-tab").setAttribute(
    "aria-pressed",
    String(!showOrders)
  );
}

/* Login */

async function login(event) {
  event.preventDefault();

  const button = $("#login-button");
  const error = $("#login-error");

  button.disabled = true;
  error.hidden = true;

  try {
    const result = await api("/api/admin/login", "POST", {
      username: $("#admin-user").value.trim(),
      password: $("#admin-pass").value
    });

    csrfToken = result.csrf_token;
    $("#admin-pass").value = "";

    showDashboard();
    await loadOrders();

  } catch (exception) {
    showLogin();
    error.textContent = exception.message;
    error.hidden = false;

  } finally {
    button.disabled = false;
  }
}

async function logout() {
  try {
    await api("/api/admin/logout", "POST");

  } catch (error) {
    showMessage(error.message, true);

  } finally {
    $("#admin-pass").value = "";
    orders = [];
    showLogin();
  }
}

/* Orders */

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

async function loadOrders() {
  orders = await api("/api/admin/orders");

  const paid = orders.filter(order => order.status === "PAID");

  const received = paid.reduce(
    (sum, order) => sum + order.total_cents,
    0
  );

  $("#total-orders").textContent = orders.length;
  $("#total-received").textContent = money(received);

  $("#pending-orders").textContent = orders.filter(
    order => order.status !== "PAID"
  ).length;

  renderOrders();
}

function renderOrders() {
  const container = $("#orders-list");
  container.replaceChildren();

  if (!orders.length) {
    container.append(
      createElement("p", "Nenhum atendimento registrado.", "muted")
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

    const services = order.items
      .map(item => item.name)
      .join(" · ");

    card.append(
      createElement("p", services || "Pix avulso", "muted")
    );

    card.append(
      createElement("p", money(order.total_cents), "order-total")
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

    if (order.status !== "PAID") {
      actions.append(
        createAction("Ver QR Code", () => showOrderPix(order.id))
      );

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
          "Confirmar pagamento",
          () => confirmPayment(order)
        )
      );
    }

    card.append(actions);
    container.append(card);
  });
}

/* Updating the final amount */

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

/* Manual payment confirmation */

async function confirmPayment(order) {
  const checked = confirm(
    "Você conferiu o recebimento no aplicativo Inter?\n\n" +
    "Confirme somente se o dinheiro realmente entrou."
  );

  if (!checked) return;

  const reference = prompt(
    "Informe o identificador/autenticação da transação no Inter:"
  );

  if (reference === null) return;

  if (reference.trim().length < 4) {
    throw new Error("Informe uma referência bancária válida.");
  }

  await api(`/api/admin/orders/${order.id}/confirm`, "POST", {
    bank_reference: reference.trim()
  });

  await loadOrders();

  showMessage(
    `Pagamento do atendimento #${order.id} confirmado.`
  );
}

/* Pix generation */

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

  if (!data.pix_copy_paste || !data.pix_qr_data_url) {
    container.append(
      createElement(
        "p",
        "Pix indisponível. Configure a chave Pix no servidor " +
        "e confirme o valor final do atendimento, se necessário.",
        "muted"
      )
    );

    return false;
  }

  const image = document.createElement("img");

  image.src = data.pix_qr_data_url;
  image.alt = "QR Code Pix para pagamento";
  image.style.cssText =
    "display:block;width:min(270px,100%);margin:20px auto;";

  const label = createElement("label", "Pix Copia e Cola");

  const code = document.createElement("textarea");
  code.value = data.pix_copy_paste;
  code.readOnly = true;
  code.rows = 4;

  const copy = createAction("Copiar Pix", async () => {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(code.value);
      showMessage("Código Pix copiado.");
    } else {
      code.focus();
      code.select();
      showMessage("Selecione e copie o código Pix.");
    }
  });

  container.append(image, label, code, copy);

  return true;
}

async function generateManualPix(event) {
  event.preventDefault();

  const button = $("#generate-pix-button");
  button.disabled = true;

  try {
    const customerName =
      $("#pix-customer").value.trim() || "Pix avulso";

    const amount = parseAmount($("#pix-amount").value);

    const data = await api("/api/admin/pix/manual", "POST", {
      customer_name: customerName,
      amount
    });

    $("#pix-placeholder").hidden = true;
    $("#pix-output").hidden = false;

    $("#pix-order-label").textContent =
      `Atendimento #${data.id} · ${money(data.total_cents)}`;

    if (data.pix_copy_paste && data.pix_qr_data_url) {
      $("#pix-qr-image").src = data.pix_qr_data_url;
      $("#pix-code").value = data.pix_copy_paste;
      $("#pix-output").hidden = false;
    } else {
      $("#pix-output").hidden = true;
      $("#pix-placeholder").hidden = false;

      $("#pix-placeholder").textContent =
        `Atendimento #${data.id} registrado, mas a chave Pix ` +
        "ainda não está configurada no servidor.";
    }

    await loadOrders();

    showMessage(`Atendimento #${data.id} registrado.`);

  } catch (error) {
    showMessage(error.message, true);

  } finally {
    button.disabled = false;
  }
}

async function showOrderPix(orderId) {
  const data = await api(`/api/admin/orders/${orderId}/pix`);

  const section = $("#order-pix-section");
  const content = $("#order-pix-content");

  displayPix(data, content);

  section.hidden = false;

  section.scrollIntoView({
    behavior: "smooth",
    block: "start"
  });
}

/* Initialization */

document.addEventListener("DOMContentLoaded", () => {
  $("#login-form").addEventListener("submit", login);
  $("#logout-button").addEventListener("click", logout);

  $("#orders-tab").addEventListener("click", () => {
    changeTab("orders");
  });

  $("#pix-tab").addEventListener("click", () => {
    changeTab("pix");
  });

  $("#refresh-button").addEventListener("click", async () => {
    try {
      await loadOrders();
      showMessage("Atendimentos atualizados.");
    } catch (error) {
      showMessage(error.message, true);
    }
  });

  $("#pix-form").addEventListener(
    "submit",
    generateManualPix
  );

  $("#copy-pix-button").addEventListener("click", async () => {
    const code = $("#pix-code");

    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(code.value);
        showMessage("Código Pix copiado.");
      } else {
        code.focus();
        code.select();
        showMessage("Selecione e copie o código Pix.");
      }
    } catch (error) {
      showMessage("Não foi possível copiar automaticamente.", true);
    }
  });

  $("#close-order-pix").addEventListener("click", () => {
    $("#order-pix-section").hidden = true;
  });

  showLogin();
});
