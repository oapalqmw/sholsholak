"""Pure two-player game logic for Edit 52 — دوز (tic-tac-toe) and the
Telegram dice-emoji matches (فوتبال / دارت / بسکتبال / بولینگ).

No Telegram imports, stdlib only: the helper/self processes own sending
the actual dice emoji and reading back ``MessageMediaDice.value``; this
module only validates moves/rolls, keeps score and renders Persian
status lines, so it can be unit-tested standalone
(``python3 tests/test_games52.py``).

Conventions shared by both games
--------------------------------
- The host creates the game; exactly one guest may ``join()``.
- ``join`` / ``move`` return ``(ok, reason)`` and ``roll`` returns
  ``(ok, reason, round_result)``. ``reason`` is a short Persian string
  safe to show the user (toast/alert); it is ``""`` on success.
- Player ids are kept as given, except digit strings are normalised to
  ``int`` (callback data often arrives as text), so ``123`` and ``"123"``
  are the same player. Empty/None names fall back to «بازیکن».
- State round-trips through ``to_dict()`` / ``from_dict(d)``; the dicts
  are JSON-serialisable, so a game can be stored in SQLite/JSON between
  button taps and restored exactly (including mid-round state).

Dice-emoji scoring (Telegram ``MessageMediaDice`` values)
----------------------------------------------------------
==========  ======  =======  ==========================================
key         emoji   values   score_of(value)
==========  ======  =======  ==========================================
football    ⚽      1..5     1 (گل) when value >= 3, else 0
dart        🎯      1..6     value itself (6 = بهترین / وسط هدف)
basketball  🏀      1..5     1 (سبد) when value >= 4, else 0
bowling     🎳      1..6     value itself (6 = استرایک)
==========  ======  =======  ==========================================

A DiceMatch is played over a fixed number of rounds. In every round
the host rolls first, then the guest. The higher *score* wins the
round (equal scores = drawn round, nobody gets the round). The match
winner is whoever won more rounds; if rounds are level, the higher
total score wins; still level = draw.
"""

__all__ = [
    "TicTacToe", "DiceMatch", "GAMES", "GAME_ALIASES",
    "EMPTY_CELL_LABEL", "ttt_keyboard", "ttt_message",
    "dice_keyboard", "dice_message", "remove_buttons",
]


# ----------------------------------------------------------------------
# small shared helpers
# ----------------------------------------------------------------------

def _norm_id(player_id):
    """Normalise a player id: digit strings -> int, other values as-is.

    Returns None for None/bool/blank-string ids (never a valid player).
    """
    if player_id is None or isinstance(player_id, bool):
        return None
    if isinstance(player_id, int):
        return player_id
    if isinstance(player_id, str):
        s = player_id.strip()
        if not s:
            return None
        body = s[1:] if s[:1] in "+-" else s
        if body.isdigit():
            return int(s)
        return s
    return player_id


def _clean_name(name):
    s = "" if name is None else str(name).strip()
    return s or "بازیکن"


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


# ----------------------------------------------------------------------
# 1) Tic-tac-toe — دوز
# ----------------------------------------------------------------------

_WIN_LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),   # rows
    (0, 3, 6), (1, 4, 7), (2, 5, 8),   # columns
    (0, 4, 8), (2, 4, 6),              # diagonals
)

_SYMBOL_EMOJI = {"X": "❌", "O": "⭕"}
# Edit 54 (Ali): empty دوز cells show NOTHING (no emoji).  Telegram
# rejects a truly empty button text, so the label is one BRAILLE
# BLANK (U+2800): a real, non-empty string that renders blank.
EMPTY_CELL_LABEL = "\u2800"
_EMPTY_LABEL = EMPTY_CELL_LABEL


