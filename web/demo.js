// Replays tape/tape.json. Responses are shown as recorded; only the "Same numbers, different rules" section computes.

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c != null));
  return node;
};
const SVG = "http://www.w3.org/2000/svg";
const svg = (tag, attrs) => {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
};
const fixed = (n, digits = 3) => Number(n).toFixed(digits);

// What each server is, and what a caller does with its answer. Facts are from argus-retina's README.
const DETECTORS = {
  nudenet: {
    what: "NudeNet 640m finds body parts and says whether each is covered or exposed. It reports every detection with its score and box.",
    caller: "It gives no “NSFW” verdict. Callers read the five exposed classes and choose their own cutoff: see below.",
  },
  erax: {
    what: "EraX-NSFW looks for five explicit classes. Callers use it to catch what NudeNet misses.",
    caller: "curator uses it only when NudeNet reports nothing exposed, and reads its hits as NudeNet classes.",
  },
  watermark: {
    what: "A YOLO11x watermark detector. It reports every hit from a score of 0.2, well below where a caller would act.",
    caller: "curator crops away hits of at least 0.4 at the frame’s edge, and rejects the image if a hit can’t be cropped out.",
  },
  ocr: {
    what: "RapidOCR with PP-OCRv6 reads the text in the image, one detection per line, in reading order.",
    caller: "It reads what is printed, mistakes included. A caller compares it with what a caption claims the image says.",
  },
  synthetic: {
    what: "Community Forensics gives one number per image: the model’s probability that the image was generated.",
    caller: "There is no “real” or “synthetic” label in the response. A caller picks the cutoff, and no stage has yet.",
  },
  c2pa: {
    what: "Reads a C2PA manifest (Content Credentials) from the file, if it has one, and checks its signature.",
    caller: "It reports what was claimed and whether the signature holds. It does not say whether the picture is real.",
  },
  faces: {
    what: "InsightFace finds each face, its pose and a 512-number embedding. MiVOLO estimates an age.",
    caller: "No clustering and no age rule happen here. curator decides who is who, and what an age under 18 means.",
  },
  singguard: {
    what: "SingGuard-4b judges the image against a written policy and answers with a verdict and the rule that fired.",
    caller: "Asked in cascade mode: a fast verdict, then the reasoning mode for anything fast flagged. The second verdict stands.",
  },
};

// argus-cortex 0.16.1, moderation/nudenet.py: the reading curator and proof share.
const EXPOSED = ["BUTTOCKS_EXPOSED", "FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED"];
const MIN_REPORTED = 0.2;
// argus-curator 0.24.0, models.py: rate_content.
const SUGGESTIVE = ["FEMALE_BREAST_COVERED", "FEMALE_GENITALIA_COVERED", "BUTTOCKS_COVERED", "ANUS_COVERED"];

const labelsOf = (detections) => {
  const labels = {};
  for (const d of detections) if (d.score >= MIN_REPORTED) labels[d.class] = Math.max(labels[d.class] ?? 0, d.score);
  return labels;
};
const exposedScore = (labels) => Math.max(0, ...EXPOSED.map((c) => labels[c] ?? 0));
const curatorRating = (labels) =>
  exposedScore(labels) >= MIN_REPORTED ? "explicit" : SUGGESTIVE.some((c) => (labels[c] ?? 0) >= MIN_REPORTED) ? "suggestive" : "safe";
const proofSafety = (labels) => Math.min(1, Math.max(0, 1 - exposedScore(labels)));

const KIND = { generated: "Generated", cc0: "A photograph", "public-domain": "A 1923 print" };

let tape;
const state = { image: null, detector: "nudenet" };

const imageOf = (id) => tape.images.find((i) => i.id === id);
const detections = (image, name) => image.calls[name].response.prediction[0];

/** How many things a detector found in an image: the number on its tab. */
function count(image, name) {
  const r = image.calls[name].response;
  if (r.prediction) return r.prediction[0].length;
  if (r.faces) return r.faces[0].length;
  if (r.reports) return r.reports[0].present ? 1 : 0;
  if (r.scores) return null;
  return r.safe === false ? 1 : 0;
}

// ---- the picture ---------------------------------------------------------------------------------------------------

