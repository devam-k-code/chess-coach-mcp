"""
fetches a recent game from Chess.com, runs Stockfish on it and returns an
analysis of the game for Claude
"""

# standard library
import json
import math
import os
import ssl
import time
import urllib.request
from dataclasses import dataclass

# third party (look at requirements.txt)
import certifi
import chess
import chess.engine
import chess.pgn

STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH", "stockfish")
# 14 is a good amount of half-moves to analyze as it is quick and strong
DEFAULT_DEPTH = int(os.environ.get("CHESS_COACH_DEPTH", "14"))

# cp is centipawns, the unit Stockfish uses to score a position.
# mate scores come back as ~10,000, so missing a mate looked like a 9000cp
# blunder and tanked accuracy even when you were still totally winning, so cap it.
MATE_CAP = 1000

# chess.com asks API clients to say who they are
CONTACT = os.environ.get("CHESS_COACH_CONTACT", "anonymous")
USER_AGENT = f"chess-coach/0.1 (contact: {CONTACT})"

PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,  # Kings in chess can't be captured so it doesn't count
}

# thresholds are roughly what chess.com / lichess use, these are UNOFFICIAL
def _label(cp_loss):
    if cp_loss <= 10:
        return "best"
    if cp_loss <= 50:
        return "good"
    if cp_loss <= 90:
        return "inaccuracy"
    if cp_loss <= 200:
        return "mistake"
    return "blunder"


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
    name = username.strip().lower()
    return _get_json(f"https://api.chess.com/pub/player/{name}/games/archives")["archives"]


# gets the most recent games first
def fetch_recent_games(username, count=1):
    games = []
    for month_url in reversed(_archives(username)):
        month = _get_json(month_url).get("games", [])
        games.extend(reversed(month))
        if len(games) >= count:
            return games[:count]
        time.sleep(0.3)  # doesn't flood the API
    return games


def fetch_last_game(username):
    games = fetch_recent_games(username, 1)
    if not games:
        raise ValueError(f"No games found for '{username}'.")
    return games[0]


@dataclass
class MoveReport:
    ply: int
    move_number: int
    color: str          # "white" or "black"
    san: str            # the move you played, e.g. "Nxe5"
    best_san: str       # what the engine wanted instead (same as san if you found it)
    cp_loss: int
    label: str
    eval_after: int     # from white's side, what the eval bar shows
    only_move: bool     # every other move was way worse
    sacrifice: bool     # gave up material on purpose and it was still good
    reply: str          # how the opponent punishes it, e.g. "5... Qg5 6. O-O Qxg2"
    fen_before: str     # board before the move, for the diagram
    uci: str            # your move as "g1f3", for the red arrow
    best_uci: str       # the engine move, for the green arrow


def _captured_value(board, move):
    # en passant lands on an empty square, but it's always a pawn
    if board.is_en_passant(move):
        return 1
    piece = board.piece_at(move.to_square)
    return PIECE_VALUES[piece.piece_type] if piece else 0


def analyze_game(game, depth=DEFAULT_DEPTH):
    board = game.board()
    limit = chess.engine.Limit(depth=depth)
    reports = []

    engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
    try:
        # top 2 lines, so we can tell when a move was the only good one
        lines = engine.analyse(board, limit, multipv=2)

        for move in game.mainline_moves():
            mover = board.turn
            best = lines[0]["pv"][0]
            best_pov = _pov_cp(lines[0]["score"], mover)
            second_pov = _pov_cp(lines[1]["score"], mover) if len(lines) > 1 else best_pov

            san, best_san = board.san(move), board.san(best)
            fen_before, move_number = board.fen(), board.fullmove_number
            took = _captured_value(board, move)
            board.push(move)

            # the position after this move is the position before the next one,
            # so this one search does both jobs (half the engine time)
            lines = engine.analyse(board, limit, multipv=2)
            actual_pov = _pov_cp(lines[0]["score"], mover)
            cp_loss = max(0, best_pov - actual_pov)  # below 0 is just search noise

            pv = lines[0].get("pv", [])  # empty once the game is over
            lost = _captured_value(board, pv[0]) if pv else 0

            reports.append(MoveReport(
                ply=len(reports) + 1,
                move_number=move_number,
                color="white" if mover == chess.WHITE else "black",
                san=san,
                best_san=best_san,
                cp_loss=cp_loss,
                label=_label(cp_loss),
                eval_after=_pov_cp(lines[0]["score"], chess.WHITE),
                only_move=cp_loss <= 10 and best_pov - second_pov >= 150,
                # the opponent's best reply wins material back, but the engine still likes it
                sacrifice=cp_loss <= 20 and lost - took >= 2 and actual_pov >= 50,
                reply=board.variation_san(pv[:3]) if pv else "",
                fen_before=fen_before,
                uci=move.uci(),
                best_uci=best.uci(),
            ))
    finally:
        engine.quit()

    return reports


def side_stats(reports, color):
    moves = [m for m in reports if m.color == color]
    if not moves:
        return {}
    avg = sum(m.cp_loss for m in moves) / len(moves)
    # made-up curve, not chess.com's: 0 avg loss = 100%, then drops off fast and levels out
    accuracy = max(0, min(100, 103 * math.exp(-avg / 180) - 3))
    return {
        "accuracy": round(accuracy, 1),
        "avg_cp_loss": round(avg, 1),
        "inaccuracies": sum(m.label == "inaccuracy" for m in moves),
        "mistakes": sum(m.label == "mistake" for m in moves),
        "blunders": sum(m.label == "blunder" for m in moves),
        "only_moves": sum(m.only_move for m in moves),
        "sacrifices": sum(m.sacrifice for m in moves),
    }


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
        "opening": h.get("ECOUrl", "").split("/")[-1].replace("-", " "),
        "you": side,
        "white_stats": side_stats(reports, "white"),
        "black_stats": side_stats(reports, "black"),
        "eval_curve": [m.eval_after for m in reports],
    }
