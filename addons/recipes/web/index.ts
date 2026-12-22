// The Recipes add-on in the browser
import { register } from "@core/addons";
import { actions, change, viewRecipes } from "./recipes";

register({
  id: "recipes",
  nav: [["recipes", "Recipes", "chef"]],
  roles: { viewer: ["recipes"], editor: ["recipes"] },
  pages: { recipes: viewRecipes },
  actions,
  change,
});
