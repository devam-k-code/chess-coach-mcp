"""
fetches a recent game from Chess.com, runs Stockfish on it and returns an
analysis of the game for the assistant
"""

# standard library
import base64
import functools
import io
import json
import math
import os
import pathlib
import shutil
import re
import ssl
import time
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import asdict, dataclass

# third party (look at requirements.txt)
import certifi
import chess
import chess.engine
import chess.pgn
from mcp.server.fastmcp import FastMCP
from mcp.types import Icon

import report

# apps opened from the Dock don't see Homebrew's PATH, so also try where brew puts it
STOCKFISH_PATH = (os.environ.get("STOCKFISH_PATH") or shutil.which("stockfish")
                  or next((p for p in ("/opt/homebrew/bin/stockfish", "/usr/local/bin/stockfish")
                           if os.path.exists(p)), "stockfish"))
# 14 is a good amount of half-moves to analyze as it is quick and strong
DEFAULT_DEPTH = int(os.environ.get("CHESS_COACH_DEPTH") or "14")

# cp is centipawns, the unit Stockfish uses to score a position.
# mate scores come back as ~10,000, so missing a mate looked like a 9000cp
# blunder and tanked accuracy even when you were still totally winning, so cap it.
MATE_CAP = 1000

# chess.com asks API clients to say who they are
_MANIFEST = pathlib.Path(__file__).with_name("manifest.json")
VERSION = json.loads(_MANIFEST.read_text())["version"]
CONTACT = os.environ.get("CHESS_COACH_CONTACT", "anonymous")
USER_AGENT = f"chess-coach/{VERSION} (contact: {CONTACT})"

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,  # Kings in chess can't be captured so it doesn't count
}

def _win(cp):
    """Chance of winning (0 to 1, a draw counts half) for a score in centipawns.
    Lichess's formula, fitted on real games."""
    return 1 / (1 + math.exp(-0.00368208 * cp))


# judged by how much of your winning chance a move throws away, like chess.com does,
# so dropping from -8 to -10 in a lost position isn't called a mistake
def _label(win_loss):
    if win_loss <= 0.01:
        return "best"
    if win_loss < 0.05:
        return "good"
    if win_loss < 0.10:
        return "inaccuracy"
    if win_loss < 0.20:
        return "mistake"
    return "blunder"


# a "!!" should be rare: the best move, a real piece left for the taking,
# and you weren't already winning anyway (chess.com skips those too)
def _brilliant(win_loss, best_pov, actual_pov, given):
    return win_loss <= 0.01 and given >= 3 and best_pov < 300 and actual_pov >= 0


def _pov_cp(score, color):
    cp = score.pov(color).score(mate_score=10000)
    return max(-MATE_CAP, min(MATE_CAP, cp))


def _material(board, color):
    return sum(PIECE_VALUES[p.piece_type]
               for p in board.piece_map().values() if p.color == color)


# python.org: Python on macOS ships without root certificates, so HTTPS
# fails until you run "Install Certificates.command". certifi brings its own root certificates.
SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30, context=SSL_CONTEXT) as r:
        return json.load(r)


def _archives(username):
    # quoted, so a name with / ? or # can't point the request at a different API path
    name = urllib.parse.quote(username.strip().lower(), safe="")
    return _get_json(f"https://api.chess.com/pub/player/{name}/games/archives")["archives"]


# gets the most recent games first
# standard chess only: variants like chess960 or crazyhouse don't fit the analysis
LICHESS_PERFS = "ultraBullet,bullet,blitz,rapid,classical,correspondence"


def _site(site):
    s = (site or "chess.com").strip().lower()
    if s in ("chess.com", "chesscom", "chess"):
        return "chess.com"
    if s in ("lichess", "lichess.org"):
        return "lichess"
    raise ValueError(f"Unknown site '{site}'. Use 'chess.com' or 'lichess'.")


def _lichess_games(username, count):
    """Newest first, in the same shape as chess.com's games: {"pgn", "url", "time_class"}."""
    name = urllib.parse.quote(username.strip(), safe="")
    url = (f"https://lichess.org/api/games/user/{name}?max={count}"
           f"&pgnInJson=true&clocks=true&perfType={LICHESS_PERFS}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/x-ndjson"})
    with urllib.request.urlopen(req, timeout=60, context=SSL_CONTEXT) as r:
        rows = [json.loads(line) for line in r if line.strip()]  # one game per line
    return [{"pgn": g["pgn"], "url": f"https://lichess.org/{g['id']}", "time_class": g.get("speed")}
            for g in rows if g.get("pgn") and g.get("id", "").isalnum()]


