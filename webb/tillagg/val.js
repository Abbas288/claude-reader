const ruta = document.querySelector("#sofie");
ruta.disabled = true;
chrome.storage.local.get("sofie").then(({sofie}) => {
  ruta.checked = sofie === true;
  ruta.disabled = false;
});
ruta.addEventListener("change", () => chrome.storage.local.set({sofie:ruta.checked}));
