
"use strict";

const PAYMENT_STORAGE_KEY = "mauro-cortes-selected-services";

// Envia os dados do atendimento para o Python.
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

  const data = await response.json();

  if (!response.ok) {
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Não foi possível registrar o atendimento."
    );
  }

  return data;
}

// Recupera os serviços selecionados pelo cliente.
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

// Mostra o resultado retornado pelo backend.
function showPaymentResult(order) {
  const container = document.querySelector("#payment-result");

  container.replaceChildren();
  container.hidden = false;

  const title = document.createElement("h3");
  title.textContent = `Atendimento #${order.id}`;

  const message = document.createElement("p");

  container.append(title, message);

  if (order.status === "NEEDS_REVIEW") {
    message.textContent =
      "Atendimento registrado! O barbeiro precisa confirmar " +
      "o valor final antes da geração do Pix.";
    return;
  }

  if (!order.pix_copy_paste || !order.pix_qr_data_url) {
    message.textContent =
      "Atendimento registrado! O Pix ainda não está " +
      "configurado. Consulte o barbeiro.";
    return;
  }

  message.textContent =
    "Confira o destinatário e o valor antes de pagar.";

  const qrCode = document.createElement("img");
  qrCode.src = order.pix_qr_data_url;
  qrCode.alt = "QR Code Pix do atendimento";
  qrCode.style.width = "220px";

  const pixCode = document.createElement("textarea");
  pixCode.value = order.pix_copy_paste;
  pixCode.readOnly = true;
  pixCode.rows = 4;
  pixCode.setAttribute("aria-label", "Pix Copia e Cola");

  const copyButton = document.createElement("button");
  copyButton.type = "button";
  copyButton.textContent = "Copiar Pix";

  copyButton.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(pixCode.value);
      copyButton.textContent = "Copiado!";
    } catch {
      pixCode.focus();
      pixCode.select();
      copyButton.textContent = "Selecione e copie o código";
    }
  });

  container.append(qrCode, pixCode, copyButton);
}

// Controla o botão de registrar atendimento.
async function handlePayment() {
  const nameInput = document.querySelector("#customer-name");
  const button = document.querySelector("#btn-generate-pix");
  const container = document.querySelector("#payment-result");

  const customerName = nameInput.value.trim();
  const serviceIds = getSelectedServices();

  if (customerName.length < 2) {
    alert("Informe seu nome.");
    nameInput.focus();
    return;
  }

  if (serviceIds.length === 0) {
    alert("Selecione pelo menos um serviço.");
    return;
  }

  button.disabled = true;
  button.textContent = "Registrando...";

  container.hidden = true;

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

document.addEventListener("DOMContentLoaded", () => {
  const button = document.querySelector("#btn-generate-pix");

  if (button) {
    button.addEventListener("click", handlePayment);
  }
});
