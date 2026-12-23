// The Remote access add-on in the browser (the owner's)
import { register } from "@core/addons";
import { actions, viewRemote } from "./remote";

register({
  id: "remote",
  nav: [["remote", "Remote access", "link"]],
  pages: { remote: viewRemote },
  actions,
});
