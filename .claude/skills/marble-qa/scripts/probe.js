// Pegar en la consola del navegador (o en javascript_tool) en CADA pantalla. Devuelve un JSON con:
//  - bad: textos rotos (undefined, NaN, [object, «—d», null, Invalid Date, «Marina»)
//  - scrollers: contenedores que scrollean (U1: tiene que haber uno si el contenido es más alto que la ventana)
//  - clippedHidden: contenedores con contenido cortado y overflow hidden (U1/U2: sospechoso)
//  - small: botones/links menores a 24 px  ·  noLabelBtn: botones sin texto ni nombre accesible
(() => {
  const out = { url: location.pathname, viewport: innerWidth + "x" + innerHeight };
  const txt = document.body.innerText;
  out.bad = [...txt.matchAll(/undefined|NaN|\[object|—d\b|\bnull\b|Invalid Date|Marina/g)]
    .slice(0, 10).map((m) => txt.slice(Math.max(0, m.index - 25), m.index + 20).replace(/\s+/g, " "));
  const lab = (e) => e.tagName + "." + String(e.className).slice(0, 25) + " " + e.scrollHeight + "/" + e.clientHeight;
  const tall = (e) => e.scrollHeight > e.clientHeight + 8 && e.clientHeight > 0;
  out.scrollers = [...document.querySelectorAll("*")].filter((e) => tall(e) && ["auto", "scroll"].includes(getComputedStyle(e).overflowY)).map(lab).slice(0, 5);
  out.clippedHidden = [...document.querySelectorAll("*")].filter((e) => tall(e) && getComputedStyle(e).overflowY === "hidden" && !["BODY", "HTML"].includes(e.tagName)).map(lab).slice(0, 6);
  out.small = [...document.querySelectorAll("button,a,[role=button],input,select")].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && (r.height < 24 || r.width < 24); }).length;
  out.noLabelBtn = [...document.querySelectorAll("button")].filter((b) => !b.innerText.trim() && !b.getAttribute("aria-label") && !b.title).length;
  return JSON.stringify(out);
})();
