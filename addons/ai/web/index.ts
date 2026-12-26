// The AI add-on in the browser: its page (the owner's). Ask's page is in the core's bundle and shows while this is added.
import { register } from "@core/addons";
import { actions, change, viewAI } from "./ai";

register({ id: "ai", nav: [["ai", "AI", "bulb"]], pages: { ai: viewAI }, actions, change });