class TicTacToe:
    """One دوز game. Host is ❌ (X) and moves first; guest is ⭕ (O).

    Attributes:
        board:    list of 9 cells, each "", "X" or "O" (row-major).
        turn:     "X" or "O" — whose move it is. Once finished it stays
                  on the player who made the last move.
        winner:   None while playing, else "X", "O" or "draw".
        finished: True once somebody won or the board filled up.
        players:  {"X": {"id":…, "name":…}, "O": {…} or None}.
    """

    def __init__(self, host_id, host_name):
        host_id = _norm_id(host_id)
        if host_id is None:
            raise ValueError("host_id is required")
        self.players = {
            "X": {"id": host_id, "name": _clean_name(host_name)},
            "O": None,
        }
        self.board = [""] * 9
        self.turn = "X"
        self.winner = None
        self.finished = False
        self.cancelled = False

    # -- introspection -------------------------------------------------
    @property
    def host_id(self):
        return self.players["X"]["id"]

    @property
    def guest_id(self):
        guest = self.players["O"]
        return guest["id"] if guest else None

    @property
    def started(self):
        """True once the guest has joined (moves are accepted)."""
        return self.players["O"] is not None

    @property
    def move_count(self):
        return sum(1 for cell in self.board if cell)

    def symbol_of(self, player_id):
        """'X' / 'O' for a player in this game, else None."""
        pid = _norm_id(player_id)
        for symbol in ("X", "O"):
            player = self.players[symbol]
            if player is not None and player["id"] == pid:
                return symbol
        return None

    def is_player(self, player_id):
        return self.symbol_of(player_id) is not None

    def name_of(self, symbol):
        player = self.players.get(symbol)
        return player["name"] if player else ""

    def winning_line(self):
        """Tuple of the 3 winning cell indexes, or None."""
        for line in _WIN_LINES:
            a, b, c = line
            if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                return line
        return None

    # -- play ----------------------------------------------------------
    def join(self, player_id, name):
        """Seat the guest as ⭕. Returns (ok, reason)."""
        pid = _norm_id(player_id)
        if pid is None:
            return False, "بازیکن نامعتبره"
        if self.cancelled:
            return False, "این بازی لغو شده"
        if self.finished:
            return False, "این بازی تموم شده"
        if self.is_player(pid):
            return False, "تو خودت توی این بازی هستی"
        if self.players["O"] is not None:
            return False, "این بازی دو نفره‌ست و پر شده"
        self.players["O"] = {"id": pid, "name": _clean_name(name)}
        return True, ""

    def move(self, player_id, index):
        """Place the player's mark on cell ``index`` (0..8, row-major).

        Returns (ok, reason); on success the turn passes to the other
        player unless the move ended the game.
        """
        if self.cancelled:
            return False, "این بازی لغو شده"
        if self.finished:
            return False, "این بازی تموم شده"
        if not self.started:
            return False, "هنوز حریف نیومده"
        symbol = self.symbol_of(player_id)
        if symbol is None:
            return False, "تو توی این بازی نیستی"
        if not _is_int(index) or not 0 <= index <= 8:
            return False, "خونه نامعتبره"
        if symbol != self.turn:
            return False, "نوبت تو نیست"
        if self.board[index]:
            return False, "این خونه پره"

        self.board[index] = symbol
        line = self.winning_line()
        if line is not None:
            self.winner = symbol
            self.finished = True
        elif "" not in self.board:
            self.winner = "draw"
            self.finished = True
        else:
            self.turn = "O" if symbol == "X" else "X"
        return True, ""

    def cancel(self, player_id=None):
        """Cancel the game (either player, or the panel owner when
        ``player_id`` is None).  Returns (ok, reason).  A cancelled
        game accepts no joins/moves and its keyboard drops every
        action button (see :func:`ttt_keyboard`)."""
        if self.cancelled:
            return False, "این بازی قبلا لغو شده"
        if self.finished:
            return False, "این بازی تموم شده"
        if player_id is not None and not self.is_player(player_id):
            return False, "تو توی این بازی نیستی"
        self.cancelled = True
        return True, ""

    # -- rendering -----------------------------------------------------
    def board_labels(self):
        """9 button labels: ❌/⭕ taken, EMPTY_CELL_LABEL (blank) free."""
        return [_SYMBOL_EMOJI.get(cell, _EMPTY_LABEL) for cell in self.board]

    def status_text(self):
        """One Persian status line for the panel/message."""
        if self.cancelled:
            return "🚫 بازی لغو شد"
        if self.finished:
            if self.winner == "draw":
                return "🤝 بازی مساوی شد!"
            return "🏆 برنده: %s %s" % (
                _SYMBOL_EMOJI[self.winner], self.name_of(self.winner))
        if not self.started:
            return "⏳ در انتظار حریف... (%s %s)" % (
                _SYMBOL_EMOJI["X"], self.name_of("X"))
        return "نوبت %s %s" % (_SYMBOL_EMOJI[self.turn], self.name_of(self.turn))

    # -- serialisation -------------------------------------------------
    def to_dict(self):
        return {
            "type": "tic_tac_toe",
            "version": 1,
            "players": {
                symbol: (dict(player) if player else None)
                for symbol, player in self.players.items()
            },
            "board": list(self.board),
            "turn": self.turn,
            "winner": self.winner,
            "finished": self.finished,
            "cancelled": self.cancelled,
        }

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            raise ValueError("state must be a dict")
        players = d.get("players") or {}
        host = players.get("X") or {}
        game = cls(host.get("id"), host.get("name"))
        guest = players.get("O")
        if guest:
            game.players["O"] = {
                "id": _norm_id(guest.get("id")),
                "name": _clean_name(guest.get("name")),
            }
        board = list(d.get("board") or [])
        if len(board) != 9 or any(c not in ("", "X", "O") for c in board):
            raise ValueError("invalid board in state")
        game.board = board
        game.turn = d.get("turn") if d.get("turn") in ("X", "O") else "X"
        game.winner = d.get("winner") if d.get("winner") in ("X", "O", "draw") else None
        game.finished = bool(d.get("finished")) or game.winner is not None
        game.cancelled = bool(d.get("cancelled"))
        return game


