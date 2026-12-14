"use strict";

const CHECKOUT_STORAGE = "mauro-public-checkout";
let checkout = null;

const generateButton = document.querySelector("#btn-generate-pix");
const customerInput = document.querySelector("#customer-name");
const paymentResult = document.querySelector("#payment-result");
const newCheckout = document.querySelector("#new-checkout");
const footer = document.querySelector(".cart-footer");
const cartItems = document.querySelector("#cart-items");
const copyInstruction = "Copie o código e abra o aplicativo do seu banco para realizar o pagamento.";

function remember(operation) {
  checkout = operation;
  try {
    if (operation) sessionStorage.setItem(CHECKOUT_STORAGE, JSON.stringify(operation));
    else sessionStorage.removeItem(CHECKOUT_STORAGE);
  } catch {
    // A operação continua disponível em memória nesta página.
  }
}

function restoreCheckout() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(CHECKOUT_STORAGE));
    const data = JSON.parse(saved.body);
    if (typeof saved.key !== "string" || typeof data.customer_name !== "string" ||
        !Array.isArray(data.service_ids) || !data.expected_prices_cents) return;
    checkout = saved;
    if (sameServices(data.service_ids)) customerInput.value = data.customer_name;
    clearPaymentResult();
    if (canRecover()) {
      paymentResult.hidden = false;
      paymentResult.textContent = "A cobrança pode já ter sido criada. Recupere o atendimento para conferir.";
    }
  } catch {
    // Nenhuma operação válida disponível nesta aba.
  }
}

function sameServices(ids) {
  return ids.length === selectedServices.length && ids.every(id => selectedServices.includes(id));
}

function canRecover() {
  if (!checkout || checkout.state === "retry") return false;
  const data = JSON.parse(checkout.body);
  return data.customer_name === customerInput.value.trim() && sameServices(data.service_ids);
}

function clearPaymentResult() {
  footer.classList.remove("has-payment");
  document.querySelector("#cart-dialog").scrollTop = 0;
  newCheckout.hidden = true;
  paymentResult.hidden = true;
  paymentResult.replaceChildren();
  generateButton.hidden = false;
  updateGenerateLabel();
}

function updateGenerateLabel() {
  if (submitting) {
    generateButton.textContent = "Gerando Pix...";
    return;
  }
  generateButton.textContent = canRecover() ? "Recuperar atendimento" : "Gerar Pix";
}

function beginCheckout(customerName, serviceIds) {
  // A recuperação usa também os preços originais, mesmo após recarregar o catálogo.
  if (canRecover()) {
    remember({...checkout, state: "unknown"});
    return;
  }
  const body = JSON.stringify({
    customer_name: customerName,
    service_ids: serviceIds,
    expected_prices_cents: Object.fromEntries(
      serviceIds.map(id => [id, getServiceById(id).price_cents])
    )
  });
  if (checkout?.body === body) {
    remember({...checkout, state: "unknown"});
    return;
  }
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const key = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
  remember({key, body, state: "unknown"});
}

async function registerOrder(customerName, serviceIds) {
  beginCheckout(customerName, serviceIds);
  const {body, key} = checkout;
  const response = await fetch("/api/orders", {
    method: "POST",
    signal: AbortSignal.timeout(15000),
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": key
    },
    body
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

    if (response.status === 429 && response.headers.has("Retry-After")) {
      message = "Limite de emissões atingido. Tente novamente em " +
        response.headers.get("Retry-After") + " segundos.";
    } else if (typeof data.detail === "string") {
      message = data.detail;
    } else if (response.status === 422) {
      message = "Confira o nome e os serviços selecionados.";
    }

    throw Object.assign(new Error(message), {
      status: response.status,
      conflict: response.headers.get("X-Checkout-Conflict")
    });
  }

  if (!data?.id || !Number.isSafeInteger(data.total_cents) ||
      !["PENDING", "PAID", "REJECTED"].includes(data.status)) {
    throw new Error("Resposta incompleta.");
  }
  return data;
}

function paymentLine(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  paymentResult.append(element);
  return element;
}

