// The Family & pets add-on in the browser (the owner's)
import { register } from "@core/addons";
import { actions, change, viewFamily } from "./family";

register({
  id: "family",
  nav: [["family", "Family & pets", "people"]],
  icons: { paw: '<circle cx="7" cy="9" r="1.8"/><circle cx="11" cy="5.5" r="1.8"/><circle cx="16" cy="6" r="1.8"/><circle cx="19" cy="10.5" r="1.8"/><path d="M12.5 11c-3 0-6 4.5-6 7a2.5 2.5 0 0 0 3 2.4c1-.2 2-.6 3-.6s2 .4 3 .6a2.5 2.5 0 0 0 3-2.4c0-2.5-3-7-6-7z"/>' },
  pages: { family: viewFamily },
  actions,
  change,
});
