// The Resumes add-on in the browser (the owner's)
import { register } from "@core/extras";
import { actions, drawerButton, viewResumes } from "./resumes";

register({
  id: "resumes",
  nav: [["resumes", "Resumes", "briefcase"]],
  pages: { resumes: viewResumes },
  actions,
  drawer: drawerButton,
});
