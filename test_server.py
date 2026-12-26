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

@pytest.mark.parametrize("win_loss, label", [
    (0, "best"), (0.01, "best"),
    (0.02, "good"), (0.049, "good"),
    (0.05, "inaccuracy"), (0.099, "inaccuracy"),
    (0.10, "mistake"), (0.199, "mistake"),
    (0.20, "blunder"), (0.9, "blunder"),
])
def test_label_cutoffs(win_loss, label):
    assert server._label(win_loss) == label


def test_win_chance():
    assert server._win(0) == 0.5
    assert server._win(300) > 0.7 and server._win(-300) < 0.3
    assert server._win(1000) > 0.97


def test_losing_ground_in_a_lost_position_is_not_a_mistake():
    # -8 to -10 is 200 centipawns, but you were already lost either way
    assert server._label(server._win(-800) - server._win(-1000)) in ("best", "good")
    # the same 200 centipawns from an equal position really is a mistake
    assert server._label(server._win(0) - server._win(-200)) in ("mistake", "blunder")


def test_brilliant_is_rare():
    assert server._brilliant(0, 50, 60, given=3)               # knight sac in a level game that works
    assert not server._brilliant(0, 700, 700, given=3)         # already winning, so it's just "best"
    assert not server._brilliant(0, 50, 60, given=1)           # a pawn isn't a sacrifice
    assert not server._brilliant(0.04, 50, -20, given=3)       # not the best move


def test_move_times_from_the_clock():
    game = read('[TimeControl "600+5"]\n\n1. e4 {[%clk 0:10:00]} e5 {[%clk 0:09:50]} 2. Nf3 {[%clk 0:09:45]} *')
    assert server.move_times(game) == [5.0, 15.0, 20.0]  # 600 - 600 + 5, 600 - 590 + 5, 600 - 585 + 5
    assert server.move_times(read("1. e4 e5 *")) == [None, None]


# ---- scores ----

def test_score_flips_for_the_other_side():
    score = chess.engine.PovScore(chess.engine.Cp(250), chess.WHITE)
    assert server._pov_cp(score, chess.WHITE) == 250
    assert server._pov_cp(score, chess.BLACK) == -250


def test_mate_is_capped_both_ways():
    mate = chess.engine.PovScore(chess.engine.Mate(3), chess.WHITE)
    assert server._pov_cp(mate, chess.WHITE) == server.MATE_CAP
    assert server._pov_cp(mate, chess.BLACK) == -server.MATE_CAP


def test_missing_a_mate_while_still_winning_is_not_a_blunder():
    best = server._pov_cp(chess.engine.PovScore(chess.engine.Mate(3), chess.WHITE), chess.WHITE)
    played = server._pov_cp(chess.engine.PovScore(chess.engine.Cp(800), chess.WHITE), chess.WHITE)
    assert server._label(server._win(best) - server._win(played)) != "blunder"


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

def fake_move(win_loss, color="white", only_move=False, sacrifice=False, book=False):
    return MoveReport(
        ply=1, move_number=1, color=color, san="e4", best_san="e4",
        cp_loss=0, win_loss=win_loss, label="book" if book else server._label(win_loss), eval_after=0,
        only_move=only_move, sacrifice=sacrifice, reply="",
        fen_before="", uci="e2e4", best_uci="e2e4", book=book,
    )


def test_no_moves_means_no_stats():
    assert server.side_stats([], "white") == {}


def test_perfect_game_is_100():
    assert server.side_stats([fake_move(0)] * 5, "white")["accuracy"] == 100


def test_accuracy_drops_as_loss_grows():
    acc = [server.side_stats([fake_move(loss)], "white")["accuracy"] for loss in (0, 0.05, 0.15, 0.4)]
    assert acc == sorted(acc, reverse=True)
    assert 0 <= acc[-1] < acc[0] <= 100


def test_throwing_away_a_won_game_scores_near_0():
    assert server.side_stats([fake_move(1.0)], "white")["accuracy"] < 10


def test_counts_only_your_color():
    moves = [fake_move(0.07), fake_move(0.15), fake_move(0.3), fake_move(0.3, color="black"),
             fake_move(0, only_move=True), fake_move(0.005, sacrifice=True)]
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


# ---- the html report ----

@needs_engine
def test_report_embeds_the_game_safely():
    import json, report
    # a player name that tries to close the <script> tag must stay inside the data
    game = read('[White "</script><b>x"]\n[Black "devam"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0')
    moves = server.analyze_game(game, depth=8)
    page = report.render_html(server.summary(game, moves, "devam"), moves, server.MATE_CAP)
    assert page.count("</script>") == 2  # only the two real closing tags
    assert "<b>x" not in page and "<!--" not in page
    data = json.loads(page.split('id="data">')[1].split("</script>")[0])
    assert data["white"] == "</script><b>x"
    assert [m["san"] for m in data["moves"]][-1] == "Qxf7#"
    assert data["moves"][-1]["fen"].startswith("r1bqkb1r/pppp1Qpp")  # position after mate


def test_book_moves_count_as_perfect():
    assert server.side_stats([fake_move(0.3, book=True)], "white")["accuracy"] == 100


@needs_engine
def test_opening_theory_is_marked_as_book():
    game = read("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Qe2 Qh4 *")
    moves = server.analyze_game(game, depth=8)
    assert [m.book for m in moves] == [True] * 6 + [False] * 2  # 4. Qe2 leaves known theory
    assert server.summary(game, moves)["opening"].startswith("Ruy Lopez")


