// The Family records add-on in the browser (the owner's)
import { register } from "@core/extras";
import { actions, change, viewFamily } from "./family";

register({
  id: "family",
  nav: [["family", "Family", "people"]],
  pages: { family: viewFamily },
  actions,
  change,
});
