"""
turns an analyzed game into one self-contained HTML page: board, eval bar,
scoresheet and a plain-language note for every move. no internet needed to view it.
"""

import functools
import html
import json
import os
import re

import chess


def _line(fen, reply):
    # "6. Nc3 Nf6 7. Bc4" -> one step per move, each with the board after it
    board, steps = chess.Board(fen), []
    for tok in reply.split():
        if tok.rstrip(".").isdigit():  # move numbers like "6." or "6..."
            continue
        n, white = board.fullmove_number, board.turn == chess.WHITE
        move = board.push_san(tok)
        steps.append({"san": tok, "n": n, "white": white, "uci": move.uci(), "fen": board.fen()})
    return steps


PIECES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pieces", "merida")


@functools.cache
def _pieces():
    """The merida set (Armando Hernandez Marroquin, GPLv2+, via lichess) as {"K": svg inner, "p": ...},
    the inside of each file so the page can wrap it in its own <svg>."""
    out = {}
    for color in "wb":
        for kind in "KQRBNP":
            with open(os.path.join(PIECES_DIR, color + kind + ".svg"), encoding="utf-8") as f:
                svg = f.read()
            inner = svg[svg.index(">", svg.index("<svg")) + 1:svg.rindex("</svg>")]
            # every file calls its gradient "a"; on one page they'd all point at the first one
            uid = "m" + color + kind
            inner = re.sub(r'id="a"', f'id="{uid}"', inner).replace("url(#a)", f"url(#{uid})")
            out[kind if color == "w" else kind.lower()] = inner
    return out


def _game_data(summary, reports, url, depth, cap, avatars, notes=None, overview=""):
    moves = []
    for m in reports:
        board = chess.Board(m.fen_before)
        board.push_uci(m.uci)
        moves.append({
            "n": m.move_number, "color": m.color, "san": m.san, "uci": m.uci,
            "best_san": m.best_san, "best_uci": m.best_uci, "label": m.label,
            "only": m.only_move, "sac": m.sacrifice, "book": m.book, "eval": m.eval_after,
            "wl": m.win_loss, "line": _line(board.fen(), m.reply),
            "reason": m.reason, "piece": m.reason_piece, "secs": m.seconds,
            "fen_before": m.fen_before, "fen": board.fen(),
        })
    return {
        **{k: summary[k] for k in ("white", "black", "result", "opening", "you")},
        "stats": {"white": summary["white_stats"], "black": summary["black_stats"]},
        "start": reports[0].fen_before if reports else chess.STARTING_FEN,
        "moves": moves,
        "url": url or "",
        "depth": depth,
        "cap": cap,
        "avatars": avatars or {},
        "pieces": _pieces(),
        "notes": {str(ply): n for ply, n in (notes or {}).items()},  # json keys are strings
        "overview": overview,
    }


# cap: the score cap from server.py, so the report knows when an eval means "winning"
# avatars: {"white": data-url, "black": data-url}, optional profile pictures
# notes: {ply: {"why": ..., "fix": ...}} written by the assistant; overview: its summary of what to work on
def render_html(summary, reports, cap, url=None, depth=None, avatars=None, notes=None, overview=""):
    data = json.dumps(_game_data(summary, reports, url, depth, cap, avatars, notes, overview))
    # player names come from the PGN, so they must not be able to close the <script> tag
    data = data.replace("<", "\\u003c")  # no "<" at all, so nothing in the data can end or confuse the <script>
    title = html.escape(f"{summary['white']} vs {summary['black']}")
    return TEMPLATE.replace("__TITLE__", title).replace("__DATA__", data)


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#171615">
<title>__TITLE__ - game review</title>
<style>
:root {
  color-scheme: dark;
  --bg: #171615; --line: #2e2c29; --raise: #22211f; --text: #f4f4f2; --muted: #a1a1a0;
  --sq-light: #dcd6c8; --sq-dark: #4e6b7e; --hl: rgba(255, 196, 64, .5);
  --best: #57c785; --good: #a1a1a0; --inaccuracy: #e9c046; --mistake: #f08a3c;
  --blunder: #ef5350; --only: #5fa8e8; --sac: #b48cf0; --book: #b8956a;
  --board: min(520px, calc(100vw - 60px));
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 15px/1.5 -apple-system, "SF Pro Text", "Segoe UI", system-ui, sans-serif;
  font-variant-numeric: tabular-nums; -webkit-font-smoothing: antialiased; }
main { max-width: 1100px; margin: 0 auto; padding: 28px 20px 48px; }
button { font: inherit; color: inherit; cursor: pointer; touch-action: manipulation; }
:focus-visible { outline: 2px solid var(--text); outline-offset: 2px; }

.top h1 { font-size: 22px; font-weight: 600; line-height: 1.3; margin: 0; text-wrap: balance; }
.top p { margin: 4px 0 0; color: var(--muted); }

/* player strips above and below the board, like any chess app */
.strip { display: flex; align-items: center; gap: 12px; height: 52px; margin-left: 20px; width: var(--board); }
.av { width: 36px; height: 36px; border-radius: 6px; background: var(--raise); border: 1px solid var(--line);
  display: grid; place-items: center; flex: none; }
