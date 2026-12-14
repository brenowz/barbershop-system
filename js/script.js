"use strict";

// ==================================================
// 1. CATÁLOGO DE SERVIÇOS
// ==================================================

const CATEGORY_IDS = {
  cortes: ["corte-maquina", "corte-tesoura", "corte-tesoura-maquina"],
  barba: ["barba", "cavanhaque", "sobrancelha", "pezinho"],
  coloracao: ["pigmentacao", "luzes", "nevou"],
  combos: ["corte-sobrancelha", "corte-pigmentacao"]
};

let services = [];
let catalogNotice = "Carregando preços…";
let submitting = false;

async function loadCatalog() {
  services = [];
  catalogNotice = "Carregando preços…";
  refreshCatalogView();
  try {
    const response = await fetch("/api/catalog", {
      cache: "no-store",
      signal: AbortSignal.timeout(10000)
    });
    if (!response.ok) throw new Error();
    const catalog = await response.json();
    const byId = new Map(catalog.map(item => [item.id, item]));
    const items = Object.entries(CATEGORY_IDS).flatMap(([category, ids]) =>
      ids.map(id => {
        const item = byId.get(id);
        if (!item || item.variable !== false || !item.name ||
            !Number.isSafeInteger(item.price_cents) || item.price_cents <= 0) {
          throw new Error();
        }
        return {...item, category};
      })
    );
    if (items.length !== catalog.length) throw new Error();
    services = items;
    if (!submitting) selectedServices = loadCart();
    catalogNotice = "";
  } catch {
    catalogNotice = "Preços indisponíveis. Atualize a página para tentar novamente.";
  }
  refreshCatalogView();
  return services.length > 0;
}

function refreshCatalogView() {
  const active = document.querySelector(".category-button.active");
  renderServices(active?.dataset.category);
  renderCart();
  document.querySelector("#cart-notice").textContent =
    catalogNotice || "Confira os serviços e o total antes de registrar.";
  document.querySelector("#btn-generate-pix").disabled = submitting || !services.length;
}

const CATEGORY_LABELS = {
  cortes: "Cortes",
  barba: "Barba & Acabamentos",
  coloracao: "Coloração",
  combos: "Combos"
};

const CATEGORY_IMAGES = {
  cortes: "imgs/servicos/servicos-1.webp",
  barba: "imgs/servicos/servicos-2.webp",
  coloracao: "imgs/servicos/servicos-3.webp",
  combos: "imgs/servicos/servicos-4.webp"
};

// Arquivos 01, 04 e 13 não aparecem no portfólio.
const PORTFOLIO_NUMBERS = [
  2, 3, 5, 6, 7, 8, 9, 10, 11, 12
];

const CART_STORAGE_KEY =
  "mauro-cortes-selected-services";

const moneyFormatter = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL"
});


// ==================================================
// 2. FUNÇÕES AUXILIARES
// ==================================================

function formatMoney(value) {
  return moneyFormatter.format(value / 100);
}

function getServiceById(serviceId) {
  return services.find(service => service.id === serviceId);
}

// ==================================================
// 3. ARMAZENAMENTO DO CARRINHO
// ==================================================

function loadCart() {
  try {
    const saved = JSON.parse(
      localStorage.getItem(CART_STORAGE_KEY) || "[]"
    );

    if (!Array.isArray(saved)) {
      return [];
    }

    // Remove IDs repetidos e serviços inexistentes.
    return [...new Set(saved)].filter(
      id => typeof id === "string" && getServiceById(id)
    );

  } catch (error) {
    console.warn(
      "Não foi possível recuperar o carrinho:",
      error
    );

    return [];
  }
}

let selectedServices = [];

function saveCart() {
  try {
    localStorage.setItem(
      CART_STORAGE_KEY,
      JSON.stringify(selectedServices)
    );

    return true;

  } catch (error) {
    console.warn(
      "Não foi possível salvar o carrinho:",
      error
    );

    return false;
  }
}


