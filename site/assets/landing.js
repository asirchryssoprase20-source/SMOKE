(() => {
  "use strict";

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ------------------------------------------------------------- reveal on scroll
  const revealItems = [...document.querySelectorAll(".reveal")];
  if (reduceMotion || !("IntersectionObserver" in window)) {
    revealItems.forEach((el) => el.classList.add("is-visible"));
  } else {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        }
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.08 }
    );
    revealItems.forEach((el) => observer.observe(el));
  }

  // ---------------------------------------------------------------- screenshot tabs
  const tabs = [...document.querySelectorAll(".gallery-tab")];
  const panels = [...document.querySelectorAll(".gallery-panel")];

  function closeZoom() {
    panels.forEach((panel) => panel.classList.remove("is-zoomed"));
    document.body.style.overflow = "";
  }

  function activate(shot, focusTab = false) {
    closeZoom();
    for (const tab of tabs) {
      const selected = tab.dataset.shot === shot;
      tab.classList.toggle("is-active", selected);
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
      if (selected && focusTab) tab.focus();
    }
    for (const panel of panels) {
      const selected = panel.dataset.panel === shot;
      panel.classList.toggle("is-active", selected);
      if (selected) panel.removeAttribute("hidden");
      else panel.setAttribute("hidden", "");
    }
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activate(tab.dataset.shot));
    tab.addEventListener("keydown", (event) => {
      let next = null;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = tabs.length - 1;
      if (next !== null) {
        event.preventDefault();
        activate(tabs[next].dataset.shot, true);
      }
    });
  });

  // Click a screenshot to view it full-window; click again or press Escape to close.
  panels.forEach((panel) => {
    const img = panel.querySelector("img");
    if (!img) return;
    img.addEventListener("click", () => {
      const zoomed = panel.classList.toggle("is-zoomed");
      document.body.style.overflow = zoomed ? "hidden" : "";
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeZoom();
  });
})();
