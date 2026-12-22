// The Taxes add-on in the browser
import { register } from "@core/addons";
import { go } from "@core/router";
import { viewTaxes } from "./taxes";

register({
  id: "taxes",
  nav: [["taxes", "Taxes", "taxes"]],
  roles: { viewer: ["taxes"], editor: ["taxes"] },
  pages: { taxes: viewTaxes },
  change: { taxYear: el => go("taxes", { year: el.value }) },
});