// ==================================================
// 4. CATÁLOGO VISUAL
// ==================================================

function renderServices(category = "cortes") {
  const container = document.querySelector("#service-list");
  const categoryImage = document.querySelector("#category-image");

  if (!container) {
    return;
  }

  const groupServices = services.filter(
    service => service.category === category
  );

  container.textContent = catalogNotice;

  groupServices.forEach(service => {
    const item = document.createElement("div");
    item.className = "service-item";

    const information = document.createElement("div");
    information.className = "service-info";

    const name = document.createElement("h3");
    name.className = "service-name";
    name.textContent = service.name;

    const price = document.createElement("p");
    price.className = "service-price";

    price.textContent = formatMoney(service.price_cents);

    information.appendChild(name);
    item.append(information, price);
    container.appendChild(item);
  });

  // Troca a foto da categoria.
  if (categoryImage && CATEGORY_IMAGES[category]) {
    categoryImage.src = CATEGORY_IMAGES[category];
    categoryImage.alt =
      `Exemplo de trabalho da categoria ${CATEGORY_LABELS[category]}`;
  }

  // Atualiza o botão ativo.
  document.querySelectorAll(".category-button").forEach(
    button => {
      const active = button.dataset.category === category;

      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    }
  );
}

function initializeCategories() {
  const buttons = document.querySelectorAll(
    ".category-button"
  );

  buttons.forEach(button => {
    button.addEventListener("click", () => {
      const category = button.dataset.category;

      if (CATEGORY_LABELS[category]) {
        renderServices(category);
      }
    });
  });
}


// ==================================================
// 5. CARRINHO: ESTADO E TOTAL
// ==================================================

function calculateCartTotal() {
  return selectedServices.reduce((total, serviceId) => {
    const service = getServiceById(serviceId);

    return total + (service ? service.price_cents : 0);
  }, 0);
}

function updateCartCounters() {
  const count = selectedServices.length;

  const counters = [
    "#header-cart-count",
    "#cart-count"
  ];

  counters.forEach(selector => {
    const element = document.querySelector(selector);

    if (element) {
      element.textContent = String(count);
    }
  });
}

function updateCartTotal() {
  const totalElement = document.querySelector("#cart-total");

  if (!totalElement) {
    return;
  }

  totalElement.textContent = services.length ? formatMoney(calculateCartTotal()) : "—";
}

function updateCartSummary() {
  updateCartCounters();
  updateCartTotal();
}

function toggleService(serviceId, isSelected) {
  if (!getServiceById(serviceId)) {
    return;
  }

  if (isSelected) {
    if (!selectedServices.includes(serviceId)) {
      selectedServices.push(serviceId);
    }
  } else {
    selectedServices = selectedServices.filter(
      id => id !== serviceId
    );
  }

  clearPaymentResult();
  saveCart();
  updateCartSummary();
}


// ==================================================
// 6. RENDERIZAÇÃO DO CARRINHO
// ==================================================

function renderCart() {
  const container = document.querySelector("#cart-items");

  if (!container) {
    return;
  }

  container.replaceChildren();

  if (!services.length) {
    updateCartSummary();
    return;
  }

  Object.entries(CATEGORY_LABELS).forEach(
    ([categoryId, categoryName]) => {

      const group = document.createElement("fieldset");
      group.className = "cart-category";

      const legend = document.createElement("legend");
      legend.textContent = categoryName;

      group.appendChild(legend);

      const groupServices = services.filter(
        service => service.category === categoryId
      );

      groupServices.forEach(service => {
        const label = document.createElement("label");
        label.className = "cart-option";

        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.disabled = submitting;
        checkbox.value = service.id;
        checkbox.checked = selectedServices.includes(
          service.id
        );

        const name = document.createElement("span");
        name.className = "cart-option-name";
        name.textContent = service.name;

        const price = document.createElement("span");
        price.className = "cart-option-price";
        price.textContent = formatMoney(service.price_cents);

        checkbox.addEventListener("change", () => {
          toggleService(service.id, checkbox.checked);
        });

        label.append(checkbox, name, price);
        group.appendChild(label);
      });

      container.appendChild(group);
    }
  );

  updateCartSummary();
}


