/**
 * Driftline pitch deck.
 *
 * Built as a structured deck: one theme, named layouts, placeholders and
 * sections, so a judge opening it in PowerPoint can edit it without fighting
 * the file. Dark throughout, matching the product.
 *
 * Every screenshot is a real capture of the running application.
 */
const pptxgen = require("pptxgenjs");
const path = require("path");
const { applyTheme } = require(
  "/root/.claude/skills/synced/5c0112d8-1937-47b3-b153-ba97d83931e6_22cae19b-1915-4577-9b1a-b80367f790fa/pptx/scripts/apply_theme.js",
);

const SHOTS = "/home/claude/driftline/docs/screenshots";
const shot = (f) => path.join(SHOTS, f);

const THEME = {
  name: "Driftline",
  headFontFace: "Arial",
  bodyFontFace: "Calibri",
  // Office maps dk1/dk2 to text1/text2 and lt1/lt2 to background1/background2.
  // On a dark deck that inverts the obvious assignment: the *text* colours go
  // in the dk slots and the *backgrounds* in the lt slots. Setting them the
  // intuitive way round renders body copy in the card colour on the card.
  colors: {
    dk1: "E6EBF4", // -> C.text1, primary text
    lt1: "0A0D12", // -> C.background1, page background
    dk2: "93A0B4", // -> C.text2, muted text
    lt2: "141B25", // -> C.background2, card
    accent1: "32D3E8", // signal cyan
    accent2: "3DDC97", // reliable green
    accent3: "F2B434", // watch amber
    accent4: "E0605F", // no-signal red
    accent5: "62B4FF", // blue side
    accent6: "FF9A62", // rise orange
    hlink: "32D3E8",
    folHlink: "8FE6F2",
  },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.3 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.author = "Driftline";
pres.company = "Cloud9 x JetBrains: Sky&apos;s The Limit Hackathon 2026";
pres.title = "Driftline";
pres.subject = "Change-aware LoL macro scouting and Fearless draft management";

const C = pres.SchemeColor;
const BG = "0A0D12";
const CARD = "141B25";
const EDGE = "26323F";
const CYAN = THEME.colors.accent1;

/* ------------------------------------------------------------------ */
/* Layouts                                                             */
/* ------------------------------------------------------------------ */

const footer = (name) => [
  {
    text: {
      text: "Driftline · Category 2: Macro Scouting & Draft Management",
      options: { x: 0.55, y: 6.98, w: 7, h: 0.3, fontSize: 9, color: C.text2, align: "left" },
    },
  },
  { placeholder: { options: { name: "slideNumber", type: "sldNum", x: 12.3, y: 6.98, w: 0.5, h: 0.3, fontSize: 9, color: C.text2, align: "right" } } },
  ...(name ? [] : []),
];

pres.defineSlideMaster({
  title: "COVER",
  background: { color: BG },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.9, y: 2.25, w: 8.6, h: 1.25, fontSize: 60, bold: true, color: C.text1, align: "left" }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.95, y: 3.5, w: 8.4, h: 0.9, fontSize: 19, color: C.accent1 }, text: "" } },
  ],
});

pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: BG },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.55, y: 0.42, w: 12.2, h: 0.72, fontSize: 32, bold: true, color: C.text1, align: "left", valign: "middle" }, text: "" } },
    ...footer(),
  ],
});

pres.defineSlideMaster({
  title: "DIVIDER",
  background: { color: "0E1620" },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.9, y: 3.0, w: 11.5, h: 0.9, fontSize: 40, bold: true, color: C.accent1, align: "left" }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.95, y: 3.95, w: 10.5, h: 0.8, fontSize: 17, color: C.text2, align: "left" }, text: "" } },
  ],
});

pres.defineSlideMaster({
  title: "CLOSING",
  background: { color: BG },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.9, y: 2.2, w: 11.5, h: 1.3, fontSize: 56, bold: true, color: C.text1, align: "left" }, text: "" } },
    { placeholder: { options: { name: "body", type: "body", x: 0.95, y: 3.5, w: 10.5, h: 1.0, fontSize: 19, color: C.accent1, align: "left" }, text: "" } },
  ],
});

/* ------------------------------------------------------------------ */
/* Helpers — the visual motif is the "regime step": a line that steps   */
/* up and holds, which is the shape of the thing the product detects.   */
/* ------------------------------------------------------------------ */

function stepMark(slide, x, y, w = 1.05, color = CYAN) {
  const h = 0.3;
  slide.addShape(pres.ShapeType.line, { x, y: y + h, w: w * 0.42, h: 0, line: { color: "5C6880", width: 2.2 }, objectName: "step-low" });
  slide.addShape(pres.ShapeType.line, { x: x + w * 0.42, y, w: 0, h, line: { color, width: 1.6, dashType: "dash" }, objectName: "step-rise" });
  slide.addShape(pres.ShapeType.line, { x: x + w * 0.42, y, w: w * 0.58, h: 0, line: { color, width: 3 }, objectName: "step-high" });
}

function card(slide, { x, y, w, h, name, fill = CARD, line = EDGE }) {
  slide.addShape(pres.ShapeType.roundRect, {
    x, y, w, h, rectRadius: 0.08,
    fill: { color: fill }, line: { color: line, width: 1 },
    objectName: name,
  });
}

function stat(slide, { x, y, w, value, label, hint, color = C.text1, h = 1.5 }) {
  card(slide, { x, y, w, h, name: `stat-${label}` });
  slide.addText(label.toUpperCase(), {
    x: x + 0.18, y: y + 0.14, w: w - 0.36, h: 0.26, fontSize: 10.5, bold: true,
    charSpacing: 1.2, color: C.text2, isTextBox: true, margin: 0,
  });
  slide.addText(value, {
    x: x + 0.18, y: y + 0.4, w: w - 0.36, h: 0.56, fontSize: 34, bold: true,
    color, fontFace: "Arial", isTextBox: true, margin: 0,
  });
  if (hint) {
    slide.addText(hint, {
      x: x + 0.18, y: y + 0.96, w: w - 0.36, h: h - 1.04, fontSize: 11.5,
      color: C.text2, isTextBox: true, margin: 0, valign: "top",
    });
  }
}

