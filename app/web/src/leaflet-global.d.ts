/// <reference types="leaflet.markercluster" />
// Leaflet isn't bundled: loadMapLib() (photos.ts) loads it from /static/vendor/leaflet when the map opens,
// and it puts itself on window.L. Only touch L after that has resolved.
import type * as Leaflet from "leaflet";

declare global {
  const L: typeof Leaflet;
  interface Window { L?: typeof Leaflet }
}
export {};
