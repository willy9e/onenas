// The Home inventory extra in the browser
import { register } from "@core/extras";
import { actions, drawerButton, viewInventory } from "./inventory";

register({
  id: "inventory",
  nav: [["inventory", "Inventory", "box"]],
  roles: { viewer: ["inventory"], editor: ["inventory"] },
  pages: { inventory: viewInventory },
  actions,
  drawer: drawerButton,
});