# ----------------------------------------------------------------------
# 2) Dice-emoji matches — فوتبال / دارت / بسکتبال / بولینگ
# ----------------------------------------------------------------------

def _score_football(value):
    return 1 if value >= 3 else 0


def _score_dart(value):
    return value


def _score_basketball(value):
    return 1 if value >= 4 else 0


def _score_bowling(value):
    return value


GAMES = {
    "football": {
        "emoji": "⚽",
        "fa_name": "فوتبال",
        "max_value": 5,
        "score_of": _score_football,
    },
    "dart": {
        "emoji": "🎯",
        "fa_name": "دارت",
        "max_value": 6,
        "score_of": _score_dart,
    },
    "basketball": {
        "emoji": "🏀",
        "fa_name": "بسکتبال",
        "max_value": 5,
        "score_of": _score_basketball,
    },
    "bowling": {
        "emoji": "🎳",
        "fa_name": "بولینگ",
        "max_value": 6,
        "score_of": _score_bowling,
    },
}

# Accepted spellings for a game key: Persian name or the emoji itself.
GAME_ALIASES = {}
for _key, _spec in GAMES.items():
    GAME_ALIASES[_spec["fa_name"]] = _key
    GAME_ALIASES[_spec["emoji"]] = _key
del _key, _spec


def _norm_game_key(game_key):
    if isinstance(game_key, str):
        key = game_key.strip()
        if key in GAMES:
            return key
        if key in GAME_ALIASES:
            return GAME_ALIASES[key]
    raise ValueError("unknown game: %r" % (game_key,))