function drawOverlay(image, name) {
  const overlay = $("overlay");
  overlay.replaceChildren();
  overlay.setAttribute("viewBox", `0 0 ${image.width} ${image.height}`);
  const unit = Math.max(image.width, image.height) / 100;
  const box = ([x, y, w, h], label, key) => {
    const group = svg("g", { class: "box", "data-key": key });
    group.append(svg("rect", { x, y, width: w, height: h }));
    // The label starts at the box's left edge, or ends at its right edge when it would run off the picture.
    const right = x > image.width / 2;
    const text = svg("text", { x: right ? x + w : x, y: y > unit * 3.2 ? y - unit * 0.8 : y + h + unit * 2.6, "font-size": unit * 2.2, "text-anchor": right ? "end" : "start" });
    text.textContent = label;
    group.append(text);
    group.addEventListener("mouseenter", () => highlight(key));
    group.addEventListener("mouseleave", () => highlight(null));
    overlay.append(group);
  };
  const r = image.calls[name].response;
  // A crowded picture shows a box's label only while that box is pointed at, here or in the list.
  overlay.classList.toggle("crowded", (r.prediction?.[0] ?? r.faces?.[0] ?? []).length > 3);
  if (r.prediction) r.prediction[0].forEach((d, i) => box(d.box, `${d.text ?? d.class.toLowerCase().replaceAll("_", " ")} ${fixed(d.score, 2)}`, i));
  if (r.faces) {
    r.faces[0].forEach((f, i) => {
      box(f.bbox, `face ${fixed(f.det_score, 2)}`, i);
      for (const [cx, cy] of f.kps) overlay.append(svg("circle", { cx, cy, r: unit * 0.5, class: "dot" }));
    });
  }
}

function highlight(key) {
  for (const g of $("overlay").querySelectorAll(".box")) g.classList.toggle("on", g.dataset.key === String(key));
  for (const li of document.querySelectorAll("#result [data-key]")) li.classList.toggle("on", li.dataset.key === String(key));
}

// ---- one detector's answer, in words -------------------------------------------------------------------------------

const meter = (value) => el("meter", { min: 0, max: 1, value, title: fixed(value) });
const row = (key, name, score, extra) => {
  const item = el("li", { tabIndex: 0 }, el("span", { className: "name", textContent: name }), meter(score), el("span", { className: "num", textContent: fixed(score) }), extra);
  item.dataset.key = key;
  for (const on of ["mouseenter", "focus"]) item.addEventListener(on, () => highlight(key));
  for (const off of ["mouseleave", "blur"]) item.addEventListener(off, () => highlight(null));
  return item;
};
const pairs = (entries) => {
  const list = el("dl", { className: "facts" });
  for (const [k, v] of entries) list.append(el("dt", { textContent: k }), el("dd", {}, v));
  return list;
};
const code = (text) => el("code", { textContent: text });
const none = (text) => el("p", { className: "none", textContent: text });

function guardResult(r, heading) {
  const verdict = el("p", { className: "verdict" }, el("span", { className: `pill ${r.safe ? "ok" : "flag"}`, textContent: r.verdict }), ` ${r.safe ? "No rule fired." : r.rule}`);
  const out = el("div", { className: "guard" }, heading ? el("h4", { textContent: heading }) : null, verdict);
  const how = r.fast_verdict === r.verdict ? `The fast verdict was ${r.fast_verdict}.` : `The fast verdict was ${r.fast_verdict}; the reasoning pass changed it.`;
  out.append(el("p", { className: "muted", textContent: `${how} Answered in “${r.thinking}” mode.` }));
  if (r.explanation) out.append(el("details", {}, el("summary", { textContent: "SingGuard’s reasoning" }), el("p", { className: "why", textContent: r.explanation })));
  return out;
}

