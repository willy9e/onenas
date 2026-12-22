// The Subscriptions add-on in the browser (the owner's: it reads money)
import { register } from "@core/extras";
import { actions, change, subscriptionsHome, viewSubscriptions } from "./subscriptions";

register({
  id: "subscriptions",
  nav: [["subscriptions", "Subscriptions", "repeat"]],
  pages: { subscriptions: viewSubscriptions },
  actions,
  change,
  home: subscriptionsHome,
});
