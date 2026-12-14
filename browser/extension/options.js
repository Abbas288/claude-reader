const checkbox = document.querySelector("#sofie");
checkbox.disabled = true;
chrome.storage.local.get("sofie").then(({sofie}) => {
  checkbox.checked = sofie === true;
  checkbox.disabled = false;
});
checkbox.addEventListener("change", () => chrome.storage.local.set({sofie:checkbox.checked}));