function bullets(slide, items, opts) {
  slide.addText(
    items.map((t, i) => ({
      text: t,
      options: { bullet: { indent: 14 }, breakLine: i !== items.length - 1 },
    })),
    { fontSize: 15, color: C.text1, paraSpaceAfter: 10, isTextBox: true, ...opts },
  );
}

function label(slide, text, { x, y, w = 5, color = C.text2 }) {
  slide.addText(text.toUpperCase(), {
    x, y, w, h: 0.26, fontSize: 10.5, bold: true, charSpacing: 1.3,
    color, isTextBox: true, margin: 0,
  });
}

/* ================================================================== */
/* 1 — Title                                                           */
/* ================================================================== */
pres.addSection({ title: "Opening" });
{
  const s = pres.addSlide({ masterName: "COVER", sectionTitle: "Opening" });
  s.addShape(pres.ShapeType.rect, { x: 9.55, y: 0, w: 3.78, h: 7.5, fill: { color: "0E1620" }, line: { color: "0E1620" }, objectName: "cover-panel" });
  s.addImage({ path: shot("crop-regime-chart.png"), x: 9.55, y: 2.42, w: 3.78, h: 0.99, objectName: "cover-chart" });

  stepMark(s, 0.92, 1.55, 1.3);
  s.addText("CLOUD9 × JETBRAINS · SKY'S THE LIMIT 2026 · CATEGORY 2", {
    x: 0.9, y: 0.85, w: 8.4, h: 0.3, fontSize: 11, bold: true, charSpacing: 1.6,
    color: CYAN, isTextBox: true, margin: 0,
  });
  s.addText("Driftline", { placeholder: "title" });
  s.addText("Scout what changed, not what's average", { placeholder: "body" });
  s.addText(
    "Opponent scouting that detects when a team's behaviour shifts, models how a Fearless series thins their pool, and backtests every claim before a coach acts on it.",
    { x: 0.95, y: 4.4, w: 8.3, h: 1.0, fontSize: 14.5, color: C.text2, isTextBox: true, margin: 0 },
  );
  s.addText(
    [
      { text: "Working application · 110 tests · validated detector", options: { color: C.text1, bold: true } },
    ],
    { x: 0.95, y: 5.65, w: 8.3, h: 0.3, fontSize: 13, isTextBox: true, margin: 0 },
  );
  s.addText("Runs locally against the GRID starter dataset. Nothing leaves the machine.", {
    x: 0.95, y: 6.0, w: 8.3, h: 0.3, fontSize: 12, color: C.text2, isTextBox: true, margin: 0,
  });
  s.addText("Live product screen", { x: 9.75, y: 3.55, w: 3.4, h: 0.25, fontSize: 10, color: C.text2, isTextBox: true, margin: 0 });
  s.addNotes(
    "Driftline. One line: scout what changed, not what's average.\n\n" +
    "Category 2, macro scouting and draft management. Everything you'll see is a working application running on a local warehouse, with a validated detector behind it.",
  );
}

/* ================================================================== */
/* 2 — The problem                                                     */
/* ================================================================== */
pres.addSection({ title: "Problem" });
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Problem" });
  s.addText("Scouting reports describe a team that no longer exists", { placeholder: "title" });

  label(s, "The average hides the change", { x: 0.55, y: 1.3 });
  s.addText(
    "A team that avoided the grub fight for nine weeks and then started taking it every game has a season average near 50%. That number describes neither the team you watched nor the team you are about to play.",
    { x: 0.55, y: 1.62, w: 6.0, h: 1.1, fontSize: 15, color: C.text1, isTextBox: true, margin: 0 },
  );

  card(s, { x: 0.55, y: 3.05, w: 6.0, h: 1.75, name: "problem-illustration" });
  s.addText("WHAT A SEASON AVERAGE REPORTS", { x: 0.75, y: 3.26, w: 3, h: 0.24, fontSize: 9.5, bold: true, charSpacing: 1.1, color: C.text2, isTextBox: true, margin: 0 });
  s.addText("51%", { x: 0.75, y: 3.56, w: 1.6, h: 0.62, fontSize: 36, bold: true, color: C.text2, fontFace: "Arial", isTextBox: true, margin: 0 });
  s.addText("WHAT ACTUALLY HAPPENED", { x: 3.5, y: 3.26, w: 3, h: 0.24, fontSize: 9.5, bold: true, charSpacing: 1.1, color: CYAN, isTextBox: true, margin: 0 });
  s.addText(
    [
      { text: "25%", options: { color: C.text2, bold: true } },
      { text: "  →  ", options: { color: C.text2 } },
      { text: "83%", options: { color: CYAN, bold: true } },
    ],
    { x: 3.5, y: 3.56, w: 2.8, h: 0.62, fontSize: 36, fontFace: "Arial", isTextBox: true, margin: 0 },
  );
  s.addText("one regime change, 27 games in", { x: 3.5, y: 4.26, w: 2.8, h: 0.3, fontSize: 11, color: C.text2, isTextBox: true, margin: 0 });

  label(s, "Three gaps every LoL scouting tool leaves open", { x: 7.0, y: 1.3 });
  const gaps = [
    ["No tool says when a team changed", "Averages and rolling windows blur a regime shift instead of locating it. An analyst finds it by watching VODs, or not at all."],
    ["Fearless breaks the season average", "By game three a team drafts from a thinner pool. A report built on pooled games describes their game one and nothing after it."],
    ["Nobody reports whether a tendency is real", "A rate from nineteen games arrives with the same authority as one from ninety. Preparation gets spent on noise."],
  ];
  gaps.forEach(([head, body], i) => {
    const y = 1.62 + i * 1.72;
    card(s, { x: 7.0, y, w: 5.75, h: 1.52, name: `gap-${i}` });
    s.addShape(pres.ShapeType.ellipse, { x: 7.22, y: y + 0.22, w: 0.34, h: 0.34, fill: { color: "16252E" }, line: { color: "1E5660", width: 1 }, objectName: `gap-dot-${i}` });
    s.addText(String(i + 1), { x: 7.22, y: y + 0.24, w: 0.34, h: 0.3, fontSize: 12, bold: true, color: CYAN, align: "center", isTextBox: true, margin: 0 });
    s.addText(head, { x: 7.68, y: y + 0.18, w: 4.9, h: 0.32, fontSize: 14.5, bold: true, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: 7.68, y: y + 0.54, w: 4.9, h: 0.86, fontSize: 12.5, color: C.text2, isTextBox: true, margin: 0 });
  });

  s.addText("Who feels it: the head coach and analyst preparing a best-of-five, every week of a split.", {
    x: 0.55, y: 4.75, w: 6.0, h: 0.5, fontSize: 12.5, color: C.text2, italic: true, isTextBox: true, margin: 0,
  });
  s.addNotes(
    "The problem is not that scouting data is missing. It is that scouting reports an average, and an average describes a team that no longer exists.\n\n" +
    "Three gaps: nothing tells you when a team changed, Fearless breaks the pooled average, and nothing tells you which of your numbers to trust.",
  );
}