// ==================================================
// 7. ABERTURA E FECHAMENTO DO CARRINHO
// ==================================================

let cartTrigger = null;

function isCartOpen() {
  const overlay = document.querySelector("#cart-overlay");

  return Boolean(overlay && !overlay.hidden);
}

function openCart(event) {
  const overlay = document.querySelector("#cart-overlay");
  const dialog = document.querySelector("#cart-dialog");

  if (!overlay || !dialog) {
    return;
  }

  if (isCartOpen()) {
    return;
  }

  // Guarda o botão para devolver o foco ao fechar.
  cartTrigger = event?.currentTarget || document.activeElement;

  renderCart();

  overlay.hidden = false;
  document.body.classList.add("cart-open");

  dialog.focus();
}

function closeCart() {
  const overlay = document.querySelector("#cart-overlay");

  if (!isCartOpen() || !overlay) {
    return;
  }

  overlay.hidden = true;
  document.body.classList.remove("cart-open");

  if (
    cartTrigger &&
    typeof cartTrigger.focus === "function"
  ) {
    cartTrigger.focus();
  }

  cartTrigger = null;
}

function handleCartKeyboard(event) {
  if (!isCartOpen()) {
    return;
  }

  if (event.key === "Escape") {
    event.preventDefault();
    closeCart();
    return;
  }

  // Impede que o Tab saia da janela aberta.
  if (event.key !== "Tab") {
    return;
  }

  const dialog = document.querySelector("#cart-dialog");

  if (!dialog) {
    return;
  }

  const focusableElements = [
    ...dialog.querySelectorAll(
      'button:not([disabled]), ' +
      'input:not([disabled]), ' +
      'textarea:not([disabled]), ' +
      'a[href], ' +
      'select:not([disabled]), ' +
      '[tabindex]:not([tabindex="-1"])'
    )
  ].filter(element => element.getClientRects().length > 0);

  if (!focusableElements.length) {
    event.preventDefault();
    dialog.focus();
    return;
  }

  const first = focusableElements[0];
  const last = focusableElements[focusableElements.length - 1];
  const active = document.activeElement;

  if (event.shiftKey && active === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && active === last) {
    event.preventDefault();
    first.focus();
  } else if (!focusableElements.includes(active)) {
    event.preventDefault();
    (event.shiftKey ? last : first).focus();
  }
}

function initializeCart() {
  for (const selector of ["#header-cart", "#cart-fab", "#services-cart-button"]) {
    document.querySelector(selector)?.addEventListener("click", openCart);
  }
  document.querySelector("#close-cart")?.addEventListener("click", closeCart);

  const overlay = document.querySelector("#cart-overlay");

  if (overlay) {
    overlay.addEventListener("click", event => {
      if (event.target === overlay) {
        closeCart();
      }
    });
  }

  document.addEventListener("keydown", handleCartKeyboard);
}


// ==================================================
// 8. PORTFÓLIO
// ==================================================

function renderPortfolio() {
  const track = document.querySelector("#portfolio-carousel");

  if (!track) {
    return;
  }

  track.replaceChildren();

  PORTFOLIO_NUMBERS.forEach((number, index) => {
    const slide = document.createElement("figure");
    slide.className = "carousel-slide";

    const image = document.createElement("img");
    image.src =
      `imgs/carrossel/carrossel-${number}.webp`;

    image.alt =
      `Fotografia ${index + 1} do portfólio Mauro Cortes`;

    image.width = 960;
    image.height = 1280;
    image.loading = "lazy";
    image.decoding = "async";
    image.draggable = false;

    const caption = document.createElement("figcaption");

    const captionText = document.createElement("span");
    captionText.textContent = "Mauro Cortes";

    const captionNumber = document.createElement("span");
    captionNumber.textContent = String(index + 1).padStart(
      2,
      "0"
    );

    caption.append(captionText, captionNumber);
    slide.append(image, caption);
    track.appendChild(slide);
  });

  const total = document.querySelector("#carousel-total");

  if (total) {
    total.textContent = String(
      PORTFOLIO_NUMBERS.length
    ).padStart(2, "0");
  }
}


