// Kopieerknoppen en bevestigingen (geen inline scripts vanwege de Content-Security-Policy)
document.addEventListener("click", (e) => {
  const copy = e.target.closest("[data-copy]");
  if (copy) {
    const el = document.getElementById(copy.dataset.copy);
    navigator.clipboard.writeText(el.value).then(() => { copy.textContent = "Gekopieerd"; });
  }
  const confirmBtn = e.target.closest("[data-confirm]");
  if (confirmBtn && !window.confirm(confirmBtn.dataset.confirm)) e.preventDefault();
});
// Open de bevinding uit de URL (#c-1.2.3) na opslaan
if (location.hash.startsWith("#c-")) {
  const d = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (d) { d.open = true; d.scrollIntoView({ block: "center" }); }
}
