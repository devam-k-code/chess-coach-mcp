"""
fetches a recent game from Chess.com, runs Stockfish on it and returns an
analysis of the game for Claude
"""

# standard library
import json
import os
import ssl
import urllib.request

# third party (look at requirements.txt)
import certifi
import chess
import chess.engine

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