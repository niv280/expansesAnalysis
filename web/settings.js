// Settings for the browser version (GitHub Pages). Nothing here is secret: the
// client id only identifies the app registration, it grants nothing by itself.
window.FINANCE_SETTINGS = {
  // "Application (client) ID" of the Microsoft Entra app registration (see web/README.md).
  clientId: "e417de8d-80d1-4296-88f4-2921e70c4dea",
  // Only personal Microsoft accounts may sign in.
  authority: "https://login.microsoftonline.com/consumers",
  // The page may touch one OneDrive folder only: Apps/<app registration name>/.
  scopes: ["Files.ReadWrite.AppFolder", "offline_access"],
  // Folder with the dashboard's files, inside that app folder.
  dataFolder: "data",
};