class DiceMatch:
    """A multi-round dice-emoji match between host and one guest.

    ``game_key`` is a key of :data:`GAMES` (Persian name / emoji also
    accepted). ``rounds`` is the fixed number of rounds (>= 1).

    Attributes:
        game_key, emoji, fa_name, max_value: from GAMES.
        rounds:        total rounds in the match.
        current_round: 1-based round in progress (stays == rounds once
                       finished).
        turn:          "host" / "guest" whose roll is next, or None
                       while waiting for a guest / after the finish.
        players:       {"host": {"id":…, "name":…}, "guest": {…}|None}.
        round_wins:    {"host": int, "guest": int}.
        total_score:   {"host": int, "guest": int} summed round scores.
        draws:         number of drawn rounds.
        current_rolls: {"host": value|None, "guest": value|None} for
                       the round in progress (reset each new round).
        history:       one dict per completed round:
                       {round, host_value, guest_value, host_score,
                        guest_score, winner} with winner in
                        "host"/"guest"/"draw".
        winner:        None while playing, else "host"/"guest"/"draw".
        finished:      True after the last round completed.
    """

    def __init__(self, game_key, rounds, host_id, host_name):
        self.game_key = _norm_game_key(game_key)
        spec = GAMES[self.game_key]
        self.emoji = spec["emoji"]
        self.fa_name = spec["fa_name"]
        self.max_value = spec["max_value"]
        if isinstance(rounds, str) and rounds.strip().isdigit():
            rounds = int(rounds.strip())
        if not _is_int(rounds) or rounds < 1:
            raise ValueError("rounds must be a positive int")
        self.rounds = rounds
        host_id = _norm_id(host_id)
        if host_id is None:
            raise ValueError("host_id is required")
        self.players = {
            "host": {"id": host_id, "name": _clean_name(host_name)},
            "guest": None,
        }
        self.current_round = 1
        self.turn = None            # set to "host" when the guest joins
        self.round_wins = {"host": 0, "guest": 0}
        self.total_score = {"host": 0, "guest": 0}
        self.draws = 0
        self.current_rolls = {"host": None, "guest": None}
        self.history = []
        self.winner = None
        self.finished = False
        self.cancelled = False

    # -- introspection -------------------------------------------------
    @property
    def host_id(self):
        return self.players["host"]["id"]

    @property
    def guest_id(self):
        guest = self.players["guest"]
        return guest["id"] if guest else None

    @property
    def started(self):
        return self.players["guest"] is not None

    @property
    def turn_player_id(self):
        if self.turn is None:
            return None
        return self.players[self.turn]["id"]

    @property
    def winner_id(self):
        if self.winner in ("host", "guest"):
            return self.players[self.winner]["id"]
        return None

    def role_of(self, player_id):
        """'host' / 'guest' for a player in this match, else None."""
        pid = _norm_id(player_id)
        for role in ("host", "guest"):
            player = self.players[role]
            if player is not None and player["id"] == pid:
                return role
        return None

    def is_player(self, player_id):
        return self.role_of(player_id) is not None

    def name_of(self, role):
        player = self.players.get(role)
        return player["name"] if player else ""

    def score_of(self, value):
        return GAMES[self.game_key]["score_of"](value)

    # -- play ----------------------------------------------------------
    def join(self, player_id, name):
        """Seat the guest; the host then rolls first. (ok, reason)."""
        pid = _norm_id(player_id)
        if pid is None:
            return False, "بازیکن نامعتبره"
        if self.cancelled:
            return False, "این بازی لغو شده"
        if self.finished:
            return False, "این بازی تموم شده"
        if self.is_player(pid):
            return False, "تو خودت توی این بازی هستی"
        if self.players["guest"] is not None:
            return False, "این بازی دو نفره‌ست و پر شده"
        self.players["guest"] = {"id": pid, "name": _clean_name(name)}
        self.turn = "host"
        return True, ""

    def roll(self, player_id, value):
        """Record ``player_id``'s dice ``value`` for the current round.

        Returns ``(ok, reason, round_result)``. ``round_result`` is None
        until both players have rolled; on the roll that completes a
        round it is that round's history dict plus ``finished`` and
        ``match_winner`` (None until the match ends).
        """
        if self.cancelled:
            return False, "این بازی لغو شده", None
        if self.finished:
            return False, "این بازی تموم شده", None
        if not self.started:
            return False, "هنوز حریف نیومده", None
        role = self.role_of(player_id)
        if role is None:
            return False, "تو توی این بازی نیستی", None
        if not _is_int(value) or not 1 <= value <= self.max_value:
            return False, "مقدار تاس نامعتبره", None
        if role != self.turn:
            return False, "نوبت تو نیست", None

        self.current_rolls[role] = value
        if role == "host":
            self.turn = "guest"
            return True, "", None

        # Guest rolled second -> the round is complete.
        host_value = self.current_rolls["host"]
        guest_value = self.current_rolls["guest"]
        host_score = self.score_of(host_value)
        guest_score = self.score_of(guest_value)
        if host_score > guest_score:
            round_winner = "host"
        elif guest_score > host_score:
            round_winner = "guest"
        else:
            round_winner = "draw"

        if round_winner == "draw":
            self.draws += 1
        else:
            self.round_wins[round_winner] += 1
        self.total_score["host"] += host_score
        self.total_score["guest"] += guest_score

        result = {
            "round": self.current_round,
            "host_value": host_value,
            "guest_value": guest_value,
            "host_score": host_score,
            "guest_score": guest_score,
            "winner": round_winner,
        }
        self.history.append(dict(result))
        self.current_rolls = {"host": None, "guest": None}

        if self.current_round >= self.rounds:
            self.finished = True
            self.turn = None
            self.winner = self._decide_winner()
        else:
            self.current_round += 1
            self.turn = "host"      # host opens every round

        result["finished"] = self.finished
        result["match_winner"] = self.winner
        return True, "", result

    def cancel(self, player_id=None):
        """Cancel the match (either player, or owner when None).
        (ok, reason).  Cancelled matches accept no join/roll and
        :func:`dice_keyboard` returns no buttons for them."""
        if self.cancelled:
            return False, "این بازی قبلا لغو شده"
        if self.finished:
            return False, "این بازی تموم شده"
        if player_id is not None and not self.is_player(player_id):
            return False, "تو توی این بازی نیستی"
        self.cancelled = True
        self.turn = None
        return True, ""

    def _decide_winner(self):
        if self.round_wins["host"] != self.round_wins["guest"]:
            return "host" if self.round_wins["host"] > self.round_wins["guest"] else "guest"
        if self.total_score["host"] != self.total_score["guest"]:
            return "host" if self.total_score["host"] > self.total_score["guest"] else "guest"
        return "draw"

    # -- rendering -----------------------------------------------------
    def _score_line(self):
        return "راندها: %s %d - %d %s | مجموع امتیاز: %d - %d" % (
            self.name_of("host"), self.round_wins["host"],
            self.round_wins["guest"], self.name_of("guest"),
            self.total_score["host"], self.total_score["guest"])

    def status_text(self):
        """Persian status: waiting / round+turn+score / final winner."""
        head = "%s %s" % (self.emoji, self.fa_name)
        if self.cancelled:
            return "%s — 🚫 بازی لغو شد" % head
        if self.finished:
            if self.winner == "draw":
                first = "%s — 🤝 بازی مساوی شد!" % head
            else:
                first = "%s — 🏆 برنده: %s" % (head, self.name_of(self.winner))
            return first + "\n" + self._score_line()
        if not self.started:
            return "%s — ⏳ در انتظار حریف... (%s)" % (head, self.name_of("host"))
        return "%s — راند %d از %d\nنوبت: %s\n%s" % (
            head, self.current_round, self.rounds,
            self.name_of(self.turn), self._score_line())

    # -- serialisation -------------------------------------------------
    def to_dict(self):
        return {
            "type": "dice_match",
            "version": 1,
            "game_key": self.game_key,
            "rounds": self.rounds,
            "players": {
                role: (dict(player) if player else None)
                for role, player in self.players.items()
            },
            "current_round": self.current_round,
            "turn": self.turn,
            "round_wins": dict(self.round_wins),
            "total_score": dict(self.total_score),
            "draws": self.draws,
            "current_rolls": dict(self.current_rolls),
            "history": [dict(h) for h in self.history],
            "winner": self.winner,
            "finished": self.finished,
            "cancelled": self.cancelled,
        }

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            raise ValueError("state must be a dict")
        players = d.get("players") or {}
        host = players.get("host") or {}
        match = cls(d.get("game_key"), d.get("rounds"),
                    host.get("id"), host.get("name"))
        guest = players.get("guest")
        if guest:
            match.players["guest"] = {
                "id": _norm_id(guest.get("id")),
                "name": _clean_name(guest.get("name")),
            }
        match.current_round = d.get("current_round") or 1
        match.turn = d.get("turn") if d.get("turn") in ("host", "guest") else None
        for attr in ("round_wins", "total_score"):
            saved = d.get(attr) or {}
            setattr(match, attr, {
                "host": int(saved.get("host") or 0),
                "guest": int(saved.get("guest") or 0),
            })
        match.draws = int(d.get("draws") or 0)
        rolls = d.get("current_rolls") or {}
        match.current_rolls = {
            "host": rolls.get("host"),
            "guest": rolls.get("guest"),
        }
        match.history = [dict(h) for h in (d.get("history") or [])]
        match.winner = d.get("winner") if d.get("winner") in ("host", "guest", "draw") else None
        match.finished = bool(d.get("finished")) or match.winner is not None
        match.cancelled = bool(d.get("cancelled"))
        if match.finished or match.cancelled:
            match.turn = None
        return match


