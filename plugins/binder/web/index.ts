// The Emergency binder add-on in the browser (the owner's only)
import { register } from "@core/extras";
import { actions, viewBinder } from "./binder";

register({
  id: "binder",
  nav: [["binder", "Emergency binder", "shield"]],
  pages: { binder: viewBinder },
  actions,
});
