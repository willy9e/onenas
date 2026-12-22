// The Travel add-on in the browser
import { register } from "@core/extras";
import { actions, change, viewTrips } from "./travel";

register({
  id: "travel",
  nav: [["trips", "Travel", "plane"]],
  roles: { viewer: ["trips"], editor: ["trips"] },
  pages: { trips: viewTrips },
  actions,
  change,
  icons: { plane: '<path d="M10.5 3.5c0-.8.7-1.5 1.5-1.5s1.5.7 1.5 1.5V9l7.5 4.5V16l-7.5-2.3V18l2 1.5V21L12 20l-3.5 1v-1.5l2-1.5v-4.3L3 16v-2.5L10.5 9z"/>' },
});
