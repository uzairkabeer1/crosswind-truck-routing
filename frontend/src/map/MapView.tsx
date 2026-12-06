import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";

import { shieldMarkup } from "../components/Shield";
import { escapeHtml, formatDateTime, isCompactLayout } from "../format";
import { RISK_COLORS, RISK_LABELS, RISK_TEXT_COLORS } from "../risk";
import { formatRate } from "../routeMath";
import type { Checkpoint, HeatmapLayer, LatLon, MapFocus, Plan, RouteOption } from "../types";
import { HeatmapRenderer } from "./heatmapRenderer";

export interface MapHandle {
  /** Shows a ring on one checkpoint of a route, or hides it with a null index. */
  probe: (routeId: string, index: number | null) => void;
}

interface Props {
  plan: Plan | null;
  originLabel: string;
  destinationLabel: string;
  selectedId: string | null;
  onSelect: (routeId: string) => void;
  hour: number;
  layer: HeatmapLayer;
  heatmapVisible: boolean;
  focus: MapFocus | null;
}

const INK = "#101614";
const SCROLLING_TOUCH = "(pointer: coarse) and (max-width: 900px)";
const MUTED = "#6f7975";

/** An image overlay whose element is a canvas, so heatmap frames are drawn in place. */
const CanvasOverlay = L.ImageOverlay.extend({
  _initImage(this: any) {
    const canvas = L.DomUtil.create("canvas", "leaflet-image-layer heatmap-canvas") as HTMLCanvasElement;
    if (this._zoomAnimated) L.DomUtil.addClass(canvas, "leaflet-zoom-animated");
    this._image = canvas;
  },
}) as unknown as new (url: string, bounds: L.LatLngBoundsExpression, options?: L.ImageOverlayOptions) => L.ImageOverlay;

interface RouteLayers {
  route: RouteOption;
  casing: L.Polyline;
  line: L.Polyline;
  detail: L.LayerGroup; // risk-coloured road and checkpoints, on the map only while selected
  label: L.Marker;
}

/** Everything drawn for one plan. Built once; selection and time only restyle or move layers. */
interface Scene {
  root: L.LayerGroup;
  routes: Map<string, RouteLayers>;
  truck: L.Marker;
  probe: L.CircleMarker;
  heat: L.ImageOverlay;
  renderer: HeatmapRenderer;
  bounds: L.LatLngBounds;
}

function shieldIcon(letter: string, selected: boolean): L.DivIcon {
  return L.divIcon({
    className: `map-shield${selected ? " is-selected" : ""}`,
    html: shieldMarkup(letter, selected),
    iconSize: [30, 31],
    iconAnchor: [15, 15],
  });
}

function pinIcon(kind: "origin" | "destination"): L.DivIcon {
  return L.divIcon({ className: `map-pin map-pin--${kind}`, iconSize: [16, 16], iconAnchor: [8, 8] });
}

function popupHtml(route: RouteOption, checkpoint: Checkpoint): string {
  const level = checkpoint.level;
  const rows = [
    ["Wind", `${Math.round(checkpoint.wind_mph)} mph`],
    ["Gusts", `${Math.round(checkpoint.gust_mph)} mph`],
    ["Rain", `${formatRate(checkpoint.rain_in_hr)} in/hr`],
    ["Snow", `${formatRate(checkpoint.snow_in_hr)} in/hr`],
    ["Temp", `${Math.round(checkpoint.temp_f)} °F`],
  ];
  const why =
    level > 0 && checkpoint.drivers.length
      ? `<p class="pop__why">Driven by ${checkpoint.drivers.join(" and ")}${
          checkpoint.load_adjusted ? ", raised by the load rule" : ""
        }</p>`
      : "";
  return (
    `<div class="pop"><p class="pop__head"><b>${escapeHtml(route.name)}, mile ${Math.round(checkpoint.mile)}</b>` +
    `<span style="background:${RISK_COLORS[level]};color:${RISK_TEXT_COLORS[level]}">${RISK_LABELS[level]}</span></p>` +
    `<p class="pop__eta">Truck here ${escapeHtml(formatDateTime(checkpoint.eta))}</p>` +
    `<dl>${rows.map(([name, value]) => `<div><dt>${name}</dt><dd>${value}</dd></div>`).join("")}</dl>${why}</div>`
  );
}

function fitPadding(): L.FitBoundsOptions {
  return isCompactLayout()
    ? { paddingTopLeft: [28, 28], paddingBottomRight: [28, 28] }
    : { paddingTopLeft: [56, 56], paddingBottomRight: [72, 190] };
}

