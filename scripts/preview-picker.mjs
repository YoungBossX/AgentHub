// Runs in the Vite document, never in the workbench. Keep this function self-contained.
function installPicker() {
  if (window === parent) return;
  let stop;
  window.addEventListener("message", event => {
    if (event.source !== parent || !/^http:\/\/(?:127\.0\.0\.1|localhost):\d+$/.test(event.origin)
        || event.origin === location.origin || event.data?.type !== "agenthub.pick.v1" || event.ports.length !== 1) return;
    stop?.();
    const port = event.ports[0];
    const controller = new AbortController();
    const options = { capture: true, signal: controller.signal };
    const box = document.createElement("div");
    box.setAttribute("aria-hidden", "true");
    box.style.cssText = "position:fixed;pointer-events:none;z-index:2147483647;outline:2px solid #2563eb;background:#2563eb12;display:none";
    document.documentElement.appendChild(box);
    let selected, selectedPath, hovered, animation, frame;
    function highlight() {
      const target = selected ?? hovered;
      if (!target?.isConnected) {
        box.style.display = "none";
        if (selected) stop();
        return;
      }
      const { left, top, width, height } = target.getBoundingClientRect();
      Object.assign(box.style, { display: "block", left: left + "px", top: top + "px", width: width + "px", height: height + "px" });
    }
    function update() {
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; highlight(); });
    }
    const observer = new MutationObserver(() => {
      if (selected && (!selected.isConnected || locate(selected)?.join(".") !== selectedPath)) stop();
    });
    const timeout = setTimeout(() => stop(), 300000);
    stop = () => {
      controller.abort();
      clearTimeout(timeout);
      cancelAnimationFrame(frame);
      observer.disconnect();
      animation?.cancel();
      box.remove();
      port.postMessage({ type: "closed" });
      port.close();
    };
    const locate = node => {
      const steps = [];
      while (node && node !== document.body && steps.length < 20) {
        const index = Array.prototype.indexOf.call(node.parentElement?.children ?? [], node) + 1;
        if (!index || index > 4096) return null;
        steps.unshift(index);
        node = node.parentElement;
      }
      return node === document.body && steps.length ? steps : null;
    };
    const candidate = event => {
      const el = event.target;
      return el instanceof HTMLElement && el !== document.body && document.body.contains(el)
        && !el.closest("script,style,iframe,object,embed,[contenteditable],input[type=password],input[type=file]") ? el : null;
    };
    window.addEventListener("pointermove", event => {
      if (!selected) { hovered = candidate(event); update(); }
    }, options);
    window.addEventListener("scroll", update, options);
    window.addEventListener("resize", update, options);
    window.addEventListener("pagehide", stop, options);
    window.addEventListener("keydown", event => {
      if (event.key === "Escape") { event.preventDefault(); event.stopImmediatePropagation(); stop(); }
    }, options);
    for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click", "auxclick", "submit"]) {
      window.addEventListener(type, event => {
        event.preventDefault();
        event.stopImmediatePropagation();
        if (selected || type !== "click" || !event.isTrusted) return;
        const el = candidate(event);
        const steps = locate(el);
        if (!steps) { port.postMessage({ type: "unsupported" }); return; }
        selected = el;
        selectedPath = steps.join(".");
        observer.observe(document.body, { childList: true, subtree: true });
        highlight();
        const style = getComputedStyle(el);
        const { width, height } = el.getBoundingClientRect();
        // Never transfer text, URLs, attributes, form input, or raw CSS.
        port.postMessage({ type: "picked", steps, tag: el.localName,
          width: Math.round(width), height: Math.round(height),
          font: Math.round(parseFloat(style.fontSize)), radius: Math.round(parseFloat(style.borderTopLeftRadius)) || 0 });
      }, options);
    }
    port.onmessage = ({ data }) => {
      if (data?.type === "stop") { stop(); return; }
      if (!selected || data?.type !== "style") return;
      const style = {};
      for (const field of ["color", "backgroundColor"]) {
        if (typeof data[field] === "string" && /^#[a-f0-9]{6}$/i.test(data[field])) style[field] = data[field];
      }
      if (Number.isInteger(data.font) && data.font >= 8 && data.font <= 120) style.fontSize = data.font + "px";
      if (Number.isInteger(data.radius) && data.radius >= 0 && data.radius <= 120) style.borderRadius = data.radius + "px";
      animation?.cancel();
      animation = Object.keys(style).length ? selected.animate([style, style], { duration: 1, fill: "both" }) : null;
      update();
    };
    port.postMessage({ type: "ready" });
  });
}

export const previewPicker = {
  name: "agenthub-preview-picker",
  apply: "serve",
  transformIndexHtml: {
    order: "pre",
    handler() {
      return [{ tag: "script", injectTo: "head-prepend", children: "(" + installPicker.toString() + ")();" }];
    },
  },
};
