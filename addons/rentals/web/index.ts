// The Rentals add-on in the browser: Properties and Bank pages, the Home card, and the Coming up links
import { register } from "@core/addons";
import { go, meRole } from "@core/router";
import { actions as bankActions, viewBank } from "./bank";
import { actions as propActions, propertiesHome, viewProperties } from "./properties";

register({
  id: "rentals",
  nav: [["properties", "Properties", "house"], ["bank", "Bank", "bank"]],
  roles: { viewer: ["properties"], editor: ["properties"] },      // Bank is the owner's
  pages: { properties: viewProperties, bank: viewBank },
  actions: { ...propActions, ...bankActions },
  change: { propYear: el => go("properties", el.value ? { year: el.value } : {}, el.dataset.id ?? "") },
  home: propertiesHome,
  palette: [["Add a property", "house", () => go("properties", { add: 1 }), () => meRole() === "owner"]],
});