// ==================================================
// 9. CONTROLES DO CARROSSEL
// ==================================================

function initializeCarousel() {
  const track = document.querySelector("#portfolio-carousel");

  if (!track) {
    return;
  }

  const previousButton = document.querySelector("#carousel-prev");

  const nextButton = document.querySelector("#carousel-next");

  const currentElement = document.querySelector("#carousel-current");

  const slides = [
    ...track.querySelectorAll(".carousel-slide")
  ];

  if (slides.length === 0) {
    return;
  }

  function maxScroll() {
    return Math.max(
      0,
      track.scrollWidth - track.clientWidth
    );
  }

  function slidePosition(slide) {
    return slide.offsetLeft - slides[0].offsetLeft;
  }

  function currentIndex() {
    const currentPosition = track.scrollLeft;
    let closest = 0;
    let smallestDistance = Infinity;

    slides.forEach((slide, index) => {
      const position = Math.min(
        slidePosition(slide),
        maxScroll()
      );

      const distance = Math.abs(
        position - currentPosition
      );

      if (distance < smallestDistance) {
        smallestDistance = distance;
        closest = index;
      }
    });

    return closest;
  }

  function updateControls() {
    const index = currentIndex();

    if (currentElement) {
      currentElement.textContent = String(
        index + 1
      ).padStart(2, "0");
    }

    if (previousButton) {
      previousButton.disabled = track.scrollLeft <= 2;
    }

    if (nextButton) {
      nextButton.disabled =
        track.scrollLeft >= maxScroll() - 2;
    }
  }

  function moveCarousel(direction) {
    const index = currentIndex();
    const targetIndex = Math.max(
      0,
      Math.min(index + direction, slides.length - 1)
    );

    let targetPosition = Math.min(
      slidePosition(slides[targetIndex]),
      maxScroll()
    );

    // Caso as últimas fotos já estejam visíveis,
    // a seta ainda deve chegar até o final da faixa.
    if (
      direction > 0 &&
      targetPosition <= track.scrollLeft + 2
    ) {
      targetPosition = Math.min(
        track.scrollLeft +
          slides[0].getBoundingClientRect().width + 14,
        maxScroll()
      );
    }

    track.scrollTo({
      left: targetPosition,
      behavior: window.matchMedia(
        "(prefers-reduced-motion: reduce)"
      ).matches ? "instant" : "smooth"
    });
  }

  if (previousButton) {
    previousButton.addEventListener("click", () => {
      moveCarousel(-1);
    });
  }

  if (nextButton) {
    nextButton.addEventListener("click", () => {
      moveCarousel(1);
    });
  }

  track.addEventListener(
    "scroll",
    updateControls,
    { passive: true }
  );

  window.addEventListener("resize", updateControls);

  // Permite navegar pelas setas do teclado.
  track.addEventListener("keydown", event => {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      moveCarousel(1);
    }

    if (event.key === "ArrowLeft") {
      event.preventDefault();
      moveCarousel(-1);
    }
  });

  updateControls();
}


// ==================================================
// 10. INICIALIZAÇÃO DO SITE
// ==================================================

document.addEventListener("DOMContentLoaded", () => {
  initializeCategories();
  initializeCart();
  // loadCatalog já renderiza catálogo e carrinho antes e depois da requisição.
  loadCatalog().then(loaded => {
    if (loaded) restoreCheckout();
  });
  renderPortfolio();
  initializeCarousel();
});