/* ================================================================== */
/* 3 — Solution                                                        */
/* ================================================================== */
pres.addSection({ title: "Solution" });
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
  s.addText("Driftline answers a different question: what changed?", { placeholder: "title" });

  const pillars = [
    ["Drift radar", "Exact Bayesian change-point detection over each team's match history. Reports the probability their behaviour changed, when, and which games to review.", CYAN],
    ["Fearless arc", "Models how a series thins each role's champion pool, and tests what the team actually does about it from game three onward.", THEME.colors.accent5],
    ["Receipts", "Walk-forward backtest on every claim. Each tendency carries a tier: did knowing it beat knowing only the league average?", THEME.colors.accent2],
  ];
  pillars.forEach(([head, body, colour], i) => {
    const x = 0.55 + i * 4.13;
    card(s, { x, y: 1.35, w: 3.88, h: 2.5, name: `pillar-${i}` });
    stepMark(s, x + 0.25, 1.62, 0.9, colour);
    s.addText(head, { x: x + 0.25, y: 2.08, w: 3.4, h: 0.36, fontSize: 19, bold: true, color: colour, isTextBox: true, margin: 0 });
    s.addText(body, { x: x + 0.25, y: 2.5, w: 3.4, h: 1.2, fontSize: 12.5, color: C.text1, isTextBox: true, margin: 0 });
  });

  label(s, "The differentiator", { x: 0.55, y: 4.1 });
  s.addText(
    [
      { text: "Every other scouting tool tells a coach what a team does. ", options: { color: C.text2 } },
      { text: "Driftline tells them what the team changed, and whether that claim has ever held up.", options: { color: C.text1, bold: true } },
    ],
    { x: 0.55, y: 4.42, w: 7.3, h: 0.8, fontSize: 16, isTextBox: true, margin: 0 },
  );
  s.addText(
    "A confirmed shift in a tendency that backtests as noise is a real change in something that was never predictive. Driftline shows both halves, so that case is visible rather than hidden.",
    { x: 0.55, y: 5.3, w: 7.3, h: 0.9, fontSize: 12.5, color: C.text2, isTextBox: true, margin: 0 },
  );

  s.addImage({ path: shot("crop-receipts.png"), x: 8.3, y: 4.2, w: 4.45, h: 1.47, objectName: "receipt-shot" });
  s.addText("Live product screen", { x: 8.3, y: 5.74, w: 4.45, h: 0.25, fontSize: 10, color: C.text2, isTextBox: true, margin: 0 });
  s.addNotes(
    "Three pillars. Drift radar finds when a team changed. Fearless arc models how a series changes them. Receipts backtests every claim.\n\n" +
    "The differentiator in one line: other tools tell a coach what a team does. Driftline tells them what changed, and whether that claim has ever held up.",
  );
}

/* ================================================================== */
/* 4 — How it works                                                    */
/* ================================================================== */
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Solution" });
  s.addText("How a coach uses it, Monday to match day", { placeholder: "title" });

  const steps = [
    ["Monday", "Open the radar", "What moved in the league this week, ranked by confidence, size and recency."],
    ["Tuesday", "Open the opponent", "The regime chart shows when they changed. The review queue names the exact games to watch."],
    ["Wednesday", "Confirm it", "A pre-specified window test on the same data, at full statistical power, because the hypothesis is now stated."],
    ["Thursday", "Plan the series", "Pool depletion says which role is thin by game three. The arc says what they change when it is."],
    ["Match day", "Draft live", "The board knows the lockout, ranks each option, and prices what a pick costs for games four and five."],
  ];
  steps.forEach(([when, head, body], i) => {
    const x = 0.55 + i * 2.48;
    card(s, { x, y: 1.4, w: 2.3, h: 3.5, name: `step-${i}` });
    s.addShape(pres.ShapeType.ellipse, { x: x + 0.2, y: 1.62, w: 0.38, h: 0.38, fill: { color: "16252E" }, line: { color: "1E5660", width: 1 }, objectName: `step-num-${i}` });
    s.addText(String(i + 1), { x: x + 0.2, y: 1.645, w: 0.38, h: 0.33, fontSize: 13, bold: true, color: CYAN, align: "center", isTextBox: true, margin: 0 });
    s.addText(when.toUpperCase(), { x: x + 0.2, y: 2.12, w: 1.9, h: 0.24, fontSize: 9.5, bold: true, charSpacing: 1.1, color: C.text2, isTextBox: true, margin: 0 });
    s.addText(head, { x: x + 0.2, y: 2.4, w: 1.95, h: 0.6, fontSize: 15, bold: true, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: x + 0.2, y: 3.0, w: 1.95, h: 1.7, fontSize: 11.5, color: C.text2, isTextBox: true, margin: 0 });
    if (i < steps.length - 1) {
      s.addShape(pres.ShapeType.line, { x: x + 2.3, y: 3.15, w: 0.18, h: 0, line: { color: "3A4656", width: 1.4, endArrowType: "triangle" }, objectName: `step-arrow-${i}` });
    }
  });

  card(s, { x: 0.55, y: 5.15, w: 12.2, h: 1.05, name: "journey-note", fill: "101822" });
  s.addText(
    [
      { text: "One command, one port.  ", options: { bold: true, color: C.text1 } },
      { text: "driftline build", options: { fontFace: "Courier New", color: CYAN } },
      { text: "  ingests the dataset,  ", options: { color: C.text2 } },
      { text: "driftline serve", options: { fontFace: "Courier New", color: CYAN } },
      { text: "  starts the API and serves the built interface from the same process. No CDN, no external service, no network needed after install.", options: { color: C.text2 } },
    ],
    { x: 0.8, y: 5.42, w: 11.7, h: 0.6, fontSize: 13, isTextBox: true, margin: 0 },
  );
  s.addNotes(
    "The week. Monday, what moved. Tuesday, why, with the exact games to review. Wednesday, confirm the hypothesis properly. Thursday, plan the series around pool depletion. Match day, draft with the lockout modelled.\n\n" +
    "Two commands to run the whole thing.",
  );
}