# ----------------------------------------------------------------------
# 3) Message building — keyboards/text the helper edits in (Edit 54)
# ----------------------------------------------------------------------
# Button dicts are Bot-API inline-keyboard shape
# {"text", "callback_data", "style"?} — the same shape helper.py's
# btn() and main.py's _ttt_keyboard already produce.
#
# Ali's general rule (Edit 54): a join/confirm/cancel button is
# REMOVED as soon as its action is done — it must never linger or
# come back on a later edit.  (Root cause of the dice join button
# reappearing: main.py _game_roll_tick rebuilt
# ``[] if match.finished else [join]`` on every roll edit, so the
# پیوستن button returned after the guest had already joined.
# dice_keyboard() below is the single source of truth instead.)

def remove_buttons(keyboard, *callback_prefixes):
    """Copy of ``keyboard`` without buttons whose callback_data
    starts with any of ``callback_prefixes``; empty rows dropped.
    The general «action done -> its button disappears» helper for
    join/confirm/cancel buttons anywhere in the panel."""
    prefixes = tuple(str(p) for p in callback_prefixes if p)
    rows = []
    for row in keyboard or []:
        kept = [dict(btn) for btn in row or []
                if not str(btn.get("callback_data") or "")
                .startswith(prefixes)] if prefixes else \
            [dict(btn) for btn in row or []]
        if kept:
            rows.append(kept)
    return rows


