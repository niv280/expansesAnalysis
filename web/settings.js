// Settings for the browser version (GitHub Pages). Nothing here is secret: the
// client id only identifies the app registration, it grants nothing by itself.
window.FINANCE_SETTINGS = {
  // "Application (client) ID" of the Microsoft Entra app registration (see web/README.md).
  clientId: "e417de8d-80d1-4296-88f4-2921e70c4dea",
  // Only personal Microsoft accounts may sign in.
  authority: "https://login.microsoftonline.com/consumers",
  // What the page may touch in OneDrive:
  //   "Files.ReadWrite"            the whole OneDrive; dataFolder is a path from its top
  //   "Files.ReadWrite.AppFolder"  one folder only, Apps/<app registration name>/;
  //                                dataFolder is a path inside that folder
  scopes: ["Files.ReadWrite", "offline_access"],
  // Folder with the dashboard's files.
  dataFolder: "niv/Finance/FinanceDashboard/data",
};