export const MapView = forwardRef<MapHandle, Props>(function MapView(props, ref) {
  const { plan, originLabel, destinationLabel, selectedId, onSelect, hour, layer, heatmapVisible, focus } = props;
  const container = useRef<HTMLDivElement>(null);
  // On a touch screen a one-finger drag on the map would swallow page scrolling,
  // so the map stays still until the user asks to move it. Pinch zoom always works.
  // Only where the page itself scrolls: a touch screen in the single-column layout.
  const [touch, setTouch] = useState(() => window.matchMedia(SCROLLING_TOUCH).matches);
  useEffect(() => {
    const query = window.matchMedia(SCROLLING_TOUCH);
    const update = () => setTouch(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  const [movable, setMovable] = useState(false);
  const mapRef = useRef<L.Map | null>(null);
  const sceneRef = useRef<Scene | null>(null);
  const popupRef = useRef<L.Popup | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  useEffect(() => {
    const map = L.map(container.current!, {
      center: [39.5, -98.35],
      zoom: 4,
      minZoom: 3,
      preferCanvas: true,
      zoomControl: false,
      zoomSnap: 0.25,
    });
    L.control.zoom({ position: "topright" }).addTo(map);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      className: "basemap",
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    map.attributionControl.setPrefix(false);
    mapRef.current = map;
    popupRef.current = L.popup({ className: "pop-wrap", closeButton: false, offset: [0, -4], maxWidth: 260 });
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (movable || !touch) map.dragging.enable();
    else map.dragging.disable();
  }, [touch, movable]);

  // Build every layer for a new plan once.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !plan) return;

    const root = L.layerGroup().addTo(map);
    const routes = new Map<string, RouteLayers>();
    const bounds = L.latLngBounds([]);

    plan.routes.forEach((route, position) => {
      const select = () => onSelectRef.current(route.id);
      const casing = L.polyline(route.shape, { color: "#fff", weight: 7, opacity: 0.95, lineJoin: "round" });
      const line = L.polyline(route.shape, { color: MUTED, weight: 3, lineJoin: "round" });
      casing.on("click", select).addTo(root);
      line.on("click", select).addTo(root);
      bounds.extend(casing.getBounds());

      // One polyline per run of equal risk rather than one per checkpoint.
      const detail = L.layerGroup();
      const points = route.checkpoints;
      for (let start = 0; start < points.length; ) {
        let end = start;
        while (end + 1 < points.length && points[end + 1].level === points[start].level) end++;
        L.polyline(route.shape.slice(points[start].shape_start, points[end].shape_end + 1), {
          color: RISK_COLORS[points[start].level],
          weight: 6,
          lineCap: "butt",
          lineJoin: "round",
          interactive: false,
        }).addTo(detail);
        start = end + 1;
      }
      points.forEach((checkpoint) => {
        L.circleMarker(checkpoint.position, {
          radius: 4.5,
          color: INK,
          weight: 1.5,
          fillColor: RISK_COLORS[checkpoint.level],
          fillOpacity: 1,
        })
          .on("click", () => popupRef.current!.setLatLng(checkpoint.position).setContent(popupHtml(route, checkpoint)).openOn(map))
          .addTo(detail);
      });

      // Spread the shields out so routes that share a corridor keep separate labels.
      const anchor = route.shape[Math.floor(route.shape.length * (0.3 + 0.2 * position))] ?? route.shape[0];
      const label = L.marker(anchor, { icon: shieldIcon(route.id, false), keyboard: false }).on("click", select).addTo(root);
      routes.set(route.id, { route, casing, line, detail, label });
    });

    const first = plan.routes[0].shape;
    L.marker(first[0], { icon: pinIcon("origin"), interactive: true, keyboard: false })
      .bindTooltip(escapeHtml(originLabel), { direction: "top", offset: [0, -8] })
      .addTo(root);
    L.marker(first[first.length - 1], { icon: pinIcon("destination"), keyboard: false })
      .bindTooltip(escapeHtml(destinationLabel), { direction: "top", offset: [0, -8] })
      .addTo(root);

    const renderer = new HeatmapRenderer(plan.heatmap);
    const heat = new CanvasOverlay("", plan.heatmap.bounds, { interactive: false, pane: "tilePane", zIndex: 5 });
    const truck = L.marker(first[0], {
      icon: L.divIcon({ className: "map-truck", html: "<i></i>", iconSize: [22, 22], iconAnchor: [11, 11] }),
      interactive: false,
      keyboard: false,
      zIndexOffset: 900,
    });
    const probe = L.circleMarker(first[0], { radius: 10, color: INK, weight: 2.5, fillColor: "#fff", fillOpacity: 0.35, interactive: false });

    sceneRef.current = { root, routes, truck, probe, heat, renderer, bounds };
    map.fitBounds(bounds, { ...fitPadding(), animate: false });

    return () => {
      map.closePopup();
      root.remove();
      heat.remove();
      truck.remove();
      probe.remove();
      sceneRef.current = null;
    };
    // Labels only change together with the plan.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan]);

  // Selection restyles the existing layers; nothing is rebuilt.
  useEffect(() => {
    const scene = sceneRef.current;
    if (!scene) return;
    // Unselected routes first, so the selected one is restacked above all of them.
    const ordered = [...scene.routes.values()].sort(
      (a, b) => Number(a.route.id === selectedId) - Number(b.route.id === selectedId),
    );
    for (const layers of ordered) {
      const selected = layers.route.id === selectedId;
      layers.casing.setStyle({ weight: selected ? 11 : 7, color: selected ? INK : "#fff", opacity: selected ? 1 : 0.95 });
      layers.line.setStyle({ opacity: selected ? 0 : 1 });
      layers.label.setIcon(shieldIcon(layers.route.id, selected)).setZIndexOffset(selected ? 500 : 0);
      layers.casing.bringToFront();
      layers.line.bringToFront();
      if (selected) {
        layers.detail.addTo(scene.root);
        layers.detail.eachLayer((child) => (child as L.Path).bringToFront());
      } else {
        layers.detail.remove();
      }
    }
    mapRef.current?.closePopup();
    scene.probe.remove();
  }, [plan, selectedId]);

  // Heatmap frame.
  useEffect(() => {
    const scene = sceneRef.current;
    const map = mapRef.current;
    if (!scene || !map) return;
    if (!heatmapVisible) {
      scene.heat.remove();
      return;
    }
    if (!map.hasLayer(scene.heat)) scene.heat.addTo(map);
    const canvas = scene.heat.getElement() as unknown as HTMLCanvasElement | undefined;
    if (canvas) scene.renderer.draw(canvas, layer, hour);
  }, [plan, layer, hour, heatmapVisible]);

  // Truck position at the forecast hour.
  useEffect(() => {
    const scene = sceneRef.current;
    const map = mapRef.current;
    if (!scene || !map || !selectedId) return;
    const position = scene.routes.get(selectedId)?.route.hourly_positions[hour];
    if (position) scene.truck.setLatLng(position).addTo(map);
    else scene.truck.remove();
  }, [plan, selectedId, hour]);

  useEffect(() => {
    const scene = sceneRef.current;
    const map = mapRef.current;
    if (!scene || !map || !focus) return;
    const route = scene.routes.get(focus.routeId)?.route;
    const first = route?.checkpoints[focus.index];
    if (!route || !first) return;
    if (focus.endIndex !== undefined && focus.endIndex > focus.index) {
      const last = route.checkpoints[focus.endIndex];
      const stretch: LatLon[] = route.shape.slice(first.shape_start, last.shape_end + 1);
      map.fitBounds(L.latLngBounds(stretch), { ...fitPadding(), maxZoom: 11, duration: 0.25 });
      map.closePopup();
    } else {
      map.setView(first.position, Math.max(map.getZoom(), 9), { duration: 0.25 });
      popupRef.current!.setLatLng(first.position).setContent(popupHtml(route, first)).openOn(map);
    }
    if (isCompactLayout()) container.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [focus]);

  useImperativeHandle(
    ref,
    () => ({
      probe(routeId, index) {
        const scene = sceneRef.current;
        const map = mapRef.current;
        if (!scene || !map) return;
        const checkpoint = index === null ? undefined : scene.routes.get(routeId)?.route.checkpoints[index];
        if (!checkpoint) {
          scene.probe.remove();
          return;
        }
        scene.probe.setLatLng(checkpoint.position).setStyle({ fillColor: RISK_COLORS[checkpoint.level] });
        if (!map.hasLayer(scene.probe)) scene.probe.addTo(map);
      },
    }),
    [],
  );

  return (
    <>
      <div ref={container} className="map" role="application" aria-label="Map of the route options" />
      {touch && (
        <button type="button" className="map-lock" aria-pressed={movable} onClick={() => setMovable((on) => !on)}>
          {movable ? "Lock map" : "Tap to move map"}
        </button>
      )}
    </>
  );
});