def ttt_keyboard(game, token, back_callback="hm:games"):
    """دوز board keyboard (Edit 54, Ali's spec):

    - 9 glass cells, 3x3; empty cells are BLANK (EMPTY_CELL_LABEL,
      no emoji — Telegram rejects a truly empty button text);
    - ⭕ cells carry style "primary", ❌ cells style "danger",
      empty cells unstyled;
    - one «بازگشت» row BELOW the board, style "danger",
      callback ``back_callback`` (default "hm:games");
    - cell callbacks keep the Edit 53 shape "hg:move:<token>:<i>";
    - a CANCELLED game keeps the marks visible but its cells are
      inert (callback "hg:noop:<token>") — no action button of a
      finished/cancelled action stays tappable.  A finished game
      keeps cell callbacks (move() rejects them with a toast) so
      the final board renders identically; only بازگشت remains
      actionable either way.
    """
    labels = game.board_labels()
    rows = []
    for r in range(3):
        row = []
        for c in range(3):
            i = r * 3 + c
            btn = {"text": labels[i],
                   "callback_data": ("hg:noop:%s" % token
                                     if game.cancelled else
                                     "hg:move:%s:%d" % (token, i))}
            if game.board[i] == "O":
                btn["style"] = "primary"
            elif game.board[i] == "X":
                btn["style"] = "danger"
            row.append(btn)
        rows.append(row)
    rows.append([{"text": "بازگشت", "callback_data": back_callback,
                  "style": "danger"}])
    return rows


def ttt_message(game, token, back_callback="hm:games"):
    """(text, keyboard) for the دوز board message."""
    return ("<b>❌⭕ دوز</b>\n" + game.status_text(),
            ttt_keyboard(game, token, back_callback=back_callback))


def dice_keyboard(match, token):
    """Dice-match keyboard: the «🎮 پیوستن به بازی» join button
    (style primary, callback "hg2:join:<token>") ONLY while the
    match is still waiting for its guest.  Once the guest joined —
    and after cancel/finish — there are NO buttons at all, on
    every later edit too (Ali's rule)."""
    if match.started or match.finished or match.cancelled:
        return []
    return [[{"text": "🎮 پیوستن به بازی",
              "callback_data": "hg2:join:" + str(token),
              "style": "primary"}]]


def dice_message(match, token):
    """(text, keyboard) for a dice match in any state.

    Waiting: invite line + join button.  Playing/finished/
    cancelled: status only, keyboard [] (join button gone)."""
    spec = GAMES[match.game_key]
    if not match.started and not match.finished \
            and not match.cancelled:
        text = ("<b>%s %s — %d دست</b>\n%s\n\n"
                "بازیکن دوم روی «پیوستن» بزنه، بعد هر بازیکن به "
                "نوبت ایموجی %s رو روی همین پیام ریپلای کنه."
                % (spec["emoji"], spec["fa_name"], match.rounds,
                   match.status_text(), spec["emoji"]))
    else:
        text = ("<b>%s %s — %d دست</b>\n%s"
                % (spec["emoji"], spec["fa_name"], match.rounds,
                   match.status_text()))
    return text, dice_keyboard(match, token)
