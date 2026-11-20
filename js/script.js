
"use strict";

/* =========================
   Configuration
========================= */

const SERVICES = {
  cortes: {
    label: "Cortes",
    image: "imgs/servicos/servicos-1.webp",
    imageAlt: "Exemplo de corte realizado na Mauro Cortes",

    items: [
      {
        id: "corte-maquina",
        name: "Corte Máquina",
        price: 25
      },
      {
        id: "corte-tesoura",
        name: "Corte Tesoura",
        price: 35
      },
      {
        id: "corte-tesoura-maquina",
        name: "Corte Tesoura + Máquina",
        price: 30,
        from: true
      }
    ]
  },

  barba: {
    label: "Barba & Acabamentos",
    image: "imgs/servicos/servicos-2.webp",
    imageAlt: "Serviço de barba e acabamento",

    items: [
      {
        id: "barba",
        name: "Barba",
        price: 12,
        from: true
      },
      {
        id: "sobrancelha",
        name: "Sobrancelha",
        price: 8
      },
      {
        id: "pezinho",
        name: "Pezinho",
        price: 7
      }
    ]
  },

  coloracao: {
    label: "Coloração",
    image: "imgs/servicos/servicos-3.webp",
    imageAlt: "Exemplo de coloração realizada na barbearia",

    items: [
      {
        id: "pigmentacao",
        name: "Pigmentação",
        price: 15
      },
      {
        id: "luzes",
        name: "Luzes",
        price: 75,
        from: true
      },
      {
        id: "nevou",
        name: "Nevou",
        price: 85,
        from: true
      }
    ]
  },

  combos: {
    label: "Combos",
    image: "imgs/servicos/servicos-4.webp",
    imageAlt: "Exemplo de trabalho da Mauro Cortes",

    items: [
      {
        id: "corte-sobrancelha",
        name: "Corte + Sobrancelha",
        price: 30,
        from: true
      },
      {
        id: "corte-pigmentacao",
        name: "Corte + Pigmentação",
        price: 37,
        from: true
      }
    ]
  }
};

const PORTFOLIO_IMAGES = Array.from(
  { length: 13 },
  (_, index) => ({
    id: index + 1,
    src: `imgs/carrossel/carrossel-${index + 1}.webp`,
    alt: `Trabalho ${index + 1} realizado na barbearia Mauro Cortes`
  })
);

const STORAGE_KEY = "mauro-cortes-selected-services";

const currencyFormatter = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL"
});

const reducedMotion = window.matchMedia(
  "(prefers-reduced-motion: reduce)"
);

const allServices = Object.values(SERVICES)
  .flatMap(category => category.items);

const serviceMap = new Map(
  allServices.map(service => [service.id, service])
);

/* =========================
   State
========================= */

let selectedServices = loadSelection();
let activeCategory = "cortes";
let lastFocusedElement = null;
let currentPortfolioIndex = 0;

/* =========================
   Helpers
========================= */

function getElement(selector) {
  return document.querySelector(selector);
}

function formatCurrency(value) {
  return currencyFormatter.format(value);
}

function formatIndex(value) {
  return String(value).padStart(2, "0");
}

function loadSelection() {
  try {
    const saved = JSON.parse(
      localStorage.getItem(STORAGE_KEY) || "[]"
    );

    if (!Array.isArray(saved)) {
      return [];
    }

    return [...new Set(
      saved.filter(id => serviceMap.has(id))
    )];
  } catch (error) {
    console.warn("Could not load the saved selection.", error);
    return [];
  }
}

function saveSelection() {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify(selectedServices)
    );
  } catch (error) {
    console.warn("Could not save the selection.", error);
  }
}

/* =========================
   Services
========================= */

function renderServices(categoryId) {
  const category = SERVICES[categoryId];

  if (!category) {
    return;
  }

  activeCategory = categoryId;

  const serviceList = getElement("#service-list");
  const categoryImage = getElement("#category-image");

  serviceList.replaceChildren();

  categoryImage.src = category.image;
  categoryImage.alt = category.imageAlt;

  category.items.forEach(service => {
    const item = document.createElement("article");
    item.className = "service-item";

    const name = document.createElement("h3");
    name.className = "service-name";
    name.textContent = service.name;

    const price = document.createElement("p");
    price.className = "service-price";

    if (service.from) {
      const prefix = document.createElement("small");
      prefix.textContent = "A partir de";
      price.append(prefix);
    }

    const amount = document.createElement("span");
    amount.textContent = formatCurrency(service.price);

    price.append(amount);
    item.append(name, price);
    serviceList.append(item);
  });
}