def fetch_recent_games(username, count=1, site="chess.com"):
    if _site(site) == "lichess":
        return _lichess_games(username, count)
    games = []
    for month_url in reversed(_archives(username)):
        if not month_url.startswith("https://api.chess.com/pub/player/"):
            continue  # only ever follow links back to chess.com's own API
        month = _get_json(month_url).get("games", [])
        games.extend(reversed(month))
        if len(games) >= count:
            return games[:count]
        time.sleep(0.3)  # doesn't flood the API
    return games


def fetch_last_game(username, site="chess.com"):
    games = fetch_recent_games(username, 1, site)
    if not games:
        raise ValueError(f"No games found for '{username}' on {_site(site)}.")
    return games[0]


@dataclass
class MoveReport:
    ply: int
    move_number: int
    color: str          # "white" or "black"
    san: str            # the move you played, e.g. "Nxe5"
    best_san: str       # what the engine wanted instead (same as san if you found it)
    cp_loss: int
    win_loss: float     # share of the winning chance this move gave away (0 to 1)
    label: str
    eval_after: int     # from white's side, what the eval bar shows
    only_move: bool     # every other move was way worse
    sacrifice: bool     # gave up material on purpose and it was still good
    reply: str          # how the opponent punishes it, e.g. "5... Qg5 6. O-O Qxg2"
    fen_before: str     # board before the move, for the diagram
    uci: str            # your move as "g1f3", for the red arrow
    best_uci: str       # the engine move, for the green arrow
    book: bool = False
    reason: str = ""        # why a bad move was bad: allows_mate, missed_mate, hangs, missed_material
    reason_piece: str = ""  # the piece that reason is about, e.g. "knight"
    seconds: float | None = None  # time spent on the move, from the PGN clock  # still following a known opening line


def _captured_value(board, move):
    # en passant lands on an empty square, but it's always a pawn
    if board.is_en_passant(move):
        return 1
    piece = board.piece_at(move.to_square)
    return PIECE_VALUES[piece.piece_type] if piece else 0


OPENINGS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "openings")


@functools.cache  # read the files once, on first use
def _book():
    """Every position on a named opening line, and the name of each line's end.
    Data: lichess-org/chess-openings (CC0)."""
    positions, names = set(), {}
    for path in sorted(os.listdir(OPENINGS_DIR)):
        if not path.endswith(".tsv"):
            continue
        with open(os.path.join(OPENINGS_DIR, path), encoding="utf-8") as f:
            next(f)  # header: eco, name, pgn
            for row in f:
                _, name, pgn = row.rstrip("\n").split("\t")
                board = chess.Board()
                try:
                    for tok in pgn.split():
                        if not tok.rstrip(".").isdigit():  # skip move numbers like "1."
                            board.push_san(tok)
                            positions.add(board.epd())
                except ValueError:  # a line we can't read is just left out
                    continue
                names[board.epd()] = name
    return positions, names


# the coach's "why", checked from the most serious down
def _reason(best_score, after_score, best_took, given):
    if after_score.is_mate() and after_score.mate() < 0:
        return "allows_mate"
    if best_score.is_mate() and best_score.mate() > 0:
        return "missed_mate"
    if given >= 3:
        return "hangs"
    if best_took >= 3:
        return "missed_material"
    return ""


def move_times(game):
    """Seconds each move took, from chess.com's [%clk] comments. None where we can't tell
    (daily games, or a PGN without clocks)."""
    tc = re.fullmatch(r"(\d+)(?:\+(\d+))?", game.headers.get("TimeControl", ""))
    clock = {chess.WHITE: float(tc[1]), chess.BLACK: float(tc[1])} if tc else {}
    inc = float(tc[2] or 0) if tc else 0.0
    times = []
    for node in game.mainline():
        mover = not node.board().turn  # the side that just moved
        left = node.clock()
        if left is None or mover not in clock:
            times.append(None)
            continue
        times.append(round(max(0.0, clock[mover] - left + inc), 1))  # the increment is added after the move
        clock[mover] = left
    return times


