"""Remote access: OneNAS away from home, by Tailscale, Cloudflare Tunnel or Pangolin. Each runs in a container of its own (compose.<name>.json) that's there only while it's turned on."""
from onenas.addons import Addon

from . import remote

ADDON = Addon(
    id="remote",
    routers=[remote.router],
    activity=[("POST", r"/api/remote/([a-z]+)/on$", "settings", "Turned on remote access ({})"),
              ("POST", r"/api/remote/([a-z]+)/off$", "settings", "Turned off remote access ({})"),
              ("POST", r"/api/remote/tailscale/name$", "settings", "Changed OneNAS's name on Tailscale"),
              ("POST", r"/api/remote/links$", "settings", "Changed the address OneNAS uses in links")],
    hooks={"removed": remote.removed, "worker": remote.worker, "coming_up": remote.coming_up, "proxies": remote.proxies},
    checks={"remote": ("Remote access", "link", remote.check)},
    services=remote.turned_on,
)