@needs_engine
def test_hanging_the_queen_says_so():
    moves = server.analyze_game(read("1. e4 d5 2. Qg4 Bxg4 *"), depth=10)
    assert (moves[2].reason, moves[2].reason_piece) == ("hangs", "queen")


@needs_engine
def test_allowing_mate_says_so():
    moves = server.analyze_game(read("1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0"), depth=10)
    assert moves[5].reason == "allows_mate"


def test_notes_from_the_model_are_cleaned():
    moves = [fake_move(0.3)]  # ply 1 only
    notes = [
        {"ply": 1, "why": "  You left the knight alone.  ", "fix": "x" * 5000},
        {"ply": 99, "why": "no such move"},            # unknown ply
        {"ply": "1", "why": "ply must be a number"},   # wrong type
        "not even a dict",
        {"ply": 1, "why": 42},                          # bad field types are dropped
    ]
    cleaned = server._clean_notes(notes, moves)
    assert list(cleaned) == [1]
    assert cleaned[1]["why"] == "You left the knight alone."  # trimmed, and the bad later entry didn't wipe it
    assert len(cleaned[1]["fix"]) == server.NOTE_LIMIT
    assert server._clean_notes(None, moves) == {}


@needs_engine
def test_report_carries_the_notes():
    import json, report
    game = read('[White "a"]\n[Black "b"]\n\n1. e4 d5 2. Qg4 Bxg4 *')
    moves = server.analyze_game(game, depth=8)
    page = report.render_html(server.summary(game, moves, "a"), moves, server.MATE_CAP,
                              notes={3: {"why": "The queen walked into </script> the bishop."}}, overview="Check captures.")
    data = json.loads(page.split('id="data">')[1].split("</script>")[0])
    assert data["notes"]["3"]["why"].startswith("The queen")
    assert data["overview"] == "Check captures."


def test_piece_set_loads_with_unique_gradients():
    import report
    pieces = report._pieces()
    assert sorted(pieces) == sorted("KQRBNPkqrbnp")
    assert all("<svg" not in svg and 'id="a"' not in svg for svg in pieces.values())


def test_username_cant_change_the_api_path(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "_get_json", lambda url: seen.append(url) or {"archives": []})
    server._archives("bob/../../x?y#z")
    assert seen == ["https://api.chess.com/pub/player/bob%2F..%2F..%2Fx%3Fy%23z/games/archives"]


def test_avatar_username_cant_change_the_api_path(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "_get_json", lambda url: seen.append(url) or {})
    assert server._avatar("Bob/../../x?y#z") == ""
    assert seen == ["https://api.chess.com/pub/player/bob%2F..%2F..%2Fx%3Fy%23z"]


def test_only_chess_com_archive_links_are_followed(monkeypatch):
    seen = []
    def fake(url):
        seen.append(url)
        if url.endswith("/archives"):
            return {"archives": ["https://api.chess.com/pub/player/a/games/2026/12", "https://evil.example/x"]}
        return {"games": [{"pgn": "1. e4 *"}]}
    monkeypatch.setattr(server, "_get_json", fake)
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    server.fetch_recent_games("a", 5)
    assert "https://evil.example/x" not in seen


@needs_engine
def test_depth_is_capped(monkeypatch):
    depths = []
    monkeypatch.setattr(server, "analyze_game", lambda game, depth: depths.append(depth) or [])
    monkeypatch.setattr(server, "summary", lambda game, reports, you: {"you": None})
    server._debrief(read("1. e4 *"), 999, None)
    assert depths == [server.MAX_DEPTH]


@needs_engine
def test_report_with_notes_returns_a_short_answer(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(server, "REPORT_PATH", str(tmp_path / "r.html"))
    monkeypatch.setattr(server.webbrowser, "open", lambda url: None)
    pgn = "1. e4 d5 2. Qg4 Bxg4 *"
    short = json.loads(server.build_html_report(pgn=pgn, depth=8, notes=[{"ply": 3, "why": "x"}, {"ply": 99, "why": "y"}]))
    assert short == {"report": str(tmp_path / "r.html"), "notes_used": 1}
    full = json.loads(server.build_html_report(pgn=pgn, depth=8))
    assert "summary" in full and "worst_moves" in full


def test_site_names():
    assert server._site("Lichess.org") == "lichess"
    assert server._site("") == "chess.com"
    with pytest.raises(ValueError):
        server._site("chess24")


def test_lichess_games_are_read_from_ndjson(monkeypatch):
    import contextlib, json
    seen = []
    rows = [{"id": "abc123", "speed": "blitz", "pgn": "1. e4 e5 *"},
            {"id": "../x", "speed": "blitz", "pgn": "1. d4 *"}]  # a strange id is dropped
    @contextlib.contextmanager
    def fake_urlopen(req, timeout, context):
        seen.append(req.full_url)
        yield [json.dumps(r).encode() + b"\n" for r in rows] + [b"\n"]
    monkeypatch.setattr(server.urllib.request, "urlopen", fake_urlopen)
    games = server.fetch_recent_games("Some User/x", 2, site="lichess")
    assert games == [{"pgn": "1. e4 e5 *", "url": "https://lichess.org/abc123", "time_class": "blitz"}]
    assert seen[0].startswith("https://lichess.org/api/games/user/Some%20User%2Fx?max=2&")


def test_user_agent_uses_manifest_version():
    import json
    import pathlib
    version = json.loads(pathlib.Path("manifest.json").read_text())["version"]
    assert server.USER_AGENT.startswith(f"chess-coach/{version} ")