def analyze_game(game, depth=DEFAULT_DEPTH):
    board = game.board()
    limit = chess.engine.Limit(depth=depth)
    reports = []
    book_positions, _ = _book()
    in_book = True  # once a game leaves known theory it never comes back

    engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
    try:
        # top 2 lines, so we can tell when a move was the only good one
        lines = engine.analyse(board, limit, multipv=2)

        for move, seconds in zip(game.mainline_moves(), move_times(game)):
            mover = board.turn
            best = lines[0]["pv"][0]
            best_pov = _pov_cp(lines[0]["score"], mover)
            second_pov = _pov_cp(lines[1]["score"], mover) if len(lines) > 1 else best_pov

            san, best_san = board.san(move), board.san(best)
            fen_before, move_number = board.fen(), board.fullmove_number
            took = _captured_value(board, move)
            best_took = _captured_value(board, best)
            best_target = board.piece_at(best.to_square)
            best_score = lines[0]["score"].pov(mover)
            board.push(move)
            in_book = in_book and board.epd() in book_positions

            # the position after this move is the position before the next one,
            # so this one search does both jobs (half the engine time)
            lines = engine.analyse(board, limit, multipv=2)
            actual_pov = _pov_cp(lines[0]["score"], mover)
            cp_loss = max(0, best_pov - actual_pov)  # below 0 is just search noise
            win_loss = max(0.0, _win(best_pov) - _win(actual_pov))

            pv = lines[0].get("pv", [])  # empty once the game is over
            lost = _captured_value(board, pv[0]) if pv else 0

            label = "book" if in_book else _label(win_loss)
            reason = piece = ""
            if label in ("inaccuracy", "mistake", "blunder"):
                reason = _reason(best_score, lines[0]["score"].pov(mover), best_took, lost - took)
                target = board.piece_at(pv[0].to_square) if reason == "hangs" else best_target
                piece = chess.piece_name(target.piece_type) if target and reason in ("hangs", "missed_material") else ""

            reports.append(MoveReport(
                ply=len(reports) + 1,
                move_number=move_number,
                color="white" if mover == chess.WHITE else "black",
                san=san,
                best_san=best_san,
                cp_loss=cp_loss,
                win_loss=round(win_loss, 4),
                label=label,
                eval_after=_pov_cp(lines[0]["score"], chess.WHITE),
                only_move=not in_book and win_loss <= 0.01 and _win(best_pov) - _win(second_pov) >= 0.2,
                sacrifice=not in_book and _brilliant(win_loss, best_pov, actual_pov, lost - took),
                reply=board.variation_san(pv[:3]) if pv else "",
                fen_before=fen_before,
                uci=move.uci(),
                best_uci=best.uci(),
                book=in_book,
                reason=reason,
                reason_piece=piece,
                seconds=seconds,
            ))
    finally:
        engine.quit()

    return reports


def side_stats(reports, color):
    moves = [m for m in reports if m.color == color]
    if not moves:
        return {}
    avg = sum(0 if m.book else m.cp_loss for m in moves) / len(moves)
    # lichess's per-move accuracy from the winning chance lost, averaged; book moves are perfect
    per_move = [100 if m.book else 103.1668 * math.exp(-4.354 * m.win_loss) - 3.1669 for m in moves]
    accuracy = max(0, min(100, sum(per_move) / len(per_move)))
    return {
        "accuracy": round(accuracy, 1),
        "avg_cp_loss": round(avg, 1),
        "inaccuracies": sum(m.label == "inaccuracy" for m in moves),
        "mistakes": sum(m.label == "mistake" for m in moves),
        "blunders": sum(m.label == "blunder" for m in moves),
        "only_moves": sum(m.only_move for m in moves),
        "sacrifices": sum(m.sacrifice for m in moves),
    }


# the name of the deepest named opening position the game reached
def _opening_name(reports):
    name = ""
    for m in reports:
        if not m.book:
            break
        board = chess.Board(m.fen_before)
        board.push_uci(m.uci)
        name = _book()[1].get(board.epd(), name)
    return name


def summary(game, reports, you=None):
    h = game.headers
    white, black = h.get("White", "?"), h.get("Black", "?")
    side = None
    if you:
        name = you.strip().lower()
        side = "white" if name == white.lower() else "black" if name == black.lower() else None
    return {
        "white": white,
        "black": black,
        "result": h.get("Result", "*"),
        # chess.com puts the opening in a url like .../openings/Italian-Game
        "opening": _opening_name(reports) or h.get("ECOUrl", "").split("/")[-1].replace("-", " "),
        "you": side,
        "white_stats": side_stats(reports, "white"),
        "black_stats": side_stats(reports, "black"),
        "eval_curve": [m.eval_after for m in reports],
    }


