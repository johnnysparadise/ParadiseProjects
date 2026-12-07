/* PRESENTATION TIER: meaningful client-side behavior.
 * This script validates inputs BEFORE submitting, totals available/needed hours,
 * supports one-tap selections, and shows generation progress. Every business
 * rule is checked again by Flask. No localStorage, credentials, or external API
 * requests are used here. The server remains the source of truth.
 */
"use strict";

// 1. Availability selection and a live total of actual hours (not cell count).
const availabilityForm = document.querySelector("[data-availability-form]");
const availabilityBoxes = [...document.querySelectorAll('input[name="available"]')];
function updateAvailableHours() {
  const total = availabilityBoxes.filter(box => box.checked)
    .reduce((sum, box) => sum + Number(box.dataset.hours), 0);
  const display = document.getElementById("available-hours");
  if (display) display.textContent = String(total);
  return total;
}
availabilityBoxes.forEach(box => box.addEventListener("change", updateAvailableHours));
document.querySelectorAll("[data-toggle-day]").forEach(button => {
  button.addEventListener("click", () => {
    const boxes = availabilityBoxes.filter(box => box.dataset.day === button.dataset.toggleDay && !box.disabled);
    const select = boxes.some(box => !box.checked);
    boxes.forEach(box => { box.checked = select; });
    button.textContent = select ? "Clear day" : "Select day";
    updateAvailableHours();
  });
});
updateAvailableHours();

// 2. Required coverage is expressed in person-hours across all workstations.
const coverageBoxes = [...document.querySelectorAll('input[name="needed"]')];
function updateCoverageHours() {
  const display = document.getElementById("coverage-hours");
  if (display) display.textContent = String(coverageBoxes.filter(box => box.checked)
    .reduce((sum, box) => sum + Number(box.dataset.hours), 0));
}
coverageBoxes.forEach(box => box.addEventListener("change", updateCoverageHours));
document.querySelectorAll("[data-coverage-all], [data-coverage-day]").forEach(button => {
  button.addEventListener("click", () => {
    const all = button.hasAttribute("data-coverage-all");
    const select = (all ? button.dataset.coverageAll : button.dataset.select) === "true";
    coverageBoxes.filter(box => !box.disabled && (all || box.dataset.day === button.dataset.coverageDay))
      .forEach(box => { box.checked = select; });
    updateCoverageHours();
  });
});
updateCoverageHours();

function availabilityError(form) {
  if (form.dataset.readonly === "true") return "Availability is closed. Return to the semester overview.";
  const requested = Number(form.elements.requested_hours.value);
  if (!Number.isFinite(requested) || requested < 0 || requested > 20 || !Number.isInteger(requested * 2)) {
    return "Request 0–20 hours in half-hour increments.";
  }
  if (requested > updateAvailableHours()) return "Select at least as many available hours as you request.";
  const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"];
  for (let day = 0; day < 5; day += 1) {
    const boxes = availabilityBoxes.filter(box => box.checked && Number(box.dataset.day) === day && Number(box.dataset.slot) < 10)
      .sort((a, b) => Number(a.dataset.slot) - Number(b.dataset.slot));
    const blocks = [];
    boxes.forEach(box => {
      const last = blocks[blocks.length - 1];
      if (!last || Number(last[last.length - 1].dataset.slot) + 1 !== Number(box.dataset.slot)) blocks.push([box]);
      else last.push(box);
    });
    for (const block of blocks) {
      const hours = block.reduce((sum, box) => sum + Number(box.dataset.hours), 0);
      if (hours < (Number(block[0].dataset.slot) === 0 ? 1.5 : 2)) {
        return `${days[day]}: select at least 2 consecutive daytime hours, or 7:30–9 AM at opening.`;
      }
    }
  }
  return "";
}

// 3. Validate before sending the form. Plain HTML validation works without JS.
document.querySelectorAll("form").forEach(form => {
  if (form.hasAttribute("data-validate")) form.noValidate = true;
  form.addEventListener("submit", event => {
    const errorBox = form.querySelector("[data-form-error]");
    if (errorBox) errorBox.textContent = "";
    let message = "";
    if (form.hasAttribute("data-validate") && !form.checkValidity()) {
      message = "Check the highlighted fields and complete the required information.";
    } else if (form.hasAttribute("data-password-match") && form.elements.password.value !== form.elements.confirm_password.value) {
      message = "The passwords do not match.";
    } else if (form.hasAttribute("data-semester-form") && form.elements.start_date.value > form.elements.end_date.value) {
      message = "The semester end must be on or after the start.";
    } else if (form.hasAttribute("data-availability-form")) message = availabilityError(form);
    if (message) {
      event.preventDefault();
      if (errorBox) {
        errorBox.textContent = message;
        errorBox.scrollIntoView({ block: "center" });
      }
      form.reportValidity();
      return;
    }
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    if (form.dataset.submitting === "true") { event.preventDefault(); return; }
    form.dataset.submitting = "true";
    const button = form.querySelector('button[type="submit"]');
    if (button) {
      button.disabled = true;
      if (form.dataset.busy) button.textContent = form.dataset.busy;
    }
    const progress = form.querySelector("[data-busy-message]");
    if (progress && form.dataset.busy) progress.textContent = "Working on your schedule. This can take about 20 seconds…";
  });
});

// Re-enable controls after the browser restores a page from its back/forward cache.
window.addEventListener("pageshow", event => {
  if (event.persisted) window.location.reload();
});

// 4. Convenience actions. Clipboard failures have a usable manual fallback.
document.querySelectorAll("[data-copy]").forEach(button => {
  button.addEventListener("click", async () => {
    const message = button.parentElement.querySelector(".copy-message");
    try {
      await navigator.clipboard.writeText(button.dataset.copy);
      message.textContent = "Code copied.";
    } catch {
      message.textContent = "Select and copy the code shown above.";
    }
  });
});
document.querySelectorAll("[data-print]").forEach(button => button.addEventListener("click", () => window.print()));
