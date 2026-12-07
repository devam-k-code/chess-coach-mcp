# run with: python3 -m pytest
import io
import shutil

import chess
import chess.engine
import chess.pgn
import pytest

import server
from server import MoveReport


# ---- labels ----

@pytest.mark.parametrize("cp_loss, label", [
    (0, "best"), (10, "best"),
    (11, "good"), (50, "good"),
    (51, "inaccuracy"), (90, "inaccuracy"),
    (91, "mistake"), (200, "mistake"),
    (201, "blunder"), (5000, "blunder"),
])
def test_label_cutoffs(cp_loss, label):
    assert server._label(cp_loss) == label


# ---- scores ----

def test_score_flips_for_the_other_side():
    score = chess.engine.PovScore(chess.engine.Cp(250), chess.WHITE)
    assert server._pov_cp(score, chess.WHITE) == 250
    assert server._pov_cp(score, chess.BLACK) == -250


def test_mate_is_capped_both_ways():
    mate = chess.engine.PovScore(chess.engine.Mate(3), chess.WHITE)
    assert server._pov_cp(mate, chess.WHITE) == server.MATE_CAP
    assert server._pov_cp(mate, chess.BLACK) == -server.MATE_CAP


def test_missing_a_mate_is_not_a_10000cp_blunder():
    best = server._pov_cp(chess.engine.PovScore(chess.engine.Mate(3), chess.WHITE), chess.WHITE)
    played = server._pov_cp(chess.engine.PovScore(chess.engine.Cp(800), chess.WHITE), chess.WHITE)
    assert server._label(best - played) == "mistake"


# ---- material ----

def test_starting_material():
    assert server._material(chess.Board(), chess.WHITE) == 39


def test_captured_value():
    board = chess.Board("4k3/8/8/3q4/4P3/8/8/4K3 w - - 0 1")
    assert server._captured_value(board, chess.Move.from_uci("e4d5")) == 9  # pawn takes queen
    assert server._captured_value(board, chess.Move.from_uci("e4e5")) == 0  # quiet move


def test_en_passant_counts_as_a_pawn():
    board = chess.Board("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1")
    assert server._captured_value(board, chess.Move.from_uci("e5d6")) == 1


# ---- accuracy ----

def fake_move(cp_loss, color="white", only_move=False, sacrifice=False):
    return MoveReport(
        ply=1, move_number=1, color=color, san="e4", best_san="e4",
        cp_loss=cp_loss, label=server._label(cp_loss), eval_after=0,
        only_move=only_move, sacrifice=sacrifice, reply="",
        fen_before="", uci="e2e4", best_uci="e2e4",
    )


def test_no_moves_means_no_stats():
    assert server.side_stats([], "white") == {}


def test_perfect_game_is_100():
    assert server.side_stats([fake_move(0)] * 5, "white")["accuracy"] == 100


def test_accuracy_drops_as_loss_grows():
    acc = [server.side_stats([fake_move(loss)], "white")["accuracy"] for loss in (0, 30, 100, 300)]
    assert acc == sorted(acc, reverse=True)
    assert 0 <= acc[-1] < acc[0] <= 100


def test_huge_loss_never_goes_below_0():
    assert server.side_stats([fake_move(100000)], "white")["accuracy"] == 0


def test_counts_only_your_color():
    moves = [fake_move(60), fake_move(150), fake_move(300), fake_move(300, color="black"),
             fake_move(0, only_move=True), fake_move(5, sacrifice=True)]
    stats = server.side_stats(moves, "white")
    assert (stats["inaccuracies"], stats["mistakes"], stats["blunders"]) == (1, 1, 1)
    assert (stats["only_moves"], stats["sacrifices"]) == (1, 1)


# ---- with the real engine (skipped if Stockfish isn't installed) ----

needs_engine = pytest.mark.skipif(
    shutil.which(server.STOCKFISH_PATH) is None, reason="Stockfish not installed"
)


def read(pgn):
    return chess.pgn.read_game(io.StringIO(pgn))


@needs_engine
def test_mate_in_one_is_best_and_capped():
    game = read("1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0")
    last = server.analyze_game(game, depth=8)[-1]
    assert last.san == "Qxf7#"
    assert last.label == "best"
    assert last.eval_after == server.MATE_CAP
    assert last.reply == ""  # game over, nothing to reply with


@needs_engine
def test_move_numbers_from_a_custom_start():
    game = read('[FEN "4k3/8/8/8/8/8/4P3/4K3 b - - 0 30"]\n[SetUp "1"]\n\n30... Kd7 31. e4 *')
    moves = server.analyze_game(game, depth=8)
    assert [(m.move_number, m.color) for m in moves] == [(30, "black"), (31, "white")]


@needs_engine
def test_summary_finds_your_side():
    game = read('[White "Alice"]\n[Black "devam"]\n\n1. e4 e5 *')
    s = server.summary(game, server.analyze_game(game, depth=8), you="DEVAM")
    assert s["you"] == "black"
    assert len(s["eval_curve"]) == 2