# ---- MCP tools: what the assistant can call ----
# the docstrings are what the assistant reads to decide when to use each tool

# the merida knight, shown next to the server's name in clients that support icons
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pieces", "merida", "wN.svg"), "rb") as f:
    ICON = f"data:image/svg+xml;base64,{base64.b64encode(f.read()).decode()}"
mcp = FastMCP("chess-coach", icons=[Icon(src=ICON, mimeType="image/svg+xml", sizes=["any"])])


def _read_pgn(pgn):
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        raise ValueError("Could not read that PGN.")
    return game


MAX_DEPTH = 25   # deeper takes minutes per game for little gain
MAX_GAMES = 50   # for recent_mistake_patterns


def _debrief(game, depth, you):
    # depth comes from the model, so keep it in a range that finishes
    reports = analyze_game(game, max(1, min(MAX_DEPTH, int(depth))))
    s = summary(game, reports, you)
    # your worst moves first, or both sides' if we don't know which side you were
    yours = [m for m in reports if s["you"] in (None, m.color)]
    worst = sorted((m for m in yours if m.label in ("inaccuracy", "mistake", "blunder")),
                   key=lambda m: -m.win_loss)
    return s, reports, [asdict(m) for m in worst[:5]]


@mcp.tool()
def analyze_last_game(username: str, depth: int = DEFAULT_DEPTH, site: str = "chess.com") -> str:
    """Analyze the player's most recent game with Stockfish. site: "chess.com" (default) or "lichess".
    Returns accuracy for both sides, the eval curve, and your worst moves,
    each with the better move, the opponent's punishing reply, why it went wrong
    (reason), and how long it took (seconds).
    To show the player a visual review, write coaching notes for these moves and
    pass them to build_html_report. depth: 10 is fast, 18 is thorough."""
    g = fetch_last_game(username, site)
    s, _, worst = _debrief(_read_pgn(g["pgn"]), depth, username)
    return json.dumps({"summary": s, "worst_moves": worst,
                       "url": g.get("url"), "time_class": g.get("time_class")}, indent=1)


@mcp.tool()
def analyze_pgn(pgn: str, you: str = "", depth: int = DEFAULT_DEPTH) -> str:
    """Analyze any game from PGN text (no Chess.com needed). `you` is your
    name as written in the PGN, so the debrief focuses on your side."""
    s, reports, worst = _debrief(_read_pgn(pgn), depth, you or None)
    return json.dumps({"summary": s, "worst_moves": worst,
                       "all_moves": [asdict(m) for m in reports]}, indent=1)


@mcp.tool()
def recent_mistake_patterns(username: str, count: int = 10, depth: int = 12, site: str = "chess.com") -> str:
    """Analyze the player's last `count` games (site: "chess.com" or "lichess") to find recurring weaknesses:
    average accuracy, blunders, and games lost from a winning position.
    Uses a lower depth by default because it analyzes many games."""
    games = []
    for g in fetch_recent_games(username, max(1, min(MAX_GAMES, int(count))), site):
        try:
            s, _, _ = _debrief(_read_pgn(g["pgn"]), depth, username)
        except Exception as e:  # one broken game shouldn't stop the rest
            games.append({"url": g.get("url"), "error": str(e)})
            continue
        stats = s[f"{s['you']}_stats"] if s["you"] else {}
        sign = 1 if s["you"] == "white" else -1
        peak = max((sign * e for e in s["eval_curve"]), default=0)
        lost = s["result"] == ("0-1" if s["you"] == "white" else "1-0")
        games.append({
            "url": g.get("url"),
            "time_class": g.get("time_class"),
            "opening": s["opening"],
            "accuracy": stats.get("accuracy"),
            "blunders": stats.get("blunders"),
            "mistakes": stats.get("mistakes"),
            "peak_advantage": peak,
            # you were up 2+ pawns at some point and still lost
            "lost_from_winning": lost and peak >= 200,
        })

    ok = [g for g in games if g.get("accuracy") is not None]
    totals = {}
    if ok:
        totals = {
            "games": len(ok),
            "avg_accuracy": round(sum(g["accuracy"] for g in ok) / len(ok), 1),
            "blunders": sum(g["blunders"] for g in ok),
            "lost_from_winning": sum(g["lost_from_winning"] for g in ok),
        }
    return json.dumps({"totals": totals, "games": games}, indent=1)