.av { position: relative; }
.av svg { width: 30px; height: 30px; }
.av img { width: 100%; height: 100%; object-fit: cover; border-radius: 5px; display: block; }
.av .letter { width: 100%; height: 100%; border-radius: 5px; display: grid; place-items: center;
  font-weight: 600; font-size: 16px; color: #fff; }
.av i { position: absolute; right: -4px; bottom: -4px; width: 12px; height: 12px; border-radius: 50%;
  border: 2px solid var(--bg); }
.strip .who { min-width: 0; flex: 1; }
.strip .name { font-weight: 650; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.strip .tally { display: flex; gap: 8px; font: 13px var(--mono); color: var(--muted); }
.strip .tally .mk { margin-right: 1px; }
.strip .acc { text-align: right; flex: none; }
.strip .acc b { font-size: 20px; font-weight: 600; }
.strip .acc span { display: block; font-size: 11px; color: var(--muted); margin-top: -2px; }

.layout { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 36px; margin-top: 20px; align-items: start; }
.left { display: flex; gap: 10px; }
.evalbar { width: 8px; height: var(--board); border-radius: 0; overflow: hidden; background: #333;
  display: flex; flex-direction: column-reverse; }
.evalbar.flipped { flex-direction: column; }
.evalbar .fill { background: var(--text); transition: height .3s ease-out; }
.board { width: var(--board); height: var(--board); position: relative; border-radius: 0; overflow: hidden;
  user-select: none; }
.squares { display: grid; grid-template-columns: repeat(8, 1fr); width: 100%; height: 100%; }
.sq { position: relative; }
.sq.light { background: var(--sq-light); } .sq.dark { background: var(--sq-dark); }
.sq.hl::after { content: ""; position: absolute; inset: 0; background: var(--hl); }
.coord { position: absolute; font-size: 10px; font-weight: 700; z-index: 1; }
.coord.rank { top: 2px; left: 4px; } .coord.file { bottom: 1px; right: 4px; }
.light .coord { color: var(--sq-dark); } .dark .coord { color: var(--sq-light); }
.layer { position: absolute; inset: 0; pointer-events: none; }
.piece { position: absolute; width: 12.5%; height: 12.5%; }
.piece svg { width: 100%; height: 100%; display: block; }
/* the mark sits on the top-right corner of the square the piece landed on */
.badge { position: absolute; transform: translateX(-100%); z-index: 2; padding: 1px 5px 2px;
  font: 700 calc(var(--board) / 30) var(--mono); line-height: 1.1; border-bottom-left-radius: 3px; }
.arrows { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }

/* one bar under the board, like a media player */
.nav { display: flex; margin: 8px 0 0 20px; width: var(--board); }
.nav button { flex: 1; height: 42px; background: none; border: 0; border-radius: 2px; color: var(--muted);
  display: grid; place-items: center; white-space: nowrap; transition: background .15s; }
.nav button:hover { background: var(--raise); color: var(--text); }
.nav .wide { flex: 2.4; font-weight: 600; font-size: 14px; color: var(--text);
  text-decoration: underline 1px; text-underline-offset: 4px; }
button:active { transform: translateY(1px); }
svg.i { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 2;
  stroke-linecap: round; stroke-linejoin: round; }

/* the coach's note for the current move, headed by whoever played it */
.note { min-height: 230px; padding-top: 52px; }
.note .head { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; }
.note .head .av { width: 40px; height: 40px; }
.note .nsan { font-size: 22px; font-weight: 600; line-height: 1.2; }
.note .chip { font-size: 14px; font-weight: 600; margin-left: 10px; letter-spacing: 0; }
.note .meta { font-size: 13px; color: var(--muted); }
.note .coach { font-size: 13px; color: var(--muted); padding-bottom: 10px; margin-bottom: 14px; border-bottom: 1px solid var(--line); }
.explainbtn { margin: 4px 0 10px; padding: 7px 12px; background: var(--raise); border: 1px solid var(--line);
  border-radius: 4px; font-size: 14px; font-weight: 600; }
.explainbtn:hover { border-color: var(--muted); }
.note .steptext { font-size: 17px; line-height: 1.5; min-height: 3em; }
.stepnav { display: flex; gap: 8px; margin-top: 12px; }
.stepnav button { padding: 7px 16px; background: none; border: 1px solid var(--line); border-radius: 4px; font-size: 14px; }
.stepnav button.primary { background: var(--text); color: #000; border-color: var(--text); font-weight: 600; }
.stepnav button:disabled { opacity: .35; cursor: default; }
.note .fix { padding-left: 12px; border-left: 2px solid var(--line); }
.note .fix b { font-weight: 600; }
.note p { margin: 8px 0; max-width: 48ch; line-height: 1.55; }
.note p.dim { color: var(--muted); font-size: 14px; }
.mv { background: none; border: 0; padding: 0 2px; font-weight: 650; color: var(--text);
  text-decoration: underline dotted #8a8a89; text-underline-offset: 4px; }
.mv:hover { text-decoration: underline solid var(--text); }
.mv.on { background: var(--text); color: #000; border-radius: 3px; text-decoration: none; }

.moves { margin-top: 18px; border-top: 1px solid var(--line); padding-top: 8px;
  max-height: calc(var(--board) - 130px); min-height: 140px; overflow-y: auto; }
.row { display: grid; grid-template-columns: 36px 1fr 1fr; }
.mnum { color: #6b6b6a; font: 13px var(--mono); align-self: center; }
.move { background: none; border: 0; text-align: left; padding: 3px 10px; border-radius: 2px; font: 14px var(--mono); }
.move:hover { background: var(--raise); }
.move.active { background: var(--text); color: #000; }
.move.active .mk { color: #000 !important; }
.mk { font-family: var(--mono); font-weight: 700; }
.move.book { color: var(--book); }
.move.book.active { color: #000; }

/* one bar per move: up = good for white, down = good for black */
.timeline { margin-top: 32px; }
.bars { display: flex; align-items: stretch; height: 96px; gap: 2px; cursor: pointer; position: relative; }
.bars::before { content: ""; position: absolute; left: 0; right: 0; top: 50%; border-top: 1px solid var(--line); }
.bar { flex: 1; position: relative; min-width: 2px; background: none; border: 0; padding: 0; border-radius: 2px; }
.bar i { position: absolute; left: 0; right: 0; border-radius: 1px; background: #4a4a49; }
.bar.w i { background: #bdbdbb; }
.bar.on, .bar:hover { background: var(--raise); }
.bar.on i { box-shadow: 0 0 0 1px var(--text); }
.plan { margin-top: 40px; max-width: 640px; }
.plan h2 { font-size: 18px; font-weight: 600; margin: 0 0 4px; }
.plan .dim { color: var(--muted); }
.plan .overview { font-size: 16px; margin: 12px 0 4px; max-width: 60ch; }
.plan .habit { padding: 16px 0; border-bottom: 1px solid var(--line); }
.plan h3 { font-size: 15px; font-weight: 600; margin: 0 0 4px; }
.plan h3 .dim { font-weight: 400; }
.plan p { margin: 4px 0; line-height: 1.55; }
.plan .where { font-size: 14px; color: var(--muted); }
footer { margin-top: 32px; font-size: 12px; color: #6b6b6a; }
footer a { color: var(--muted); }

@media (max-width: 900px) {
  .layout { grid-template-columns: 1fr; }
  .note { padding-top: 0; }
  .note .san { font-size: 48px; }
  .moves { max-height: 300px; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; }
}
</style>
</head>
<body>
<main>
  <header class="top"><h1 id="headline"></h1><p id="sub"></p></header>

  <section class="layout">
    <div>
      <div class="strip" id="stripTop"></div>
      <div class="left">
        <div class="evalbar" id="evalbar" aria-hidden="true"><div class="fill" id="evalfill"></div></div>
        <div class="board" id="board" role="img" aria-label="Chess board">
          <div class="squares" id="squares"></div>
          <div class="layer" id="pieces"></div>
          <svg class="arrows" id="arrows" viewBox="0 0 8 8"></svg>
          <div class="layer" id="badges"></div>
        </div>
      </div>
      <div class="strip" id="stripBottom"></div>
      <div class="nav">
        <button id="first" aria-label="Start of the game"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6v12M18 6l-7 6 7 6"/></svg></button>
        <button id="prev" aria-label="Previous move"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg></button>
        <button id="next" aria-label="Next move"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></button>
        <button id="last" aria-label="End of the game"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M18 6v12M6 6l7 6-7 6"/></svg></button>
        <button class="wide" id="nextMistake">Next mistake</button>
        <button id="flip" aria-label="Flip the board" title="Flip the board"><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4v16m0 0l-3-3m3 3l3-3M17 20V4m0 0l-3 3m3-3l3 3"/></svg></button>
      </div>
    </div>

    <div>
      <div class="note" id="note" aria-live="polite"></div>
      <div class="moves" id="moves"></div>
    </div>
  </section>

  <section class="timeline">
    <div class="bars" id="bars" title="Click a bar to jump to that move"></div>
  </section>
  <section class="plan" id="plan"></section>
  <footer id="footer"></footer>
</main>

<script type="application/json" id="data">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById("data").textContent);
const M = D.moves;
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

// mark: the symbol chess books print after a move
const KINDS = {
  book:       { name: "Book move",  color: "var(--book)",       mark: "" },
  best:       { name: "Best move",  color: "var(--best)",       mark: "" },
  good:       { name: "Good move",  color: "var(--good)",       mark: "" },
  inaccuracy: { name: "Inaccuracy", color: "var(--inaccuracy)", mark: "?!" },
  mistake:    { name: "Mistake",    color: "var(--mistake)",    mark: "?" },
  blunder:    { name: "Blunder",    color: "var(--blunder)",    mark: "??" },
  only:       { name: "Only move",  color: "var(--only)",       mark: "!" },
  sac:        { name: "Sacrifice",  color: "var(--sac)",        mark: "!!" },
};
const BAD = ["inaccuracy", "mistake", "blunder"];
const kind = m => m.book ? "book" : m.sac ? "sac" : m.only ? "only" : m.label;

// each player's usual time per move (median, skipping book moves), to spot rushed mistakes
const usual = {};
for (const c of ["white", "black"]) {
  const s = M.filter(m => m.color === c && !m.book && m.secs != null).map(m => m.secs).sort((a, b) => a - b);
  usual[c] = s.length ? s[Math.floor(s.length / 2)] : null;
}
// shortcut: "rushed" is a fixed rule (under half your usual time, and under 10s), not a model of the position
const rushed = m => BAD.includes(kind(m)) && m.secs != null && usual[m.color] != null &&
  m.secs < Math.min(10, Math.max(2, usual[m.color] / 2));
const dur = s => s < 60 ? Math.round(s) + "s" : Math.floor(s / 60) + "m " + Math.round(s % 60) + "s";

let ply = 0, flipped = D.you === "black", showBetter = false;
let walk = -1;  // which step of the "Explain" walk-through is showing, -1 for none
let step = -1;  // which move of the reply line is on the board, -1 for none

// ---- helpers ----
const sqIndex = name => (name.charCodeAt(0) - 97) + (Number(name[1]) - 1) * 8;
function xy(sq) {
  const f = sq % 8, r = Math.floor(sq / 8);
  return flipped ? [7 - f, r] : [f, 7 - r];
}
function parseFen(fen) {
  const out = [];
  fen.split(" ")[0].split("/").forEach((row, i) => {
    let f = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) { f += Number(ch); continue; }
      out.push({ sq: (7 - i) * 8 + f, p: ch });
      f++;
    }
  });
  return out;
}
function whiteShare(cp) {  // squash big evals so small edges still show
  return 50 + 50 * (2 / (1 + Math.exp(-0.004 * cp)) - 1);
}
function evalText(cp) {
  const sign = cp > 0 ? "+" : cp < 0 ? "−" : "";
  return sign + (Math.abs(cp) >= D.cap ? "10" : (Math.abs(cp) / 100).toFixed(1));
}
function evalWords(cp) {
  if (Math.abs(cp) >= D.cap) return (cp > 0 ? "White" : "Black") + " is winning";
  if (Math.abs(cp) < 30) return "The position is equal";
  return (cp > 0 ? "White" : "Black") + " is better by " + (Math.abs(cp) / 100).toFixed(1) + " pawns";
}
const moveNo = m => m.n + (m.color === "white" ? ". " : "\u2026 ");
const plural = (n, one, many) => n + " " + (n === 1 ? one : many);

// ---- drawn once ----
function drawSquares() {
  const box = $("squares");
  box.textContent = "";
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) {
    const f = flipped ? 7 - x : x, r = flipped ? y : 7 - y;
    const s = el("div", "sq " + ((f + r) % 2 ? "light" : "dark"));
    s.dataset.sq = r * 8 + f;
    if (x === 0) s.append(el("span", "coord rank", String(r + 1)));
    if (y === 7) s.append(el("span", "coord file", "abcdefgh"[f]));
    box.append(s);
  }
  $("evalbar").classList.toggle("flipped", flipped);
  // whoever sits at the bottom of the board gets the bottom strip
  $("stripTop").replaceChildren(...strip(flipped ? "white" : "black"));
  $("stripBottom").replaceChildren(...strip(flipped ? "black" : "white"));
}

function avatar(side) {
  const av = el("div", "av");
  const pic = D.avatars[side];
  if (pic && pic.startsWith("data:image/")) {
    const img = el("img");
    img.src = pic; img.alt = ""; img.width = 40; img.height = 40;
    av.append(img);
  } else {  // no Chess.com picture: their first letter on a colour made from their name
    const name = D[side] || "?";
    let hue = 0;
    for (const ch of name) hue = (hue * 31 + ch.charCodeAt(0)) % 360;
    const l = el("div", "letter", name[0].toUpperCase());
    l.style.background = "hsl(" + hue + " 32% 34%)";
    av.append(l);
  }
  const dot = el("i");  // which colour they played
  dot.style.background = side === "white" ? "#f4f4f2" : "#3a3a39";
  av.append(dot);
  return av;
}

function strip(side) {
  const s = D.stats[side] || {};
  const av = avatar(side);
  const name = el("div", "name", D[side]);
  // one small badge per kind with its count, e.g. (??) 1  (?!) 4; zeros are left out
  const tally = el("div", "tally");
  for (const [k, n, one, many] of [["blunder", s.blunders, "blunder", "blunders"], ["mistake", s.mistakes, "mistake", "mistakes"],
      ["inaccuracy", s.inaccuracies, "inaccuracy", "inaccuracies"], ["sac", s.sacrifices, "good sacrifice", "good sacrifices"]]) {
    if (!n) continue;
    const item = el("span", null, String(n));
    item.title = plural(n, one, many);
    item.prepend(markSpan(k));
    tally.append(item);
  }
  if (!tally.children.length) tally.textContent = "No mistakes";
  const who = el("div", "who");
  who.append(name, tally);
  const acc = el("div", "acc");
  acc.append(el("b", null, s.accuracy != null ? Math.round(s.accuracy) + "%" : "-"), el("span", null, "accuracy"));
  return [av, who, acc];
}

function drawHeader() {
  const winner = { "1-0": "white", "0-1": "black" }[D.result];
  const Side = c => c === "white" ? "White" : "Black";
  let line;
  if (D.result === "1/2-1/2") line = D.you ? "Draw with " + Side(D.you) : "Draw";
  else if (!winner) line = "Unfinished game";
  else if (D.you) line = (winner === D.you ? "You won with " : "You lost with ") + Side(D.you);
  else line = Side(winner) + " won";
  $("headline").textContent = line;
  $("sub").textContent = D.opening || "";
}

function markSpan(k) {
  const s = el("span", "mk", KINDS[k].mark);
  s.style.color = KINDS[k].color;
  return s;
}

function drawMoveList() {
  const box = $("moves");
  M.forEach((m, i) => {
    let row = box.lastElementChild;
    if (m.color === "white" || !row) {
      row = el("div", "row");
      row.append(el("span", "mnum", m.n + "."), el("span"), el("span"));
      box.append(row);
    }
    const k = kind(m);
    const b = el("button", "move" + (m.book ? " book" : ""), m.san);
    b.dataset.ply = i + 1;
    if (KINDS[k].mark) b.append(markSpan(k));
    b.setAttribute("aria-label", moveNo(m) + m.san + ", " + KINDS[k].name);
    b.onclick = () => go(i + 1);
    row.children[m.color === "white" ? 1 : 2].replaceWith(b);
  });
}

function drawTimeline() {
  const box = $("bars");
  M.forEach((m, i) => {
    const k = kind(m);
    const b = el("button", "bar" + (m.eval >= 0 ? " w" : ""));
    b.dataset.ply = i + 1;
    b.setAttribute("aria-label", moveNo(m) + m.san + ", " + KINDS[k].name);
    const h = Math.max(2, Math.abs(whiteShare(m.eval) - 50));  // % of the strip's height
    const bar = el("i");
    bar.style.height = h + "%";
    bar.style[m.eval >= 0 ? "bottom" : "top"] = "50%";
    // colour only your own big moments, so your mistakes stand out
    const yours = D.you == null || m.color === D.you;
    if (yours && !["best", "good", "inaccuracy"].includes(k)) bar.style.background = KINDS[k].color;
    b.append(bar);
    b.onclick = () => go(i + 1);
    box.append(b);
  });
}

// the end-of-game summary: your mistakes grouped by the habit that would fix them
function drawPlan() {
  if (!D.you) return;
  const box = $("plan");
  const bad = M.map((m, i) => [m, i + 1]).filter(([m]) => m.color === D.you && BAD.includes(kind(m)));
  box.append(el("h2", null, "What to work on"));
  if (!bad.length) {
    box.append(el("p", null, "Nothing to fix in this game. Every move held up."));
    if (D.overview) box.append(el("p", "overview", D.overview));
    return;
  }

  // shortcut: phases by move number, not by what's left on the board
  const phase = n => n <= 10 ? "opening" : n <= 30 ? "middlegame" : "endgame";
  const count = {};
  bad.forEach(([m]) => count[phase(m.n)] = (count[phase(m.n)] || 0) + 1);
  const worst = Object.keys(count).sort((a, b) => count[b] - count[a])[0];
  const acc = D.stats[D.you] && D.stats[D.you].accuracy;
  box.append(el("p", "dim", (acc != null ? "You played at " + Math.round(acc) + "% accuracy. " : "") +
    "Most of your mistakes came in the " + worst + "."));
  if (D.overview) box.append(el("p", "overview", D.overview));

  const fast = bad.filter(([m]) => rushed(m));
  if (fast.length) {
    const item = el("div", "habit");
    const h = el("h3", null, "Moving too fast ");
    h.append(el("span", "dim", "\u00d7" + fast.length));
    const where = el("p", "where");
    where.append(fast.length === 1 ? "Move " : "Moves ");
    fast.forEach(([m, p], i) => {
      const b = mv(moveNo(m) + m.san, false, () => { go(p); window.scrollTo({ top: 0, behavior: "smooth" }); });
      b.append(markSpan(kind(m)));
      where.append(i ? ", " : "", b, " in " + dur(m.secs));
    });
    item.append(h, where, el("p", null, "Your usual move took " + dur(usual[D.you]) + ". " +
      "When your opponent's last move was a capture, a check or a threat, take a few extra seconds before you answer."));
    box.append(item);
  }

  for (const reason of ["allows_mate", "missed_mate", "hangs", "missed_material", ""]) {
    const group = bad.filter(([m]) => (m.reason || "") === reason);
    if (!group.length) continue;
    const item = el("div", "habit");
    const h = el("h3", null, HABITS[reason].title + " ");
    h.append(el("span", "dim", "×" + group.length));
    const where = el("p", "where");
    where.append(group.length === 1 ? "Move " : "Moves ");
    group.forEach(([m, p], i) => {
      const b = mv(moveNo(m) + m.san, false, () => { go(p); window.scrollTo({ top: 0, behavior: "smooth" }); });
      b.append(markSpan(kind(m)));
      where.append(i ? ", " : "", b);
    });
    item.append(h, where, el("p", null, HABITS[reason].tip));
    box.append(item);
  }
}

function drawFooter() {
  const site = /^https:\/\/www\.chess\.com\//.test(D.url) ? "Chess.com"
             : /^https:\/\/lichess\.org\/[A-Za-z0-9]+$/.test(D.url) ? "Lichess" : null;
  if (!site) return;
  const a = el("a", null, "Open on " + site);
  a.href = D.url; a.target = "_blank"; a.rel = "noopener";
  $("footer").append(a);
}

// ---- redrawn every move ----
function drawBoard(animate) {
  const m = M[ply - 1];
  const shown = m && step >= 0 ? m.line[step] : null;
  const f = m && walk >= 0 ? frames(m)[walk] : null;
  const fen = f ? f.fen : !m ? D.start : shown ? shown.fen : showBetter ? m.fen_before : m.fen;
  const pieces = $("pieces"), badges = $("badges");
  pieces.textContent = ""; badges.textContent = ""; $("arrows").textContent = "";
  document.querySelectorAll(".sq.hl").forEach(s => s.classList.remove("hl"));

  for (const { sq, p } of parseFen(fen)) {
    const d = el("div", "piece");
    const [x, y] = xy(sq);
    d.style.left = x * 12.5 + "%"; d.style.top = y * 12.5 + "%";
    d.dataset.sq = sq;
    d.innerHTML = '<svg viewBox="0 0 50 50">' + D.pieces[p] + "</svg>";  // our own bundled piece files, not user input
    pieces.append(d);
  }
  if (!m) return;
  if (f) {
    if (f.hl) for (const sq of [f.hl.slice(0, 2), f.hl.slice(2, 4)])
      document.querySelector('.sq[data-sq="' + sqIndex(sq) + '"]').classList.add("hl");
    (f.arrows || []).forEach(([uci, color]) => arrow(uci, color));
    if (animate && f.hl) slide(sqIndex(f.hl.slice(0, 2)), sqIndex(f.hl.slice(2, 4)), ".45s");
    return;
  }

  if (shown) {
    for (const sq of [shown.uci.slice(0, 2), shown.uci.slice(2, 4)])
      document.querySelector('.sq[data-sq="' + sqIndex(sq) + '"]').classList.add("hl");
    return;
  }
  if (showBetter) {
    arrow(m.uci, "#ef5350");
    arrow(m.best_uci, "#57c785");
    return;
  }
  const from = sqIndex(m.uci.slice(0, 2)), to = sqIndex(m.uci.slice(2, 4));
  for (const sq of [from, to]) document.querySelector('.sq[data-sq="' + sq + '"]').classList.add("hl");

  const [x, y] = xy(to);
  const b = el("div", "badge");
  b.style.left = (x + 1) * 12.5 + "%"; b.style.top = y * 12.5 + "%";
  const [fill, mark] = BADGE[kind(m)];
  b.textContent = mark; b.style.background = fill; b.style.color = kind(m) === "inaccuracy" ? "#1a1a1a" : "#fff";
  badges.append(b);
  if (animate) slide(from, to, ".18s");
}

// tab colour and text for the mark on the board
const BADGE = {
  book: ["#b8956a", "book"], best: ["#57c785", "\u2713"], good: ["#8f8f8e", "\u2713"], inaccuracy: ["#e9c046", "?!"],
  mistake: ["#f08a3c", "?"], blunder: ["#ef5350", "??"], only: ["#5fa8e8", "!"], sac: ["#b48cf0", "!!"],
};
function arrow(uci, color) {
  const [fx, fy] = xy(sqIndex(uci.slice(0, 2))), [tx, ty] = xy(sqIndex(uci.slice(2, 4)));
  const ns = "http://www.w3.org/2000/svg";
  const dx = tx - fx, dy = ty - fy, len = Math.hypot(dx, dy), ux = dx / len, uy = dy / len;
  const x1 = fx + .5, y1 = fy + .5, x2 = tx + .5 - ux * .32, y2 = ty + .5 - uy * .32;
  const line = document.createElementNS(ns, "line");
  Object.entries({ x1, y1, x2, y2, stroke: color, "stroke-width": .17, "stroke-linecap": "round", opacity: .9 })
    .forEach(([a, v]) => line.setAttribute(a, v));
  const head = document.createElementNS(ns, "polygon");
  const px = -uy, py = ux, hx = tx + .5 - ux * .05, hy = ty + .5 - uy * .05;
  head.setAttribute("points", [hx, hy, x2 + px * .26, y2 + py * .26, x2 - px * .26, y2 - py * .26].join(" "));
  head.setAttribute("fill", color); head.setAttribute("opacity", .9);
  $("arrows").append(line, head);
}

function drawEval() {
  const cp = ply === 0 ? 0 : showBetter ? (ply > 1 ? M[ply - 2].eval : 0) : M[ply - 1].eval;
  $("evalfill").style.height = whiteShare(cp) + "%";
  $("evalbar").title = evalText(cp);
}

function explain(m, k) {
  const who = m.color === D.you ? "you" : m.color === "white" ? "White" : "Black";
  if (k === "book") return "A known opening move. Players have tested it in thousands of games" +
                          (D.opening ? ", and it's part of the " + D.opening + "." : ".");
  if (k === "best") return "This is the move the engine would play.";
  if (k === "good") return "Almost as good as the engine's choice.";
  if (k === "only") return "The only move that holds here. Everything else was much worse.";
  if (k === "sac") return "Material is given up on purpose, and the engine agrees it's worth it.";
  const whose = who === "you" ? "your" : who + "'s";
  return "This lowers " + whose + " chance of winning by about " + Math.max(1, Math.round(m.wl * 100)) + "%.";
}

// what the coach says about a bad move: what went wrong, and the habit that stops it happening again
const HABITS = {
  allows_mate: { title: "Missing your opponent's mating threats",
    tip: "Before every move, look at each check your opponent could give next. If one of them ends in mate, deal with it first." },
  missed_mate: { title: "Missing checkmates",
    tip: "When the enemy king has few defenders, try every check before anything else. Checks are the easiest moves to calculate." },
  hangs: { title: "Leaving pieces where they can be taken",
    tip: "Before you let go of a piece, ask what your opponent can capture next. If a piece has more attackers than defenders, move it or defend it." },
  missed_material: { title: "Missing free material",
    tip: "Every move, look at all the captures you have before your own plan. Pieces left undefended are the easiest wins in chess." },
  "": { title: "Weaker moves in quiet positions",
    tip: "When nothing is under attack, find your worst-placed piece and give it a better square instead of making a waiting move." },
};

const noteFor = m => D.notes[String(M.indexOf(m) + 1)] || {};

function coachSays(m, k) {
  const why = noteFor(m).why;
  if (why) return [why + " Better was ",
    mv(m.best_san, showBetter, () => { showBetter = !showBetter; step = -1; render(false); }), "."];
  const Side = c => c === "white" ? "White" : "Black";
  const mine = m.color === D.you;
  const Who = mine ? "You" : Side(m.color), whose = mine ? "your" : Side(m.color) + "'s";
  const opp = mine ? Side(m.color === "white" ? "black" : "white") : (D.you ? "you" : Side(m.color === "white" ? "black" : "white"));
  const best = () => mv(m.best_san, showBetter, () => { showBetter = !showBetter; step = -1; render(false); });
  const pct = " That drops " + whose + " winning chance by about " + Math.max(1, Math.round(m.wl * 100)) + "%.";
  if (m.reason === "allows_mate") return ["This lets " + opp + " force checkmate. Better was ", best(), "."];
  if (m.reason === "missed_mate") return [Who + " had a forced checkmate here, starting with ", best(), "."];
  if (m.reason === "hangs") return ["This leaves " + whose + " " + m.piece + " where it can be taken." + pct + " Better was ", best(), "."];
  if (m.reason === "missed_material") return [Who + " could have won a " + m.piece + " with ", best(), " instead." + pct];
  if (k === "inaccuracy") return ["Not a disaster, but ", best(), " was more useful here." + pct];
  return [pct.trim() + " Better was ", best(), "."];
}

// a move you can click to see on the board
function mv(text, on, onclick) {
  const b = el("button", "mv" + (on ? " on" : ""), text);
  b.onclick = onclick;
  return b;
}

// the "Explain" walk-through: the move, what it allows, each reply, then the better move
const PIECE = { p: "pawn", n: "knight", b: "bishop", r: "rook", q: "queen", k: "king" };
function frames(m) {
  const Side = c => c === "white" ? "White" : "Black";
  const name = c => c === D.you ? "You" : Side(c);
  const other = m.color === "white" ? "black" : "white";
  const whose = c => c === D.you ? "your" : Side(c) + "'s";
  const out = [{ fen: m.fen_before, arrows: [[m.uci, "#ef5350"]], text: name(m.color) + " played " + m.san + "." }];

  const after = {
    hangs: "Now " + whose(m.color) + " " + m.piece + " can be taken. Watch what " + name(other) + " does next.",
    allows_mate: "Now " + name(other) + " has a forced checkmate. Watch how it goes.",
    missed_mate: "This misses a checkmate. Here is how the game goes instead.",
    missed_material: "This misses a free " + m.piece + ". Here is how the game goes instead.",
  }[m.reason] || "This gives " + name(other) + " the better game. Watch what " + name(other) + " does next.";
  out.push({ fen: m.fen, hl: m.uci, text: noteFor(m).why || after });

  m.line.forEach((s, i) => {
    const prev = i ? m.line[i - 1].fen : m.fen;
    const mover = s.white ? "white" : "black";
    const hit = parseFen(prev).find(p => p.sq === sqIndex(s.uci.slice(2, 4)));
    let text = name(mover) + " play" + (mover === D.you ? " " : "s ") + s.san;
    if (hit) text += ", taking " + whose(mover === "white" ? "black" : "white") + " " + PIECE[hit.p.toLowerCase()];
    else if (s.san.includes("x")) text += ", taking a pawn";  // en passant lands on an empty square
    text += s.san.endsWith("#") ? ". Checkmate." : s.san.includes("+") ? " with check." : ".";
    out.push({ fen: s.fen, hl: s.uci, text });
  });

  const why = m.reason === "missed_mate" ? ", which starts a forced checkmate"
            : m.reason === "missed_material" ? ", winning the " + m.piece
            : m.reason === "hangs" ? ", which keeps everything safe" : "";
  out.push({ fen: m.fen_before, arrows: [[m.best_uci, "#57c785"]],
             text: "Instead, " + m.best_san + " was better" + why + "." });
  return out;
}

// slide the piece now on `to` in from `from`
function slide(from, to, time) {
  const piece = $("pieces").querySelector('[data-sq="' + to + '"]');
  if (!piece) return;
  const [fx, fy] = xy(from), [tx, ty] = xy(to);
  piece.style.transform = "translate(" + (fx - tx) * 100 + "%," + (fy - ty) * 100 + "%)";
  piece.getBoundingClientRect();
  piece.style.transition = "transform " + time + " ease-in-out";
  piece.style.transform = "";
}

// the walk-through plays itself, one step every couple of seconds, until it ends or you take over
let timer = null, playing = false;
function play(on) {
  clearTimeout(timer);
  playing = on;
  if (!on || walk < 0) return;
  if (walk >= frames(M[ply - 1]).length - 1) { playing = false; return render(false); }
  timer = setTimeout(() => { walk++; render(true); play(true); }, 2400);
}

function drawExplain(c, m) {
  const all = frames(m), f = all[walk];
  c.append(el("div", "coach", "Explain, step " + (walk + 1) + " of " + all.length));
  c.append(el("p", "steptext", f.text));
  const nav = el("div", "stepnav");
  const end = walk === all.length - 1;
  const pause = el("button", null, playing ? "Pause" : end ? "Replay" : "Play");
  const back = el("button", null, "Back"), next = el("button", "primary", end ? "Done" : "Next");
  back.disabled = walk === 0;
  pause.onclick = () => { if (end && !playing) { walk = 0; render(false); } play(!playing); render(false); };
  back.onclick = () => { play(false); walk--; render(false); };
  next.onclick = () => { play(false); walk = end ? -1 : walk + 1; render(!end); };
  nav.append(pause, back, next);
  c.append(nav);
}

function drawNote() {
  const c = $("note");
  c.textContent = "";
  if (ply && walk >= 0) return drawExplain(c, M[ply - 1]);
  if (ply === 0) {
    const p = el("p");
    p.append("Use the arrow keys or click any move. Your mistakes are marked ?!, ? and ??. ",
             mv("Jump to the first one", false, nextMistake), ".");
    c.append(p);
    return;
  }
  const m = M[ply - 1], k = kind(m), info = KINDS[k];
  const bad = BAD.includes(k) && m.best_san !== m.san;

  c.append(el("div", "coach", "Analysis"));
  const head = el("div", "head"), title = el("div");
  const san = el("span", "nsan", m.san);
  if (info.mark) san.append(markSpan(k));
  const chip = el("span", "chip", info.name);
  chip.style.color = info.color;
  title.append(san, chip,
    el("div", "meta", "Move " + m.n + (m.secs != null ? ", took " + dur(m.secs) : "")));
  head.append(avatar(m.color), title);
  c.append(head);

  const say = el("p");
  if (bad) say.append(...coachSays(m, k)); else say.append(explain(m, k));
  c.append(say);
  if (bad) {
    const b = el("button", "explainbtn", "Explain");
    b.onclick = () => { walk = 0; step = -1; showBetter = false; play(true); render(false); };
    c.append(b);
  }
  if (bad && (D.you == null || m.color === D.you)) {
    const fix = el("p", "fix");
    fix.append(el("b", null, "How to fix it: "),
      (rushed(m) ? "You played this in " + dur(m.secs) + ", well under your usual " + dur(usual[m.color]) +
        ". This was a moment to slow down. " : "") + (noteFor(m).fix || HABITS[m.reason || ""].tip));
    c.append(fix);
  }

  if (m.line.length) {
    const p = el("p");
    p.append(!bad ? "Play continues " : m.color === D.you ? "They punish it with " : D.you ? "You can punish it with " : "The punishment is ");
    m.line.forEach((s, i) => {
      const label = (s.white ? s.n + ". " : i === 0 ? s.n + "\u2026 " : "") + s.san;
      p.append(mv(label, step === i, () => { step = step === i ? -1 : i; showBetter = false; render(false); }), " ");
    });
    c.append(p);
  } else {
    c.append(el("p", "dim", "That was the last move of the game."));
  }

  const before = ply > 1 ? M[ply - 2].eval : null;
  const swing = before != null && Math.abs(before - m.eval) >= 50;
  c.append(el("p", "dim", (swing ? "Before this move: " + evalWords(before) + ". Now: " : "") + evalWords(m.eval) + "."));
}

function render(animate) {
  drawBoard(animate);
  drawEval();
  drawNote();
  document.querySelectorAll(".move.active, .bar.on").forEach(b => b.classList.remove("active", "on"));
  const active = document.querySelector('.move[data-ply="' + ply + '"]');
  if (active) { active.classList.add("active"); active.scrollIntoView({ block: "nearest" }); }
  const bar = document.querySelector('.bar[data-ply="' + ply + '"]');
  if (bar) bar.classList.add("on");
  $("board").setAttribute("aria-label", ply ? "Board after " + moveNo(M[ply - 1]) + M[ply - 1].san : "Starting position");
}

function go(target) {
  target = Math.max(0, Math.min(M.length, target));
  const animate = target === ply + 1;
  ply = target; showBetter = false; step = -1; walk = -1; play(false);
  render(animate);
}

function nextMistake() {
  const mine = m => D.you == null || m.color === D.you;
  const hit = i => BAD.includes(kind(M[i])) && mine(M[i]);
  for (let i = ply; i < M.length; i++) if (hit(i)) return go(i + 1);
  for (let i = 0; i < ply; i++) if (hit(i)) return go(i + 1);  // wrap around to the first one
}

$("first").onclick = () => go(0);
$("prev").onclick = () => go(ply - 1);
$("next").onclick = () => go(ply + 1);
$("last").onclick = () => go(M.length);
$("nextMistake").onclick = nextMistake;
$("flip").onclick = () => { flipped = !flipped; drawSquares(); render(false); };
document.addEventListener("keydown", e => {
  if (walk >= 0 && ply) {  // while explaining, the arrow keys walk the steps
    const last = frames(M[ply - 1]).length - 1;
    const to = { ArrowLeft: walk - 1, ArrowRight: walk + 1, Escape: -1 }[e.key];
    if (to !== undefined) { e.preventDefault(); play(false); walk = to > last ? -1 : Math.max(e.key === "Escape" ? -1 : 0, to); render(false); }
    return;
  }
  if (e.key === "Escape" && (step >= 0 || showBetter)) { step = -1; showBetter = false; render(false); return; }
  const keys = { ArrowLeft: ply - 1, ArrowRight: ply + 1, Home: 0, End: M.length };
  if (e.key in keys) { e.preventDefault(); go(keys[e.key]); }
});

drawHeader();
drawSquares();
drawMoveList();
drawTimeline();
drawPlan();
drawFooter();
render(false);
</script>
</body>
</html>
"""