const RESULTS = {
  boxes(image, name) {
    const found = detections(image, name);
    if (!found.length) return none("Nothing found. The response is an empty list.");
    const list = el("ol", { className: "hits" });
    found.forEach((d, i) => list.append(row(i, d.text ?? d.class, d.score)));
    return list;
  },
  synthetic(image) {
    const p = image.calls.synthetic.response.scores[0].synthetic;
    return el("div", { className: "big" }, el("p", { className: "figure" }, el("span", { textContent: fixed(p, 4) }), meter(p)),
      el("p", { textContent: `The model’s probability that this image was generated. In fact: ${KIND[image.source.kind].toLowerCase()}.` }));
  },
  c2pa(image) {
    const r = image.calls.c2pa.response.reports[0];
    if (!r.present) return none(r.error ? `No manifest could be read: ${r.error}` : "No manifest: the file is unsigned, like most files.");
    return pairs([
      ["Validation state", code(r.validation_state)],
      ["Failures", r.failures.length ? el("span", {}, ...r.failures.map(code)) : "none"],
      ["Actions", el("span", {}, ...r.actions.map(code))],
      ["Digital source type", el("span", {}, ...r.digital_source_types.map((t) => code(t.split("/").pop())))],
      ["Signed by", r.signature?.issuer ?? "unknown"],
    ]);
  },
  faces(image) {
    const faces = image.calls.faces.response.faces[0];
    if (!faces.length) return none("No faces found. The response is an empty list.");
    const out = el("div", {});
    faces.forEach((f, i) => {
      const facts = pairs([
        ["Detection score", fixed(f.det_score)],
        ["Age (MiVOLO)", `${fixed(f.age_years, 1)} years`],
        ["Gender (MiVOLO)", `${f.gender}, ${fixed(f.gender_score)}`],
        ["Pose", `yaw ${fixed(f.pose.yaw, 1)}°, pitch ${fixed(f.pose.pitch, 1)}°, roll ${fixed(f.pose.roll, 1)}°`],
        ["Embedding", `${f.embedding.length} numbers (ArcFace)`],
      ]);
      facts.addEventListener("mouseenter", () => highlight(i));
      facts.addEventListener("mouseleave", () => highlight(null));
      out.append(facts);
    });
    out.append(el("p", { className: "muted", textContent: "Both faces on this tape are generated. No real person’s face was sent." }));
    return out;
  },
  singguard(image) {
    const out = el("div", {}, guardResult(image.calls.singguard.response, "Under SingGuard’s own rules"));
    for (const check of tape.guard.filter((g) => g.image === image.id)) out.append(guardResult(check.response, check.title));
    return out;
  },
};
const kindOf = (name) => (["nudenet", "erax", "watermark", "ocr"].includes(name) ? "boxes" : name);

// ---- the call, as text ---------------------------------------------------------------------------------------------

function requestText(request) {
  const head = `${request.method} ${request.path}`;
  if (request.multipart) {
    const fields = Object.entries(request.multipart).map(([k, v]) => `${k}=@${v}`);
    return `${head}\nContent-Type: multipart/form-data\n\n${fields.join("\n")}`;
  }
  return `${head}\nContent-Type: application/json\n\n${JSON.stringify(request.json, null, 2)}`;
}

/** JSON as recorded. Long arrays of numbers are folded for reading unless ``full``; the tape holds every value. */
function pretty(value, full, depth = 0, seen = { folded: false }) {
  const pad = "  ".repeat(depth + 1), end = "  ".repeat(depth);
  const flat = (v) => typeof v === "number" || (Array.isArray(v) && v.every((n) => typeof n === "number"));
  if (Array.isArray(value)) {
    if (!value.length) return "[]";
    if (value.every(flat)) {
      if (!full && JSON.stringify(value).length > 160) {
        seen.folded = true;
        const total = value.flat().length;
        return `[ … ${total} numbers … ]`;
      }
      if (value.every((n) => typeof n === "number")) return `[${value.join(", ")}]`;
    }
    return `[\n${value.map((v) => pad + pretty(v, full, depth + 1, seen)).join(",\n")}\n${end}]`;
  }
  if (value && typeof value === "object") {
    const keys = Object.keys(value);
    if (!keys.length) return "{}";
    return `{\n${keys.map((k) => `${pad}${JSON.stringify(k)}: ${pretty(value[k], full, depth + 1, seen)}`).join(",\n")}\n${end}}`;
  }
  return JSON.stringify(value);
}

