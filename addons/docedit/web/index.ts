// The Document editor add-on in the browser
import { register } from "@core/addons";
import { actions, drawerButton, viewEdit } from "./docedit";

register({
  id: "docedit",
  roles: { viewer: ["edit"], editor: ["edit"] },
  pages: { edit: viewEdit },
  actions,
  drawer: drawerButton,
  icons: { pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>' },
});
