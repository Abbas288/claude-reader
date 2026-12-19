chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => chrome.contextMenus.create({
    id: "read-selection", title: "Read selection", contexts: ["selection"]
  }));
});
chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "read-selection" || !info.selectionText?.trim()) return;
  try {
    if (info.selectionText.length > 200000) throw Error("Select up to 200,000 characters at a time.");
    const { sofie } = await chrome.storage.local.get("sofie");
    const response = await chrome.runtime.sendNativeMessage("se.upplasning.markering", {
      text: info.selectionText, title: (tab?.title || "Web page").slice(0, 100),
      sofie: sofie === true
    });
    if (!response?.ok) throw Error("The widget could not receive the selection.");
    await chrome.action.setBadgeText({text: ""});
    await chrome.action.setTitle({title: chrome.runtime.getManifest().action.default_title});
  } catch (error) {
    await chrome.action.setBadgeText({text: "!"});
    await chrome.action.setTitle({title: chrome.runtime.getManifest().name + " – " + error.message});
  }
});
