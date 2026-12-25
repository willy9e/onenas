// The Shipping add-on in the browser (the owner's)
import { register } from "@core/addons";
import { actions, change, shippingHome, viewShipping } from "./shipping";

register({
  id: "shipping",
  nav: [["shipping", "Shipping", "truck"]],
  icons: { truck: '<path d="M1 4h13v12H1zM14 9h4l4 4v3h-8z"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="18" r="2"/>' },
  pages: { shipping: viewShipping },
  actions,
  change,
  home: shippingHome,
});