/* ================================================================== */
/* 5 — Architecture                                                    */
/* ================================================================== */
pres.addSection({ title: "Engineering" });
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Engineering" });
  s.addText("System architecture", { placeholder: "title" });
  s.addText("Everything runs on the machine holding the data. The GRID dataset is proprietary, so nothing derived from it ever leaves.", {
    x: 0.55, y: 1.12, w: 12.2, h: 0.3, fontSize: 13, color: C.text2, isTextBox: true, margin: 0,
  });

  const rowY = 1.62;
  const cols = [
    ["SOURCE", ["GRID starter dataset", "events_{id}_grid.jsonl.zst", "$STL_DATA_DIR"], ["Synthetic generator", "same envelope format", "labelled SYNTHETIC"]],
    ["INGESTION", ["Envelope reader", "zstd stream, cumulative state", "deep-merge deltas + reversals"], ["LoL extractor", "draft, objectives, kills, sides", "clock source per row"]],
    ["WAREHOUSE", ["Parquet + DuckDB", "5 tables, zstd row groups", "gitignored, never committed"], ["Feature build", "team_games, team_game_metrics", "causal: never sees the future"]],
  ];
  cols.forEach(([band, top, bottom], i) => {
    const x = 0.55 + i * 3.2;
    label(s, band, { x, y: rowY });
    [top, bottom].forEach((block, j) => {
      const y = rowY + 0.3 + j * 1.18;
      const isSynthetic = i === 0 && j === 1;
      card(s, { x, y, w: 2.95, h: 1.02, name: `arch-${i}-${j}`, fill: isSynthetic ? "1B1708" : CARD, line: isSynthetic ? "5D4C17" : EDGE });
      s.addText(block[0], { x: x + 0.15, y: y + 0.1, w: 2.65, h: 0.28, fontSize: 12.5, bold: true, color: isSynthetic ? "F4D79B" : C.text1, isTextBox: true, margin: 0 });
      s.addText(block[1], { x: x + 0.15, y: y + 0.4, w: 2.65, h: 0.26, fontSize: 10, color: isSynthetic ? "C9B586" : C.text2, isTextBox: true, margin: 0, fontFace: "Courier New" });
      s.addText(block[2], { x: x + 0.15, y: y + 0.66, w: 2.65, h: 0.3, fontSize: 10, color: isSynthetic ? "A8946A" : C.text2, isTextBox: true, margin: 0, fontFace: "Courier New" });
    });
    if (i < 2) {
      s.addShape(pres.ShapeType.line, { x: x + 2.95, y: rowY + 0.78, w: 0.25, h: 0, line: { color: "4E6176", width: 1.5, endArrowType: "triangle" }, objectName: `arch-arrow-${i}` });
    }
  });

  label(s, "PROVENANCE", { x: 10.15, y: rowY, color: CYAN });
  card(s, { x: 10.15, y: rowY + 0.3, w: 2.6, h: 2.06, name: "arch-manifest", fill: "121D22", line: "1E5660" });
  s.addText("Manifest", { x: 10.3, y: rowY + 0.42, w: 2.3, h: 0.3, fontSize: 13, bold: true, color: "8FE6F2", isTextBox: true, margin: 0 });
  s.addText("Written by every build, attached to every API response, rendered as a banner that cannot be dismissed.", { x: 10.3, y: rowY + 0.75, w: 2.3, h: 0.82, fontSize: 10.5, color: C.text2, isTextBox: true, margin: 0 });
  s.addText("source: GRID | SYNTHETIC", { x: 10.3, y: rowY + 1.6, w: 2.3, h: 0.24, fontSize: 9.5, color: "6FB9C4", fontFace: "Courier New", isTextBox: true, margin: 0 });
  s.addText("A simulated number can never be mistaken for a real one.", { x: 10.3, y: rowY + 1.86, w: 2.3, h: 0.4, fontSize: 10, color: "7FA8B2", isTextBox: true, margin: 0 });

  s.addShape(pres.ShapeType.line, { x: 6.63, y: 4.14, w: 0, h: 0.4, line: { color: "4E6176", width: 1.5, endArrowType: "triangle" }, objectName: "arch-down" });

  label(s, "ANALYTICS ENGINE — NUMPY AND SCIKIT-LEARN, NO EXTERNAL SERVICE", { x: 0.55, y: 4.28, w: 12.2 });
  const engines = [
    ["Change-point detection", "Exact Bayesian DP over every segmentation", true],
    ["Persistence backtest", "Walk-forward, causal league baseline", true],
    ["Fearless arc", "Pool depletion, G1-2 against G3+", false],
    ["Draft model", "Logistic + Elo, Monte Carlo rollouts", false],
  ];
  engines.forEach(([head, body, highlight], i) => {
    const x = 0.55 + i * 3.1;
    card(s, { x, y: 4.6, w: 2.85, h: 0.95, name: `engine-${i}`, fill: highlight ? "121D22" : CARD, line: highlight ? "1E5660" : EDGE });
    s.addText(head, { x: x + 0.15, y: 4.7, w: 2.55, h: 0.28, fontSize: 12.5, bold: true, color: highlight ? "8FE6F2" : C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: x + 0.15, y: 5.0, w: 2.55, h: 0.48, fontSize: 10.5, color: C.text2, isTextBox: true, margin: 0 });
  });

  card(s, { x: 0.55, y: 5.72, w: 12.2, h: 0.62, name: "arch-api", fill: "101822" });
  s.addText(
    [
      { text: "FastAPI on 127.0.0.1:8000", options: { bold: true, color: C.text1 } },
      { text: "  ·  results cached per warehouse build  ·  provenance on every response  ·  React 18 + TypeScript bundle served by the same process", options: { color: C.text2 } },
    ],
    { x: 0.8, y: 5.88, w: 11.7, h: 0.32, fontSize: 12, isTextBox: true, margin: 0 },
  );
  s.addNotes(
    "Local-first by necessity. The GRID data is licensed, so the warehouse is gitignored and the API binds to loopback.\n\n" +
    "The synthetic generator writes the same envelope format, so the pipeline under test is the real pipeline. Provenance is attached to every response and rendered as a banner that cannot be dismissed.",
  );
}