function changeCategory(categoryId) {
  if (!SERVICES[categoryId]) {
    return;
  }

  document.querySelectorAll(".category-button")
    .forEach(button => {
      const isActive = button.dataset.category === categoryId;

      button.classList.toggle("active", isActive);
      button.setAttribute("aria-pressed", String(isActive));
    });

  renderServices(categoryId);
}

function initServices() {
  document.querySelectorAll(".category-button")
    .forEach(button => {
      button.addEventListener("click", () => {
        changeCategory(button.dataset.category);
      });
    });

  renderServices(activeCategory);
}

/* =========================
   Portfolio carousel
========================= */

function renderPortfolio() {
  const track = getElement("#portfolio-carousel");

  track.replaceChildren();

  PORTFOLIO_IMAGES.forEach((image, index) => {
    const slide = document.createElement("figure");
    slide.className = "carousel-slide";
    slide.dataset.index = index;

    const photo = document.createElement("img");

    photo.src = image.src;
    photo.alt = image.alt;
    photo.width = 960;
    photo.height = 1280;
    photo.loading = "lazy";
    photo.decoding = "async";

    const caption = document.createElement("figcaption");

    const label = document.createElement("span");
    label.textContent = "Mauro Cortes";

    const number = document.createElement("span");
    number.textContent = formatIndex(image.id);

    caption.append(label, number);
    slide.append(photo, caption);
    track.append(slide);
  });

  getElement("#carousel-total").textContent =
    formatIndex(PORTFOLIO_IMAGES.length);
}

function getCarouselSlides() {
  return [
    ...document.querySelectorAll(".carousel-slide")
  ];
}

function getCarouselMaxScroll() {
  const track = getElement("#portfolio-carousel");

  return Math.max(0, track.scrollWidth - track.clientWidth);
}

// Determine the active slide from the current horizontal position.
function updateCarouselState() {
  const track = getElement("#portfolio-carousel");
  const slides = getCarouselSlides();

  if (!slides.length) {
    return;
  }

  let nearestIndex = 0;
  let nearestDistance = Infinity;

  slides.forEach((slide, index) => {
    const distance = Math.abs(
      slide.offsetLeft -
      slides[0].offsetLeft -
      track.scrollLeft
    );

    if (distance < nearestDistance) {
      nearestDistance = distance;
      nearestIndex = index;
    }
  });

  currentPortfolioIndex = nearestIndex;

  getElement("#carousel-current").textContent =
    formatIndex(nearestIndex + 1);

  getElement("#carousel-prev").disabled =
    track.scrollLeft <= 2;

  getElement("#carousel-next").disabled =
    track.scrollLeft >= getCarouselMaxScroll() - 2;
}

function scrollToSlide(index) {
  const track = getElement("#portfolio-carousel");
  const slides = getCarouselSlides();

  if (!slides.length) {
    return;
  }

  const safeIndex = Math.max(
    0,
    Math.min(index, slides.length - 1)
  );

  const target = slides[safeIndex];
  const first = slides[0];

  track.scrollTo({
    left: Math.min(
      target.offsetLeft - first.offsetLeft,
      getCarouselMaxScroll()
    ),
    behavior: reducedMotion.matches ? "instant" : "smooth"
  });
}

function moveCarousel(direction) {
  const track = getElement("#portfolio-carousel");
  const slides = getCarouselSlides();

  if (!slides.length) {
    return;
  }

  const currentLeft = track.scrollLeft;
  const firstLeft = slides[0].offsetLeft;

  const positions = slides.map(slide =>
    Math.min(
      slide.offsetLeft - firstLeft,
      getCarouselMaxScroll()
    )
  );

  let targetPosition;

  if (direction > 0) {
    targetPosition = positions.find(
      position => position > currentLeft + 2
    );

    if (targetPosition === undefined) {
      targetPosition = getCarouselMaxScroll();
    }
  } else {
    targetPosition = [...positions].reverse().find(
      position => position < currentLeft - 2
    );

    if (targetPosition === undefined) {
      targetPosition = 0;
    }
  }

  track.scrollTo({
    left: targetPosition,
    behavior: reducedMotion.matches ? "instant" : "smooth"
  });
}

function initPortfolio() {
  const track = getElement("#portfolio-carousel");
  const previousButton = getElement("#carousel-prev");
  const nextButton = getElement("#carousel-next");

  renderPortfolio();

  previousButton.addEventListener("click", () => {
    moveCarousel(-1);
  });

  nextButton.addEventListener("click", () => {
    moveCarousel(1);
  });

  // Native scrolling provides touch gestures without a dependency.
  let scrollFrame = null;

  track.addEventListener("scroll", () => {
    if (scrollFrame !== null) {
      cancelAnimationFrame(scrollFrame);
    }

    scrollFrame = requestAnimationFrame(() => {
      updateCarouselState();
      scrollFrame = null;
    });
  }, { passive: true });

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

  window.addEventListener("resize", updateCarouselState);

  updateCarouselState();
}

