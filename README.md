# chess-coach

An MCP server that reviews your Chess.com and Lichess games. It fetches the game, runs Stockfish on every move, works out what went wrong and why, and opens an interactive review in your browser.

![Claude reviewing a game: the report opens, jumps to a blunder and plays out why it lost](docs/demo.gif)

## What it does

- **Grades every move** as best, good, inaccuracy (`?!`), mistake (`?`) or blunder (`??`), by how much of your winning chance it gave away, so losing ground in a position that was already lost isn't called a blunder.
- **Knows opening theory.** Moves from the Lichess opening list are marked as book moves and the opening is named.
- **Says why a move was bad**: it left a piece hanging, missed free material, missed a checkmate, or let the opponent force one.
- **Checks your clock.** Mistakes played in under half your usual time are flagged as rushed.
- **Explains it on the board.** The Explain button plays out the move, the punishment and the better move step by step.
- **Sums up what to work on**, grouping your mistakes by the habit that would fix them.

The report is a single HTML file with everything built in, so it works offline.

![Game review of Morphy's Opera Game](docs/screenshot.png)

Built for Claude Desktop: Claude runs the analysis, writes the coaching notes and talks you through the game. It's a standard MCP server, so other MCP clients can use the tools too.

## Tools

| Tool | What it does |
|---|---|
| `analyze_last_game` | Analyzes your latest Chess.com or Lichess game: accuracy for both sides, the eval curve and your worst moves |
| `analyze_pgn` | The same for any game pasted as PGN |
| `recent_mistake_patterns` | Looks across your last N games for recurring problems, like throwing away winning positions |
| `build_html_report` | Opens the visual review. The assistant can pass in its own coaching notes for each mistake; moves without a note get the built-in wording |

## Install

The easy way, for Claude Desktop:

1. Install Stockfish: `brew install stockfish` on a Mac. On Windows, download it from [stockfishchess.org](https://stockfishchess.org/download/), unzip it, and after installing the extension point its **Stockfish** setting at the `.exe`.
2. Download `chess-coach.mcpb` from the [latest release](https://github.com/devam-k-code/chess-coach-mcp/releases/latest).
3. Double-click it and click **Install** in Claude Desktop.

Then ask Claude to review your last game, with your Chess.com or Lichess username.

Claude Desktop warns that extensions get access to your computer. It shows that for every extension outside Anthropic's directory. chess-coach only fetches your games, runs Stockfish and writes one report file, and all the code is in this repo.

### Usage

One review costs roughly 2,000–2,500 tokens of Claude usage:

| Part | Tokens |
|---|---|
| Game analysis sent to Claude | ~900 |
| Claude writing notes for your mistakes | ~600 |
| Opening the report | ~20 |
| Claude's reply to you | 300–600 |

While the extension is on, its tool descriptions add about 500 tokens to each chat. The report itself costs nothing: it opens in your browser and Claude never reads it.

## Manual setup

For other MCP clients, or to run it from source. You need Python 3.10 or newer and Stockfish.

```bash
brew install stockfish
pip install -r requirements.txt
```

Then add the server to your MCP client. For Claude Desktop, that's `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "chess-coach": {
      "command": "python3",
      "args": ["/path/to/chess-coach/server.py"],
      "env": { "STOCKFISH_PATH": "/opt/homebrew/bin/stockfish" }
    }
  }
}
```

Restart the client and ask it to review your last game, giving your Chess.com or Lichess username. Chess.com is the default; say "on Lichess" to use that instead.

### Options

| Variable | Default | |
|---|---|---|
| `STOCKFISH_PATH` | `stockfish` | Where the engine is, if it isn't on your `PATH` |
| `CHESS_COACH_DEPTH` | `14` | Search depth per move. 10 is fast, 18 is thorough |
| `CHESS_COACH_CONTACT` | `anonymous` | Sent in the User-Agent, as Chess.com asks API clients to identify themselves |

## How moves are graded

Each position is searched once, and the same search serves as the "after" for one move and the "before" for the next, which halves the engine time. A score is turned into a winning chance with Lichess's formula, and a move is graded by how much of that chance it loses:

| Lost | Grade |
|---|---|
| up to 1% | best |
| under 5% | good |
| under 10% | inaccuracy |
| under 20% | mistake |
| 20% or more | blunder |

Accuracy uses Lichess's per-move accuracy formula, averaged over the game, with book moves counting as perfect. Mate scores are capped, so missing a mate while still completely winning isn't scored as a disaster.

## Building the extension

```bash
python3 pack.py
```

This writes `dist/chess-coach.mcpb`. Attach it to a GitHub release.

## Tests

```bash
pip install -r requirements-dev.txt
python3 -m pytest
```

The tests that need the engine are skipped if Stockfish isn't installed.

## Credits

- [python-chess](https://github.com/niklasf/python-chess) by Niklas Fiekas (GPL-3.0)
- [Stockfish](https://stockfishchess.org) (GPL-3.0), run as a separate program
- Opening names from [lichess-org/chess-openings](https://github.com/lichess-org/chess-openings) (CC0)
- Merida piece set by Armando Hernandez Marroquin (GPLv2+), from [Lichess](https://github.com/lichess-org/lila)
- Winning-chance and accuracy formulas from [Lichess](https://lichess.org/page/accuracy)

## License

[GPL-3.0](LICENSE). The bundled piece set is GPLv2+ and the opening list is CC0.