/* ================================================================== */
/* 6 — Technology stack                                                */
/* ================================================================== */
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Engineering" });
  s.addText("Technology stack, and why each piece is there", { placeholder: "title" });

  const stack = [
    ["Python 3.11+", "Analytics engine", "The statistics are written out, not imported. numpy and scikit-learn only where they earn it."],
    ["DuckDB + Parquet", "Local warehouse", "Columnar analytics with no server. Streaming writes keep peak memory flat whatever the dataset size."],
    ["zstandard", "Event ingestion", "GRID ships zstd JSONL. Read as a stream, never loaded whole: a single series can approach a gigabyte."],
    ["FastAPI", "API layer", "Typed request validation, automatic OpenAPI, and it serves the built interface from the same process."],
    ["React 18 + TypeScript", "Interface", "Types mirror the API, so a response-shape change is a compile error rather than a blank panel."],
    ["Vite", "Build", "63 KB gzipped, zero runtime dependencies. Charts are hand-built SVG so the bundle works with no network."],
  ];
  stack.forEach(([name, role, why], i) => {
    const x = 0.55 + (i % 3) * 4.13;
    const y = 1.35 + Math.floor(i / 3) * 1.72;
    card(s, { x, y, w: 3.88, h: 1.52, name: `stack-${i}` });
    s.addText(name, { x: x + 0.2, y: y + 0.14, w: 3.5, h: 0.3, fontSize: 15, bold: true, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(role.toUpperCase(), { x: x + 0.2, y: y + 0.46, w: 3.5, h: 0.22, fontSize: 9.5, bold: true, charSpacing: 1.1, color: CYAN, isTextBox: true, margin: 0 });
    s.addText(why, { x: x + 0.2, y: y + 0.72, w: 3.5, h: 0.72, fontSize: 11.5, color: C.text2, isTextBox: true, margin: 0 });
  });

  label(s, "The development loop, and what it caught", { x: 0.55, y: 4.95, color: CYAN });
  const loop = [
    ["Measure, do not reason", "Three statistical decisions were made the wrong way first and corrected by running the experiment. The rejected versions are recorded with their numbers."],
    ["Ground truth in the generator", "It writes down which pairs it shifted and when, to a file the pipeline never reads, so the analytics are scored rather than admired."],
    ["Look at the pixels", "Driving the interface and reading back the render caught a chart plotting raw counts against a 0-to-1 axis. No type checker would have."],
  ];
  loop.forEach(([name, body], i) => {
    const x = 0.55 + i * 4.13;
    card(s, { x, y: 5.28, w: 3.88, h: 1.26, name: `loop-${i}`, fill: "101822" });
    s.addText(name, { x: x + 0.2, y: 5.38, w: 3.5, h: 0.26, fontSize: 12.5, bold: true, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: x + 0.2, y: 5.66, w: 3.5, h: 0.82, fontSize: 10, color: C.text2, isTextBox: true, margin: 0 });
  });

  s.addNotes(
    "Nothing here is load-bearing fashion. DuckDB because the warehouse must stay local. zstandard because GRID ships zstd and a series can approach a gigabyte uncompressed. Hand-built SVG charts because the bundle has to work with no network.\n\n" +
    "The workflow story is the loop, not that an AI wrote code. A generator that writes down the right answers, analytics scored against them automatically, and a developer who treats a surprising number as a bug. Three statistical decisions were made the wrong way first and caught by measurement. AI_SHOWCASE.md has each one with its numbers.",
  );
}

/* ================================================================== */
/* 7 — Key features                                                    */
/* ================================================================== */
pres.addSection({ title: "Product" });
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Product" });
  s.addText("What a coach actually sees", { placeholder: "title" });

  s.addImage({ path: shot("crop-radar-list.png"), x: 0.55, y: 1.28, w: 7.5, h: 2.08, objectName: "feature-radar" });
  s.addText("DRIFT RADAR — confidence, backtest tier and date on every finding", {
    x: 0.55, y: 3.42, w: 7.5, h: 0.26, fontSize: 10.5, bold: true, charSpacing: 0.8, color: C.text2, isTextBox: true, margin: 0,
  });

  s.addImage({ path: shot("crop-regime-chart.png"), x: 0.55, y: 3.82, w: 7.5, h: 1.97, objectName: "feature-regime" });
  s.addText("REGIME CHART — inferred regimes, league baseline, and where the change happened", {
    x: 0.55, y: 5.86, w: 7.5, h: 0.26, fontSize: 10.5, bold: true, charSpacing: 0.8, color: C.text2, isTextBox: true, margin: 0,
  });

  s.addImage({ path: shot("crop-depletion.png"), x: 8.35, y: 1.28, w: 4.4, h: 1.95, objectName: "feature-depletion" });
  s.addText("FEARLESS DEPLETION — pick value left per role, by game", {
    x: 8.35, y: 3.3, w: 4.4, h: 0.26, fontSize: 10.5, bold: true, charSpacing: 0.8, color: C.text2, isTextBox: true, margin: 0,
  });

  s.addImage({ path: shot("crop-pool-left.png"), x: 8.35, y: 3.82, w: 4.4, h: 2.61, objectName: "feature-pool" });
  s.addText("LIVE REMAINING POOL — what each side has left, mid-series", {
    x: 8.35, y: 6.5, w: 4.4, h: 0.26, fontSize: 10.5, bold: true, charSpacing: 0.8, color: C.text2, isTextBox: true, margin: 0,
  });
  s.addNotes(
    "These are screenshots of the running application, not mockups.\n\n" +
    "Top left, the radar. Bottom left, the regime chart: the step from twenty-five to eighty-three per cent with the boundary marked. Right, Fearless depletion and the live remaining pool.",
  );
}