/* =========================
   Cart
========================= */

function calculateTotal() {
  // Prices shown here are estimates, not verified payment amounts.
  const totalInCents = selectedServices.reduce((total, id) => {
    const service = serviceMap.get(id);

    if (!service) {
      return total;
    }

    return total + Math.round(service.price * 100);
  }, 0);

  return totalInCents / 100;
}

function updateSelectedService(serviceId, isChecked) {
  if (!serviceMap.has(serviceId)) {
    return;
  }

  if (isChecked) {
    selectedServices = [
      ...new Set([...selectedServices, serviceId])
    ];
  } else {
    selectedServices = selectedServices.filter(
      id => id !== serviceId
    );
  }

  saveSelection();
  updateCartSummary();
}

function createCartOption(service) {
  const label = document.createElement("label");
  label.className = "cart-option";

  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.value = service.id;

  checkbox.checked = selectedServices.includes(service.id);

  const name = document.createElement("span");
  name.className = "cart-option-name";
  name.textContent = service.name;

  const price = document.createElement("span");
  price.className = "cart-option-price";

  price.textContent = (
    service.from ? "A partir de " : ""
  ) + formatCurrency(service.price);

  checkbox.addEventListener("change", () => {
    updateSelectedService(service.id, checkbox.checked);
  });

  label.append(checkbox, name, price);

  return label;
}

function renderCartOptions() {
  const container = getElement("#cart-items");

  container.replaceChildren();

  Object.values(SERVICES).forEach(category => {
    const fieldset = document.createElement("fieldset");
    fieldset.className = "cart-category";

    const legend = document.createElement("legend");
    legend.textContent = category.label;

    fieldset.append(legend);

    category.items.forEach(service => {
      fieldset.append(createCartOption(service));
    });

    container.append(fieldset);
  });
}

function updateCartSummary() {
  const count = selectedServices.length;

  getElement("#cart-count").textContent = count;
  getElement("#header-cart-count").textContent = count;

  getElement("#cart-total").textContent =
    formatCurrency(calculateTotal());
}

function getFocusableElements(dialog) {
  return [
    ...dialog.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  ].filter(element => element.getClientRects().length > 0);
}

function openCart() {
  const overlay = getElement("#cart-overlay");
  const dialog = getElement("#cart-dialog");

  lastFocusedElement = document.activeElement;

  overlay.hidden = false;
  document.body.classList.add("modal-open");

  dialog.focus();
}

function closeCart() {
  const overlay = getElement("#cart-overlay");

  overlay.hidden = true;
  document.body.classList.remove("modal-open");

  lastFocusedElement?.focus();
}

// Keep keyboard focus inside the modal while it is open.
function handleCartKeyboard(event) {
  const overlay = getElement("#cart-overlay");

  if (overlay.hidden) {
    return;
  }

  if (event.key === "Escape") {
    closeCart();
    return;
  }

  if (event.key !== "Tab") {
    return;
  }

  const dialog = getElement("#cart-dialog");
  const focusable = getFocusableElements(dialog);

  if (!focusable.length) {
    event.preventDefault();
    dialog.focus();
    return;
  }

  const first = focusable[0];
  const last = focusable[focusable.length - 1];

  if (
    event.shiftKey &&
    (document.activeElement === first ||
     document.activeElement === dialog)
  ) {
    event.preventDefault();
    last.focus();
  } else if (
    !event.shiftKey &&
    document.activeElement === last
  ) {
    event.preventDefault();
    first.focus();
  } else if (
    !dialog.contains(document.activeElement)
  ) {
    event.preventDefault();
    first.focus();
  }
}

function initCart() {
  const overlay = getElement("#cart-overlay");

  const openButtons = [
    getElement("#cart-fab"),
    getElement("#header-cart"),
    getElement("#services-cart-button")
  ];

  openButtons.forEach(button => {
    button.addEventListener("click", openCart);
  });

  getElement("#close-cart").addEventListener(
    "click",
    closeCart
  );

  overlay.addEventListener("click", event => {
    if (event.target === overlay) {
      closeCart();
    }
  });

  document.addEventListener("keydown", handleCartKeyboard);

  renderCartOptions();
  updateCartSummary();
}

/* =========================
   Initialization
========================= */

function init() {
  initServices();
  initPortfolio();
  initCart();

  // Pix is intentionally disabled until the backend is ready.
}

document.addEventListener("DOMContentLoaded", init);
