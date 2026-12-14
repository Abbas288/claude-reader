chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => chrome.contextMenus.create({
    id: "las", title: "Läs markering", contexts: ["selection"]
  }));
});
chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "las" || !info.selectionText?.trim()) return;
  try {
    if (info.selectionText.length > 200000) throw Error("Välj högst 200 000 tecken åt gången.");
    const { sofie } = await chrome.storage.local.get("sofie");
    const svar = await chrome.runtime.sendNativeMessage("se.upplasning.markering", {
      text: info.selectionText, titel: (tab?.title || "Webbsida").slice(0, 100),
      sofie: sofie === true
    });
    if (!svar?.ok) throw Error("Widgeten kunde inte ta emot markeringen.");
    await chrome.action.setBadgeText({text: ""});
    await chrome.action.setTitle({title: "Läs markering – inställningar"});
  } catch (fel) {
    await chrome.action.setBadgeText({text: "!"});
    await chrome.action.setTitle({title: "Läs markering: " + fel.message});
  }
});