/* ================================================================== */
/* 8 — Technical innovation                                            */
/* ================================================================== */
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Engineering" });
  s.addText("The engineering that is hard to copy", { placeholder: "title" });

  const items = [
    [
      "Exact Bayesian change-point inference",
      "Conjugate block likelihoods (Beta-Binomial, Normal-Inverse-Gamma) make any block an O(1) lookup. Forward and backward recursions then sum over every admissible segmentation, giving the exact posterior over the number of regimes and over the boundary position at each game. No sampling, no tuning.",
      "Recursive binary segmentation dilutes its evidence across candidate cuts, so a team with three regimes rejects its own first split. The DP has the multi-regime case inside the model class.",
    ],
    [
      "Walk-forward persistence backtest",
      "Each fold trains on a trailing 18 games, predicts the next 3, and is scored against the league rate computed only from games played before that window. Folds do not overlap, so the interval on the hit rate is honest.",
      "This is the part that turns a scouting number into a claim a coach can check. On the synthetic league it correctly reports targeted bans as reliable and first blood as noise.",
    ],
    [
      "Common random numbers in the draft rollouts",
      "Every candidate action is scored against the same pre-drawn completions, and the delta is the mean of paired differences. Shared variance cancels.",
      "Measured: the standard error on each option's delta fell roughly 18-fold, which is the difference between ranking options and ranking Monte Carlo noise.",
    ],
  ];
  items.forEach(([head, body, why], i) => {
    const y = 1.3 + i * 1.78;
    card(s, { x: 0.55, y, w: 12.2, h: 1.62, name: `innov-${i}`, fill: i === 0 ? "121D22" : CARD, line: i === 0 ? "1E5660" : EDGE });
    stepMark(s, 0.8, y + 0.26, 0.7, i === 0 ? CYAN : "5C6880");
    s.addText(head, { x: 1.75, y: y + 0.14, w: 10.8, h: 0.3, fontSize: 16, bold: true, color: i === 0 ? "8FE6F2" : C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: 1.75, y: y + 0.46, w: 6.6, h: 1.0, fontSize: 11.5, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(why, { x: 8.6, y: y + 0.46, w: 3.95, h: 1.0, fontSize: 11, color: C.text2, italic: true, isTextBox: true, margin: 0 });
  });

  s.addText("Every technique listed here is implemented in the repository and exercised by the test suite. Nothing is aspirational.", {
    x: 0.55, y: 6.62, w: 12.2, h: 0.3, fontSize: 11.5, color: C.text2, isTextBox: true, margin: 0,
  });
  s.addNotes(
    "Three things that are genuinely hard to reproduce.\n\n" +
    "The exact DP: conjugate likelihoods make any block O(1), forward and backward recursions sum over every segmentation. A greedy splitter has a blind spot the DP does not.\n\n" +
    "The backtest is what makes a number checkable. And common random numbers cut the rollout error eighteen-fold.",
  );
}

/* ================================================================== */
/* 9 — Validation / impact                                             */
/* ================================================================== */
pres.addSection({ title: "Evidence" });
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
  s.addText("It marks its own work", { placeholder: "title" });
  s.addText(
    "The synthetic generator writes down which team-metric pairs it shifted and when, in a file the pipeline never reads. driftline validate scores the detector against it.",
    { x: 0.55, y: 1.12, w: 12.2, h: 0.3, fontSize: 13, color: C.text2, isTextBox: true, margin: 0 },
  );

  stat(s, { x: 0.55, y: 1.6, w: 2.9, value: "5 of 6", label: "Known shifts confirmed", hint: "at the 80% reporting threshold", color: CYAN });
  stat(s, { x: 3.63, y: 1.6, w: 2.9, value: "1 game", label: "Median timing error", hint: "distance from the true change", color: C.text1 });
  stat(s, { x: 6.71, y: 1.6, w: 2.9, value: "1.2%", label: "False positive rate", hint: "worst case on stationary seasons", color: THEME.colors.accent2 });
  stat(s, { x: 9.79, y: 1.6, w: 2.96, value: "110", label: "Tests passing", hint: "ingestion, statistics, API, end to end", color: C.text1 });

  label(s, "Which tendencies actually persist", { x: 0.55, y: 3.35, w: 7.6 });
  s.addImage({ path: shot("crop-reliability.png"), x: 0.55, y: 3.65, w: 7.6, h: 1.81, objectName: "impact-reliability" });
  s.addText(
    "Targeted bans and blue-side first pick beat the league average out of sample. First tower, first blood and grub majority do not. A tool that cannot tell a coach which of its own numbers to trust is asking them to guess.",
    { x: 0.55, y: 5.58, w: 7.6, h: 0.8, fontSize: 12, color: C.text2, isTextBox: true, margin: 0 },
  );

  label(s, "What it changes in a coaching week", { x: 8.4, y: 3.35 });
  const impacts = [
    "A drift flag arrives with the games to review attached, so VOD time is spent confirming rather than searching.",
    "A tendency that backtests as noise is labelled as noise, so preparation is not spent on it.",
    "Pool depletion is known before the series, so bans in games one and two can be aimed at a role that will be thin by game three.",
  ];
  impacts.forEach((text, i) => {
    const y = 3.65 + i * 0.95;
    card(s, { x: 8.4, y, w: 4.35, h: 0.85, name: `impact-${i}`, fill: "101822" });
    s.addShape(pres.ShapeType.ellipse, { x: 8.58, y: y + 0.18, w: 0.26, h: 0.26, fill: { color: "16252E" }, line: { color: "1E5660", width: 1 }, objectName: `impact-dot-${i}` });
    s.addText(String(i + 1), { x: 8.58, y: y + 0.2, w: 0.26, h: 0.22, fontSize: 10, bold: true, color: CYAN, align: "center", isTextBox: true, margin: 0 });
    s.addText(text, { x: 8.96, y: y + 0.12, w: 3.65, h: 0.65, fontSize: 11, color: C.text1, isTextBox: true, margin: 0 });
  });
  s.addText("No time-saved figure is claimed. It has not been measured with a real staff, so it is not asserted.", {
    x: 8.4, y: 6.52, w: 4.35, h: 0.3, fontSize: 10.5, color: C.text2, italic: true, isTextBox: true, margin: 0,
  });
  s.addNotes(
    "Five of six known shifts confirmed, median timing error one game, false positives at one point two per cent, 110 tests.\n\n" +
    "And the reliability table is the finding, not a defect: half these tendencies do not persist. A scouting tool that can't tell you which of its numbers to trust is asking you to guess.\n\n" +
    "I am not claiming a time-saved figure. It hasn't been measured with a real staff.",
  );
}

