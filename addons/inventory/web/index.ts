// The Household add-on (inventory and upkeep) in the browser
import { register } from "@core/addons";
import { actions, drawerButton, viewInventory } from "./inventory";
import { actions as upkeepActions, viewUpkeep } from "./upkeep";

register({
  id: "inventory",
  nav: [["inventory", "Household", "house"]],
  roles: { viewer: ["inventory", "upkeep"], editor: ["inventory", "upkeep"] },
  pages: { inventory: viewInventory, upkeep: viewUpkeep },
  actions: { ...actions, ...upkeepActions },
  drawer: drawerButton,
});
