/* SwipeDeck client-side zoom viewer.
   Pinch / double-tap on mobile, wheel / ctrl+wheel on desktop,
   drag to pan while zoomed, Fit button resets zoom.
   Blocks card swipes while zoomed so zooming never triggers a pick. */
(function(){
  "use strict";
  const stage = document.getElementById("stage");
  if(!stage || window.__swipeZoom) return;
  window.__swipeZoom = true;

  const MAX = 4.5, ZEPS = 1.02;
  let card = null, img = null, scale = 1, tx = 0, ty = 0;
  let pointers = new Map();
  let pinchStartDist = 0, pinchStartScale = 1;
  let panStartX = 0, panStartY = 0, panTx = 0, panTy = 0;
  let lastTap = 0;

  const style = document.createElement("style");
  style.textContent = [
    ".card.zv-on img{transition:none}",
    "#zvFit{position:absolute;top:14px;left:14px;z-index:25;display:none;align-items:center;gap:6px;min-height:36px;padding:6px 14px;border:0;border-radius:999px;font:600 14px -apple-system,sans-serif;color:#111111;background:#ffffff;border:1px solid #e5e5e5;box-shadow:0 1px 2px rgba(17,17,17,.08);cursor:pointer}",
    "#zvFit.show{display:inline-flex}"
  ].join("\n");
  document.head.appendChild(style);

  const fitBtn = document.createElement("button");
  fitBtn.type = "button";
  fitBtn.id = "zvFit";
  fitBtn.textContent = "Fit";
  stage.appendChild(fitBtn);

  function topCard(){ return stage.querySelector(".card:not(.back)"); }
  function isZoomed(){ return scale > ZEPS; }

  function clamp(){
    if(!card) return;
    const w = card.clientWidth, h = card.clientHeight;
    const mx = Math.max(0, (w * scale - w) / 2);
    const my = Math.max(0, (h * scale - h) / 2);
    tx = Math.max(-mx, Math.min(mx, tx));
    ty = Math.max(-my, Math.min(my, ty));
  }

  function apply(anim){
    if(!img) return;
    clamp();
    img.style.transition = anim ? "transform .18s ease-out" : "none";
    img.style.transform = (scale <= ZEPS && tx === 0 && ty === 0)
      ? ""
      : "translate(" + tx + "px," + ty + "px) scale(" + scale + ")";
    fitBtn.classList.toggle("show", isZoomed());
    if(card) card.classList.toggle("zv-on", isZoomed());
  }

  function reset(anim){
    scale = 1; tx = 0; ty = 0;
    apply(anim);
  }

  function bind(){
    const t = topCard();
    if(t !== card){
      card = t;
      img = card ? card.querySelector("img") : null;
      reset(false);
    }
  }

  fitBtn.addEventListener("click", e => { e.stopPropagation(); reset(true); });

  stage.addEventListener("wheel", e => {
    bind();
    if(!img) return;
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    scale = Math.max(1, Math.min(MAX, scale * factor));
    if(scale <= ZEPS){ tx = 0; ty = 0; }
    apply(false);
  }, { passive: false });

  stage.addEventListener("pointerdown", e => {
    bind();
    if(!img) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if(pointers.size === 2){
      const pts = Array.from(pointers.values());
      pinchStartDist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1;
      pinchStartScale = scale;
    } else if(pointers.size === 1){
      const now = Date.now();
      if(now - lastTap < 280){
        scale = isZoomed() ? 1 : 2.2;
        if(scale === 1){ tx = 0; ty = 0; }
        apply(true);
        lastTap = 0;
        return;
      }
      lastTap = now;
      if(isZoomed()){
        panStartX = e.clientX; panStartY = e.clientY;
        panTx = tx; panTy = ty;
      }
    }
  });

  stage.addEventListener("pointermove", e => {
    if(!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if(pointers.size === 2){
      const pts = Array.from(pointers.values());
      const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) || 1;
      scale = Math.max(1, Math.min(MAX, pinchStartScale * (dist / pinchStartDist)));
      apply(false);
    } else if(pointers.size === 1 && isZoomed()){
      tx = panTx + (e.clientX - panStartX);
      ty = panTy + (e.clientY - panStartY);
      apply(false);
    }
  });

  function up(e){ pointers.delete(e.pointerId); }
  stage.addEventListener("pointerup", up);
  stage.addEventListener("pointercancel", up);

  new MutationObserver(bind).observe(stage, { childList: true });
})();