/* ================================================================== */
/* 10 — Live demo                                                      */
/* ================================================================== */
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Product" });
  s.addText("Live demonstration", { placeholder: "title" });

  s.addImage({ path: shot("crop-draft-table.png"), x: 0.55, y: 1.3, w: 6.6, h: 4.27, objectName: "demo-draft" });
  s.addText("FEARLESS DRAFT BOARD — pick frequency, model delta, error and pool cost", {
    x: 0.55, y: 5.68, w: 6.6, h: 0.3, fontSize: 10.5, bold: true, charSpacing: 0.8, color: C.text2, isTextBox: true, margin: 0,
  });

  label(s, "What to watch, in order", { x: 7.5, y: 1.3, color: CYAN });
  const beats = [
    ["Radar", "Pyrewood's targeted bans: 25% to 83%, 100% confidence, held in 20 of 23 forward windows."],
    ["Regime chart", "The step and the dashed boundary. The review queue names the games either side of it."],
    ["Reliability", "First blood and grub majority come back as no signal. The tool says so."],
    ["Draft board", "Game three of a synthetic series: 20 champions already locked out, options ranked, pool cost priced."],
  ];
  beats.forEach(([head, body], i) => {
    const y = 1.62 + i * 1.08;
    card(s, { x: 7.5, y, w: 5.25, h: 0.96, name: `beat-${i}` });
    s.addText(String(i + 1), { x: 7.68, y: y + 0.16, w: 0.3, h: 0.3, fontSize: 13, bold: true, color: CYAN, fontFace: "Arial", isTextBox: true, margin: 0 });
    s.addText(head, { x: 8.08, y: y + 0.12, w: 4.5, h: 0.28, fontSize: 13.5, bold: true, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: 8.08, y: y + 0.42, w: 4.5, h: 0.48, fontSize: 11, color: C.text2, isTextBox: true, margin: 0 });
  });

  card(s, { x: 7.5, y: 6.05, w: 5.25, h: 0.62, name: "demo-note", fill: "101822" });
  s.addText(
    [
      { text: "Judges can run it: ", options: { bold: true, color: C.text1 } },
      { text: "driftline build && driftline serve", options: { fontFace: "Courier New", color: CYAN } },
    ],
    { x: 7.72, y: 6.22, w: 4.9, h: 0.3, fontSize: 11.5, isTextBox: true, margin: 0 },
  );
  s.addNotes(
    "Four beats, three minutes. Radar, regime chart, reliability, draft board.\n\n" +
    "It runs with no dataset: the synthetic generator means a judge can clone, build and serve in two commands and see every screen.",
  );
}

