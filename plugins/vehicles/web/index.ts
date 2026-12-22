// The Vehicles add-on in the browser
import { register } from "@core/extras";
import { go } from "@core/router";
import { actions, vehiclesHome, viewVehicles } from "./vehicles";

register({
  id: "vehicles",
  nav: [["vehicles", "Vehicles", "car"]],
  roles: { viewer: ["vehicles"], editor: ["vehicles"] },
  pages: { vehicles: viewVehicles },
  actions,
  home: vehiclesHome,
  palette: [["Add a vehicle", "car", () => go("vehicles", { add: 1 })]],
});