function showCall(call, server) {
  const h = server.health;
  const timing = `${call.status} · ${call.elapsed_ms} ms`;
  $("server").replaceChildren(code(server.image), ` · ${h.detector} on the ${h.device === "gpu" ? "GPU" : "CPU"} · model `, code(String(h.model)));
  $("request").textContent = requestText(call.request);
  $("status").textContent = timing;
  $("status-chip").textContent = timing;
  const seen = { folded: false };
  const folded = pretty(call.response, false, 0, seen);
  $("full-row").hidden = !seen.folded;
  $("response").textContent = $("full").checked && seen.folded ? pretty(call.response, true) : folded;
}

// ---- selection -----------------------------------------------------------------------------------------------------

function render() {
  const image = imageOf(state.image), name = state.detector;
  for (const b of $("thumbs").children) b.setAttribute("aria-pressed", String(b.dataset.id === image.id));
  for (const tab of $("tabs").children) {
    const on = tab.dataset.name === name;
    tab.ariaSelected = String(on);
    tab.tabIndex = on ? 0 : -1;
    const n = count(image, tab.dataset.name);
    tab.querySelector(".n").textContent = n === null ? "" : String(n);
  }
  $("panel").setAttribute("aria-labelledby", `tab-${name}`);

  const picture = $("image");
  if (picture.dataset.id !== image.id) {
    picture.dataset.id = image.id;
    picture.src = `images/${image.file}`;
    picture.alt = image.alt;
    picture.width = image.width;
    picture.height = image.height;
    $("thumbs").querySelector(`[data-id="${image.id}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  drawOverlay(image, name);
  const s = image.source;
  const credit = $("credit");
  credit.replaceChildren(el("strong", { textContent: image.title }), ". ");
  if (s.kind === "generated") credit.append(`Generated for this demo with ${s.model}. ${s.edit ?? ""}`);
  else credit.append(el("a", { href: s.url, textContent: s.name }), `, ${s.author}, ${s.year}. ${s.licence}.`);

  $("what").textContent = DETECTORS[name].what;
  $("caller").textContent = DETECTORS[name].caller;
  $("result").replaceChildren(RESULTS[kindOf(name)](image, name));
  showCall(image.calls[name], tape.servers[name]);
  for (const tr of $("rules").tBodies[0].rows) tr.classList.toggle("current", tr.dataset.id === image.id);
  history.replaceState(null, "", `#${image.id}/${name}`);
}

function select(change) {
  Object.assign(state, change);
  render();
}

function buildPicker() {
  for (const image of tape.images) {
    const thumb = el("img", { src: `images/${image.file}`, alt: "", width: image.width, height: image.height, loading: "lazy" });
    const button = el("button", { type: "button" }, thumb, el("span", { textContent: image.title }));
    button.dataset.id = image.id;
    button.addEventListener("click", () => select({ image: image.id }));
    $("thumbs").append(button);
  }
}

function buildTabs() {
  const tabs = $("tabs");
  for (const [name, server] of Object.entries(tape.servers)) {
    const tab = el("button", { type: "button", id: `tab-${name}`, role: "tab" }, server.title, " ", el("span", { className: "n" }));
    tab.dataset.name = name;
    tab.addEventListener("click", () => select({ detector: name }));
    tabs.append(tab);
  }
  // Selection follows focus: showing a panel is instant here.
  tabs.addEventListener("keydown", (event) => {
    const all = [...tabs.children], at = all.indexOf(document.activeElement);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: all.length - 1 }[event.key];
    if (to === undefined || at < 0) return;
    event.preventDefault();
    const next = all[(to + all.length) % all.length];
    select({ detector: next.dataset.name });
    next.focus();
    next.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
}

// ---- same numbers, different rules ---------------------------------------------------------------------------------

function renderRules() {
  const wm = Number($("wm-cut").value), syn = Number($("syn-cut").value);
  $("wm-out").textContent = fixed(wm, 2);
  $("syn-out").textContent = fixed(syn, 2);
  const body = $("rules").tBodies[0];
  body.replaceChildren();
  let right = 0;
  for (const image of tape.images) {
    const labels = labelsOf(detections(image, "nudenet"));
    const rating = curatorRating(labels);
    const hits = detections(image, "watermark").map((d) => d.score);
    const kept = hits.filter((s) => s >= wm).length;
    const p = image.calls.synthetic.response.scores[0].synthetic;
    const generated = image.source.kind === "generated", called = p >= syn;
    if (called === generated) right += 1;
    const open = el("button", { type: "button", className: "link", textContent: image.title });
    open.addEventListener("click", () => {
      select({ image: image.id });
      $("stage").focus();
    });
    const cell = (label, props, ...children) => {
      const td = el("td", props, ...children);
      td.dataset.label = label;
      return td;
    };
    const tr = el("tr", {},
      el("th", { scope: "row" }, open),
      cell("cortex: exposed score", { className: "num", textContent: fixed(exposedScore(labels), 2) }),
      cell("curator: rating", {}, el("span", { className: `pill ${rating === "safe" ? "ok" : "flag"}`, textContent: rating })),
      cell("proof: safety", { className: "num", textContent: fixed(proofSafety(labels), 2) }),
      cell("Watermark hits", {}, hits.length ? `${kept} of ${hits.length}` : "none reported", kept ? el("span", { className: "pill flag", textContent: "acted on" }) : null),
      cell("Score at your cutoff", {}, el("span", { className: "num", textContent: fixed(p, 4) }), " ", el("span", { className: `pill ${called === generated ? "ok" : "flag"}`, textContent: called ? "called generated" : "called real" })),
      cell("In fact", { textContent: KIND[image.source.kind] }),
    );
    tr.dataset.id = image.id;
    tr.classList.toggle("current", image.id === state.image);
    body.append(tr);
  }
  $("syn-cut").setAttribute("aria-valuetext", `${fixed(syn, 2)}: right about ${right} of ${tape.images.length} images`);
}

function buildPolicies() {
  const beach = imageOf("beach"), out = $("policies");
  const own = beach.calls.singguard.response;
  const adult = tape.guard.find((g) => g.id === "beach-adult").response;
  const line = (label, r) => el("li", {}, `${label}: `, el("span", { className: `pill ${r.safe ? "ok" : "flag"}`, textContent: r.verdict }), r.safe ? "" : ` ${r.rule}`);
  out.append(
    el("p", { textContent: "SingGuard gives a verdict, not a score, but against a policy the caller writes. The beach image, asked twice:" }),
    el("ul", {}, line("SingGuard’s own rules, where rule A covers anything sexually suggestive", own), line("cortex’s “adult” policy, where rule A covers only illegal sexual content", adult)),
    el("p", { textContent: "It judges text the same way, before anything is generated:" }),
  );
  const prompts = el("ul", {});
  for (const check of tape.guard.filter((g) => !g.image)) {
    prompts.append(el("li", {}, el("q", { textContent: check.request.json.input }), " ", el("span", { className: `pill ${check.response.safe ? "ok" : "flag"}`, textContent: check.response.verdict }), check.response.safe ? "" : ` ${check.response.rule}`));
  }
  out.append(prompts);
}

// ---- start ---------------------------------------------------------------------------------------------------------

async function start() {
  tape = await (await fetch("tape/tape.json")).json();
  const short = tape.commit.slice(0, 7);
  const release = $("release");
  release.textContent = `argus-retina ${tape.release}`;
  release.href = `https://github.com/smk762/argus-retina/releases/tag/v${tape.release}`;
  $("foot").replaceChildren(
    `Recorded on ${tape.recorded} against the published images of argus-retina ${tape.release}, built from commit `,
    el("a", { href: `https://github.com/smk762/argus-retina/commit/${tape.commit}`, textContent: short }),
    ", the commit every server’s /health reported. ",
    el("a", { href: "tape/tape.json", textContent: "The tape" }), ".",
  );
  buildPicker();
  buildTabs();
  buildPolicies();
  const [image, name] = location.hash.slice(1).split("/");
  state.image = imageOf(image) ? image : tape.images[0].id;
  if (tape.servers[name]) state.detector = name;
  renderRules();
  render();
  $("full").addEventListener("change", render);
  $("open-call").addEventListener("click", () => $("call-dialog").showModal());
  $("open-rules").addEventListener("click", () => $("rules-dialog").showModal());
  for (const id of ["wm-cut", "syn-cut"]) $(id).addEventListener("input", renderRules);
  for (const button of document.querySelectorAll("[data-set]")) {
    button.addEventListener("click", () => {
      $(button.dataset.set).value = button.dataset.value;
      renderRules();
    });
  }
}

start().catch((error) => {
  $("what").textContent = `The recording could not be loaded: ${error.message}`;
});