def _avatar(username):
    """The player's Chess.com profile picture as a data: URL, so the report works
    offline. Empty if they have none or anything goes wrong."""
    try:
        name = urllib.parse.quote(username.strip().lower(), safe="")
        url = _get_json(f"https://api.chess.com/pub/player/{name}").get("avatar")
        if not url or not url.startswith("https://images.chesscomfiles.com/"):
            return ""
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=15, context=SSL_CONTEXT) as r:
            kind, data = r.headers.get_content_type(), r.read(300_001)
    except (OSError, ValueError):  # network errors and bad json; the report just uses a piece instead
        return ""
    if kind not in ("image/png", "image/jpeg", "image/gif", "image/webp") or len(data) > 300_000:
        return ""
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


# saved next to this file; .gitignore keeps it out of the repo
REPORT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chess_debrief.html")


NOTE_LIMIT = 600  # characters; a note is a few sentences, not an essay


def _clean_notes(notes, reports):
    """Keep only well-formed notes for moves that exist: {ply: {"why", "fix"}}.
    They come from the model, so nothing is trusted: wrong types and unknown plies are dropped."""
    plies = {m.ply for m in reports}
    out = {}
    for n in notes or []:
        if not isinstance(n, dict) or not isinstance(n.get("ply"), int) or n["ply"] not in plies:
            continue
        note = {k: n[k].strip()[:NOTE_LIMIT] for k in ("why", "fix") if isinstance(n.get(k), str) and n[k].strip()}
        if note:
            out[n["ply"]] = note
    return out


@mcp.tool()
def build_html_report(username: str = "", pgn: str = "", depth: int = DEFAULT_DEPTH,
                      notes: list[dict] | None = None, overview: str = "", site: str = "chess.com") -> str:
    """Analyze a game and open a visual review in the browser: board, eval bar,
    move list, a card for every move with the better move and how mistakes get
    punished, and a step-by-step "Explain" for each mistake.
    Give EITHER `username` (their latest game on `site`: "chess.com" or "lichess") OR `pgn` text.

    Write the coaching yourself, as a coach talking to the player:
    first call analyze_last_game (or analyze_pgn) and study worst_moves, then call
    this with the same game and
      notes: one per mistake, [{"ply": 18, "why": "...", "fix": "..."}], where ply
        comes from worst_moves. "why" (2-3 sentences) says what the move allowed and
        the idea behind it, in plain words a club player gets. "fix" (1-2 sentences)
        is a habit or question to ask next time. Don't restate the better move or
        the punishing line: the page already shows both on the board. Only use
        moves and squares from the engine data; never invent a line.
      overview: 2-4 sentences on what to work on after this game.
    Moves you leave out get the built-in wording. With notes, returns only the report
    path and how many notes were used; without, also the stats and worst moves."""
    if pgn.strip():
        game, url = _read_pgn(pgn), None
    elif username.strip():
        g = fetch_last_game(username, site)
        game, url = _read_pgn(g["pgn"]), g.get("url")
        # lichess has no profile pictures; the report draws a letter instead
        avatars = ({side: _avatar(game.headers.get(side.title(), "")) for side in ("white", "black")}
                   if _site(site) == "chess.com" else {})
    else:
        raise ValueError("Give either a username or a PGN.")

    s, reports, worst = _debrief(game, depth, username or None)
    clean = _clean_notes(notes, reports)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        f.write(report.render_html(s, reports, MATE_CAP, url=url, depth=depth,
                                   avatars=avatars if url else None,
                                   notes=clean,
                                   overview=overview.strip()[:NOTE_LIMIT * 2] if isinstance(overview, str) else ""))
    webbrowser.open(pathlib.Path(REPORT_PATH).as_uri())  # file:///C:/... on Windows, file:///Users/... on a Mac
    if notes:  # the model already has the stats from analyze_*, so don't send them twice
        return json.dumps({"report": REPORT_PATH, "notes_used": len(clean)})
    return json.dumps({"report": REPORT_PATH, "summary": s, "worst_moves": worst}, indent=1)


if __name__ == "__main__":
    mcp.run()