/* ================================================================== */
/* 11 — Future scope                                                   */
/* ================================================================== */
{
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "Evidence" });
  s.addText("Where it goes next", { placeholder: "title" });

  const now = [
    "Change-point detection across 7 macro and draft tendencies",
    "Walk-forward reliability tier on every claim",
    "Fearless pool depletion and series arc",
    "Live draft board with counterfactual option ranking",
    "Pre-specified window test for confirming a hypothesis",
    "Validation harness scoring the detector against ground truth",
  ];
  const next = [
    ["Positional macro mining", "The LoL feeds carry more than the event types used here. Warding and pathing would turn 'they changed' into 'they changed this rotation'.", "Needs a schema probe on the real dataset first — the repo ships one."],
    ["Live series mode", "GRID's Series Events API streams in play. The same detector would flag an in-series adaptation between games three and four.", "Requires Open Access credentials."],
    ["Cross-region priors", "Pooling LCK, LEC and LTA would sharpen the baseline each claim is scored against, and make a region's style measurable.", "The warehouse already holds the shape for it."],
  ];

  label(s, "Shipped and working today", { x: 0.55, y: 1.3, color: THEME.colors.accent2 });
  card(s, { x: 0.55, y: 1.62, w: 4.3, h: 3.3, name: "future-now" });
  bullets(s, now, { x: 0.75, y: 1.8, w: 3.95, h: 3.0, fontSize: 12.5, color: C.text1 });

  label(s, "Next, in order of value", { x: 5.25, y: 1.3, color: CYAN });
  next.forEach(([head, body, caveat], i) => {
    const y = 1.62 + i * 1.14;
    card(s, { x: 5.25, y, w: 7.5, h: 1.02, name: `future-${i}` });
    s.addText(head, { x: 5.45, y: y + 0.1, w: 7.1, h: 0.28, fontSize: 14, bold: true, color: C.text1, isTextBox: true, margin: 0 });
    s.addText(body, { x: 5.45, y: y + 0.38, w: 7.1, h: 0.36, fontSize: 11.5, color: C.text2, isTextBox: true, margin: 0 });
    s.addText(caveat, { x: 5.45, y: y + 0.74, w: 7.1, h: 0.24, fontSize: 10.5, color: "6FB9C4", italic: true, isTextBox: true, margin: 0 });
  });

  card(s, { x: 0.55, y: 5.15, w: 12.2, h: 1.1, name: "future-note", fill: "101822" });
  s.addText("What would make it a product rather than a prototype", { x: 0.8, y: 5.3, w: 11.7, h: 0.28, fontSize: 13, bold: true, color: C.text1, isTextBox: true, margin: 0 });
  s.addText(
    "A coaching staff using it for one split, and the reliability table recomputed on their own matches. The backtest already answers the only question that matters: did acting on this beat ignoring it? Pointed at real data, it answers that for a real team.",
    { x: 0.8, y: 5.6, w: 11.7, h: 0.55, fontSize: 12, color: C.text2, isTextBox: true, margin: 0 },
  );
  s.addNotes(
    "What's shipped is on the left and it all works. On the right, three extensions in order of value, each with the honest caveat about what it needs.\n\n" +
    "What would make this a product: a staff using it for a split, with the reliability table computed on their own matches.",
  );
}

/* ================================================================== */
/* 12 — Thank you                                                      */
/* ================================================================== */
pres.addSection({ title: "Closing" });
{
  const s = pres.addSlide({ masterName: "CLOSING", sectionTitle: "Closing" });
  s.addShape(pres.ShapeType.rect, { x: 0, y: 0, w: 13.33, h: 0.9, fill: { color: "0E1620" }, line: { color: "0E1620" }, objectName: "closing-top" });
  stepMark(s, 0.92, 1.5, 1.45);

  s.addText("Thank you", { placeholder: "title" });
  s.addText("Scout what changed, not what's average", { placeholder: "body" });

  s.addText(
    "Driftline is a working application, validated against ground truth, that tells a coach what moved, when it moved, and whether the claim has ever held up.",
    { x: 0.95, y: 4.45, w: 8.0, h: 0.8, fontSize: 14, color: C.text2, isTextBox: true, margin: 0 },
  );

  const links = [
    ["Repository", "github.com/lxyaverse/driftline"],
    ["Run it", "driftline build && driftline serve"],
    ["Read the method", "METHODOLOGY.md · AI_SHOWCASE.md · DATA_POLICY.md"],
  ];
  links.forEach(([head, value], i) => {
    const y = 5.35 + i * 0.52;
    s.addText(head.toUpperCase(), { x: 0.95, y, w: 1.9, h: 0.26, fontSize: 10, bold: true, charSpacing: 1.1, color: C.text2, isTextBox: true, margin: 0 });
    s.addText(value, { x: 2.9, y, w: 6.5, h: 0.26, fontSize: 12, color: CYAN, fontFace: "Courier New", isTextBox: true, margin: 0 });
  });

  card(s, { x: 9.5, y: 2.42, w: 3.3, h: 3.2, name: "closing-card", fill: "101822" });
  s.addText("WHAT IS IN THE BOX", { x: 9.72, y: 2.62, w: 2.9, h: 0.24, fontSize: 10, bold: true, charSpacing: 1.2, color: C.text2, isTextBox: true, margin: 0 });
  const facts = [
    ["5 of 6", "known shifts confirmed"],
    ["1.2%", "false positive rate"],
    ["110", "tests passing"],
    ["63 KB", "interface, gzipped"],
  ];
  facts.forEach(([v, l], i) => {
    const y = 3.08 + i * 0.6;
    s.addText(v, { x: 9.7, y, w: 1.1, h: 0.3, fontSize: 16, bold: true, color: CYAN, fontFace: "Arial", align: "right", isTextBox: true, margin: 0 });
    s.addText(l, { x: 10.92, y: y + 0.04, w: 1.75, h: 0.3, fontSize: 10.5, color: C.text2, isTextBox: true, margin: 0 });
  });

  s.addText("Cloud9 × JetBrains · Sky's The Limit Hackathon 2026", {
    x: 0.95, y: 0.3, w: 11.5, h: 0.3, fontSize: 12, bold: true, charSpacing: 1.2, color: C.text2, isTextBox: true, margin: 0,
  });
  s.addNotes(
    "Thank you.\n\n" +
    "Driftline: a working application, validated against ground truth, that tells a coach what moved, when, and whether the claim has ever held up.\n\n" +
    "Repository and run instructions on screen. Happy to take questions.",
  );
}

(async () => {
  const out = "/home/claude/driftline/deck/Driftline.pptx";
  await pres.writeFile({ fileName: out });
  await applyTheme(out, THEME);
  console.log("wrote", out);
})();