function addCopyButton(code) {
  if (!code) {
    paymentLine("p", "O código para copiar não está disponível neste atendimento. Use o QR Code.");
    return;
  }
  const copy = paymentLine("button", "Copiar código Pix");
  copy.type = "button";
  const manual = document.createElement("textarea");
  manual.readOnly = true;
  manual.rows = 3;
  manual.hidden = true;
  manual.setAttribute("aria-label", "Código Pix para copiar manualmente");
  manual.value = code;
  const help = paymentLine("p", copyInstruction);
  paymentResult.append(manual);
  let reset;
  copy.addEventListener("click", async () => {
    clearTimeout(reset);
    try {
      await navigator.clipboard.writeText(code);
      manual.hidden = true;
      help.textContent = copyInstruction;
      copy.textContent = "Código Pix copiado!";
      reset = setTimeout(() => { copy.textContent = "Copiar código Pix"; }, 2500);
    } catch {
      copy.textContent = "Copiar código Pix";
      help.textContent = "Selecione e copie o código abaixo. Depois, abra o aplicativo do seu banco para pagar.";
      manual.hidden = false;
      manual.focus();
      manual.select();
    }
  });
}

function showPaymentResult(order) {
  paymentResult.replaceChildren();
  paymentResult.hidden = false;
  generateButton.hidden = true;
  newCheckout.hidden = false;
  footer.classList.add("has-payment");
  const title = paymentLine("h3", "Atendimento #" + order.id);
  title.tabIndex = -1;
  paymentLine("strong", "Total: " + formatMoney(order.total_cents));
  if (order.status === "PAID") {
    paymentLine("p", "Pagamento já confirmado. Não pague novamente.");
  } else if (order.status === "REJECTED") {
    paymentLine("p", "Atendimento recusado. Não pague este Pix. Consulte o barbeiro.");
  } else {
    paymentLine("p", "Aguardando confirmação do pagamento");
    const image = document.createElement("img");
    image.alt = "QR Code Pix do atendimento " + order.id;
    image.onerror = () => {
      if (!image.isConnected) return;
      image.remove();
      if (!order.pix_copy_paste) {
        paymentLine("p", "Não foi possível exibir o QR Code. Recupere o atendimento.");
        generateButton.hidden = false;
        generateButton.textContent = "Recuperar atendimento";
      }
    };
    image.src = order.pix_qr_data_url;
    paymentResult.append(image);
    addCopyButton(order.pix_copy_paste);
    paymentLine("p", "Confira o recebedor e o valor no aplicativo do banco antes de pagar.");
  }
  title.focus({preventScroll: true});
  paymentResult.scrollIntoView({block: "start"});
}

async function handlePayment() {
  if (submitting || generateButton.hidden || !services.length) return;
  const customerName = customerInput.value.trim();
  if (customerName.length < 2) {
    alert("Informe o nome do cliente.");
    customerInput.focus();
    return;
  }
  if (!selectedServices.length) {
    alert("Selecione pelo menos um serviço.");
    return;
  }
  submitting = true;
  generateButton.disabled = true;
  customerInput.disabled = true;
  cartItems.inert = true;
  clearPaymentResult();
  try {
    const order = await registerOrder(customerName, [...selectedServices]);
    remember({...checkout, state: "issued"});
    showPaymentResult(order);
  } catch (error) {
    if (error.status && error.status < 500) remember({...checkout, state: "retry"});
    if (error.status === 409 && !error.conflict) {
      if (await loadCatalog()) {
        paymentResult.textContent = "Os preços mudaram. Confira o total de " +
          formatMoney(calculateCartTotal()) + " e clique novamente para confirmar.";
      }
    } else {
      paymentResult.textContent = canRecover() ?
        "A cobrança pode já ter sido criada. Recupere o atendimento antes de tentar uma nova cobrança." :
        error.message;
    }
    paymentResult.hidden = !paymentResult.textContent;
    paymentResult.scrollIntoView({block: "nearest"});
  } finally {
    submitting = false;
    customerInput.disabled = false;
    cartItems.inert = false;
    cartItems.querySelectorAll("input").forEach(input => { input.disabled = false; });
    generateButton.disabled = !services.length;
    if (!generateButton.hidden) updateGenerateLabel();
  }
}

newCheckout.addEventListener("click", () => {
  remember(null);
  customerInput.value = "";
  clearPaymentResult();
  customerInput.focus();
});
customerInput.addEventListener("input", clearPaymentResult);
generateButton.addEventListener("click", handlePayment);
