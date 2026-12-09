
"use strict";

const PAYMENT_STORAGE_KEY =
  "mauro-cortes-selected-services";


// ==================================================
// ENVIO DO PEDIDO
// ==================================================

async function registerOrder(customerName, serviceIds) {
  const response = await fetch("/api/orders", {
    method: "POST",
    headers: {
      "Content-Type": "application/json"
    },
    body: JSON.stringify({
      customer_name: customerName,
      service_ids: serviceIds
    })
  });

  const responseText = await response.text();

  let data;

  try {
    data = JSON.parse(responseText);
  } catch {
    throw new Error(
      "Não foi possível interpretar a resposta da API. " +
      "Verifique se o site está sendo executado pelo FastAPI."
    );
  }

  if (!response.ok) {
    let message = "Não foi possível registrar o atendimento.";

    if (typeof data.detail === "string") {
      message = data.detail;
    } else if (response.status === 422) {
      message = "Confira o nome e os serviços selecionados.";
    }

    throw new Error(message);
  }

  return data;
}


// ==================================================
// SERVIÇOS SELECIONADOS
// ==================================================

function getSelectedServices() {
  try {
    const saved = JSON.parse(
      localStorage.getItem(PAYMENT_STORAGE_KEY) || "[]"
    );

    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}


// ==================================================
// RESULTADO DO ATENDIMENTO
// ==================================================

function showPaymentResult(order) {
  const container = document.querySelector(
    "#payment-result"
  );

  if (!container) return;

  container.replaceChildren();
  container.hidden = false;

  const title = document.createElement("h3");
  title.textContent = `Atendimento #${order.id}`;

  const message = document.createElement("p");

  container.append(title, message);

  if (order.status === "NEEDS_REVIEW") {
    message.textContent =
      "Atendimento registrado. O barbeiro precisa " +
      "confirmar o valor final antes do pagamento.";
    return;
  }

  if (!order.pix_copy_paste || !order.pix_qr_data_url) {
    message.textContent =
      "Atendimento registrado com sucesso! " +
      "O pagamento Pix ainda não está disponível " +
      "nesta versão do sistema.";
    return;
  }

  message.textContent =
    "Confira o destinatário e o valor antes de pagar. " +
    "O pagamento só será confirmado pelo barbeiro.";

  const qrCode = document.createElement("img");
  qrCode.src = order.pix_qr_data_url;
  qrCode.alt = "QR Code Pix do atendimento";
  qrCode.width = 220;

  const pixCode = document.createElement("textarea");
  pixCode.value = order.pix_copy_paste;
  pixCode.readOnly = true;
  pixCode.rows = 4;
  pixCode.setAttribute(
    "aria-label",
    "Código Pix Copia e Cola"
  );

  const copyButton = document.createElement("button");
  copyButton.type = "button";
  copyButton.textContent = "Copiar Pix";

  copyButton.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(pixCode.value);
      copyButton.textContent = "Código copiado!";
    } catch {
      pixCode.focus();
      pixCode.select();
      copyButton.textContent =
        "Selecione e copie o código";
    }
  });

  container.append(qrCode, pixCode, copyButton);
}


// ==================================================
// REGISTRO DO ATENDIMENTO
// ==================================================

async function handlePayment() {
  const nameInput = document.querySelector(
    "#customer-name"
  );

  const button = document.querySelector(
    "#btn-generate-pix"
  );

  const result = document.querySelector(
    "#payment-result"
  );

  if (!nameInput || !button || !result) {
    return;
  }

  const customerName = nameInput.value.trim();
  const serviceIds = getSelectedServices();

  if (customerName.length < 2) {
    alert("Informe o nome do cliente.");
    nameInput.focus();
    return;
  }

  if (serviceIds.length === 0) {
    alert("Selecione pelo menos um serviço.");
    return;
  }

  button.disabled = true;
  button.textContent = "Registrando...";
  result.hidden = true;

  try {
    const order = await registerOrder(
      customerName,
      serviceIds
    );

    showPaymentResult(order);
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Registrar atendimento";
  }
}


// ==================================================
// INICIALIZAÇÃO
// ==================================================

document.addEventListener("DOMContentLoaded", () => {
  const button = document.querySelector(
    "#btn-generate-pix"
  );

  if (button) {
    button.addEventListener(
      "click",
      handlePayment
    );
  }
});
