// The Small business add-on in the browser (the owner's)
import { register } from "@core/extras";
import { actions, businessHome, change, drawerButton, viewBusiness } from "./business";

register({
  id: "business",
  nav: [["business", "Business", "briefcase"]],
  pages: { business: viewBusiness },
  actions,
  change,
  home: businessHome,
  drawer: drawerButton,
});
