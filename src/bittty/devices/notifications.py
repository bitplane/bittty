"""Desktop notifications and progress: what the child asks the desktop to show.

iTerm2's OSC 9 (a title) and rxvt's OSC 777 ; notify (a title and body) each show one at once.
kitty's OSC 99 is a protocol, read here as kitty's notifications.py reads it: a notification comes
in chunks (d=0 until its last) of its title, body, buttons and icon, each plain text or base64
(e=1), with metadata keys for its id, urgency, actions and the rest; the child can close one by
id, ask which are still open, and ask what the protocol does. When the user activates or closes
one, the chrome hands it back (DisplayPort.notification_activated, notification_closed) and this
answers the child, if it asked. ConEmu's OSC 9 ; 4 reports a task's progress, kept as kitty's
progress.py keeps it.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from ..base64_stream import Base64Stream
from ..options import KITTY_NOTIFICATIONS, VTE_TERMPROPS
from ..present import Notification, NotificationClosed, ProgressChanged
from .base import Device

if TYPE_CHECKING:
    from ..operations import Operation
    from .board import Board

_NOT_ID = re.compile(r"[^a-zA-Z0-9\-_+.]+")  # kitty keeps only these in an id it sends back
_CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_TEXT, _BUTTON, _BUTTONS = 1024, 256, 8  # kitty's limits: characters of a title or body, of a button, and buttons
_DATA = 4 * 1024 * 1024  # bytes of one payload
_ICONS = 16 * 1024 * 1024  # bytes of icons kept by their keys (g=), the least recently used going first
_OPEN = 128  # notifications kept as open, the oldest forgotten first
_ST = "\x1b\\"
# What kitty's query answers: the protocol, which this reads whole; and the standard sound names.
_PROTOCOL = "a=focus,report:o=always,unfocused,invisible:u=0,1,2:p=title,body,?,close,icon,alive,buttons"
_SOUNDS = "system,silent,error,info,question,warn,warning"
_OCCASIONS = ("always", "unfocused", "invisible")
_NAMES = {"f": "application", "s": "sound", "n": "icon_names", "t": "types"}  # the keys whose values are base64
# ConEmu's progress states, by number (kitty's ProgressState).
_PROGRESS = ("none", "normal", "error", "indeterminate", "paused")


def _id(text: str) -> str:
    return _NOT_ID.sub("", text)[:512]


def _decoded(text: str) -> str:
    return base64.b64decode(text).decode("utf-8")


class _Payload:
    """One kind of payload as its chunks arrive: plain text, or base64 decoded as it comes."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.data = bytearray()
        self.stream: Base64Stream | None = None

    def put(self, text: str, encoded: bool) -> None:
        if encoded:
            self.stream = self.stream or Base64Stream(_DATA)
            self.stream.put(text)
        else:
            self._flush()
            self.data += text.encode()[: _DATA - len(self.data)]

    def _flush(self) -> None:
        if self.stream is not None:
            self.data += self.stream.contents() or b""
            self.stream = None

    def contents(self) -> bytes:
        self._flush()
        return bytes(self.data)


@dataclass
class _Draft:
    """A notification arriving in chunks: its fields so far, and the payload still coming."""

    id: str = ""
    fields: dict = field(default_factory=dict)
    title: str = ""
    body: str = ""
    buttons: tuple[str, ...] = ()
    icon: bytes = b""
    icon_key: str = ""
    payload: _Payload | None = None

    def put(self, kind: str, text: str, encoded: bool) -> None:
        if self.payload is not None and self.payload.kind != kind:
            self.commit()
        self.payload = self.payload or _Payload(kind)
        self.payload.put(text, encoded)

    def commit(self) -> None:
        """The payload arrived: add it to what it is."""
        payload, self.payload = self.payload, None
        if payload is None:
            return
        data = payload.contents()
        if payload.kind == "icon":
            self.icon = data
            return
        text = data.decode("utf-8", "replace")
        if payload.kind == "title":
            self.title = (self.title + text)[:_TEXT]
        elif payload.kind == "body":
            self.body = (self.body + text)[:_TEXT]
        elif payload.kind == "buttons":
            self.buttons = (*self.buttons, *(button[:_BUTTON] for button in text.split(" ") if button))[:_BUTTONS]


class NotificationDevice(Device):
    """Shows the child's notifications and progress, and answers kitty's protocol for them."""

    def __init__(self, board: Board) -> None:
        self.board = board
        self.draft: _Draft | None = None  # a kitty notification still arriving
        self.open: dict[str, Notification] = {}  # kitty: the identified notifications not yet closed
        self.icons: dict[str, bytes] = {}  # kitty: icon data by its key (g=), the least recently used first
        self.progress = ("none", 0)
        self.handlers = {
            "OSC_NOTIFY": lambda op: self.show(Notification(*op.args)),
        }
        if VTE_TERMPROPS not in board.model.provides:  # VTE's progress is two of its termprops
            self.handlers["CONEMU_PROGRESS"] = lambda op: self.conemu_progress(*op.args)
        if KITTY_NOTIFICATIONS in board.model.provides:
            self.handlers["OSC_KITTY_NOTIFY"] = self.kitty

    def reset(self, hard: bool = True) -> None:
        """RIS forgets a notification half sent."""
        if hard:
            self.draft = None

    def show(self, notification: Notification) -> None:
        """Hand a notification to the chrome; one with nothing to say is not shown."""
        title, body = (_CONTROLS.sub("", text) for text in (notification.title, notification.body))
        if not title:
            title, body = body, ""
        if not title:
            return
        notification = replace(notification, title=title, body=body)
        self.board.present(notification)
        if notification.id:
            self.open.pop(notification.id, None)
            self.open[notification.id] = notification
            while len(self.open) > _OPEN:
                del self.open[next(iter(self.open))]
        if notification.reports_close and not self.board.caps.notification_closes:
            self._reply(f"i={notification.id or '0'}:p=close;untracked")  # kitty: the desktop cannot tell

    # --- kitty's OSC 99 --- #

    def kitty(self, operation: Operation) -> None:
        """OSC 99 ; metadata ; payload."""
        metadata, _, payload = operation.args[0].partition(";")
        draft, self.draft = self.draft, None  # kitty drops a draft that this does not go on with
        parsed = self._metadata(metadata)
        if parsed is None:
            return
        given, kind, encoded, done = parsed
        ident = given.get("id", "")
        if kind == "?":
            closes = ":c=1" if self.board.caps.notification_closes else ""
            self._reply(f"i={ident or '0'}:p=?;{_PROTOCOL}{closes}:w=1:s={_SOUNDS}")
        elif kind == "alive":
            if ident:
                self._reply(f"i={ident}:p=alive;{','.join(self.open)}")
        elif kind == "close":
            if self.open.pop(ident, None) is not None:
                self.board.present(NotificationClosed(ident))
        else:
            if draft is None or draft.id != ident:
                draft = _Draft(ident)
            self._apply(draft, given)
            if kind in ("title", "body", "buttons", "icon"):
                draft.put(kind, payload, encoded)
            if done:
                self._finish(draft)
            else:
                self.draft = draft

    def _metadata(self, metadata: str) -> tuple[dict, str, bool, bool] | None:
        """The keys given, the payload's kind, whether it is base64, whether the notification is done.

        None for metadata kitty cannot read: a part with no =. Unknown keys and values are ignored.
        """
        given: dict = {}
        kind, encoded, done = "title", False, True
        try:
            for part in filter(None, metadata.split(":")):
                key, value = part.split("=", 1)
                if key == "p":
                    kind = value
                elif key == "e":
                    encoded = value == "1"
                elif key == "d":
                    done = value != "0"
                elif key == "i":
                    given["id"] = _id(value)
                elif key == "a":
                    given.setdefault("actions", []).extend(value.split(","))
                elif key == "o" and value in _OCCASIONS:
                    given["occasion"] = value
                elif key == "u" and value in ("0", "1", "2"):
                    given["urgency"] = int(value)
                elif key == "c":
                    given["reports_close"] = value != "0"
                elif key == "g":
                    given["icon_key"] = _id(value)
                elif key == "w" and value.lstrip("-").isdigit():
                    given["expires"] = max(-1, int(value))
                elif key in ("n", "t"):
                    given.setdefault(_NAMES[key], []).append(_decoded(value))
                elif key in ("f", "s"):
                    given[_NAMES[key]] = _decoded(value)
        except (ValueError, binascii.Error, UnicodeDecodeError):
            return None
        return given, kind, encoded, done

    def _apply(self, draft: _Draft, given: dict) -> None:
        """A chunk's metadata on the draft: a key given again replaces, an icon name or type adds."""
        fields = draft.fields
        actions = set(fields.get("actions", {"focus"}))
        for action in given.get("actions", ()):
            name = action.lstrip("+-")
            if name in ("focus", "report"):
                (actions.discard if action.startswith("-") else actions.add)(name)
        fields["actions"] = frozenset(actions)
        for key in ("occasion", "urgency", "reports_close", "expires", "application", "sound"):
            if key in given:
                fields[key] = given[key]
        for key in ("icon_names", "types"):
            fields[key] = (*fields.get(key, ()), *given.get(key, ()))
        draft.icon_key = given.get("icon_key", draft.icon_key)

    def _finish(self, draft: _Draft) -> None:
        draft.commit()
        icon = draft.icon
        if draft.icon_key:
            if icon:
                self.icons.pop(draft.icon_key, None)
                self.icons[draft.icon_key] = icon
                while sum(map(len, self.icons.values())) > _ICONS:
                    del self.icons[next(iter(self.icons))]
            elif draft.icon_key in self.icons:
                icon = self.icons[draft.icon_key] = self.icons.pop(draft.icon_key)
        self.show(Notification(draft.title, draft.body, draft.id, buttons=draft.buttons, icon=icon, **draft.fields))

    def activated(self, notification: Notification, button: int = 0) -> None:
        """The user activated a notification, or its button (from 1): reported if it asked."""
        if "report" in notification.actions:
            self._reply(f"i={notification.id or '0'};{button or ''}")

    def closed(self, notification: Notification) -> None:
        """A notification closed: reported if it asked."""
        if notification.id and self.open.get(notification.id) == notification:
            del self.open[notification.id]
        if notification.reports_close:
            self._reply(f"i={notification.id or '0'}:p=close;")

    def _reply(self, text: str) -> None:
        self.board.reply(f"\x1b]99;{text}{_ST}")

    # --- ConEmu's progress --- #

    def conemu_progress(self, *fields: str) -> None:
        """OSC 9 ; 4 ; state ; percent: kitty ignores one whose fields are not all numbers."""
        if fields and all(field.isascii() and field.isdigit() for field in fields):
            self.update_progress(*map(int, fields[:2]))

    def update_progress(self, state: int, percent: int = -1) -> None:
        """OSC 9 ; 4 ; state ; percent, as kitty's progress.py keeps it: error and indeterminate
        have no percent, and paused keeps the one it had unless given another."""
        if not 0 <= state < len(_PROGRESS):
            return
        name = _PROGRESS[state]
        if name == "normal" or (name == "paused" and percent > -1):
            percent = max(0, min(percent, 100))
        elif name == "paused":
            percent = self.progress[1]
        else:
            percent = 0
        self.progress = (name, percent)
        self.board.present(ProgressChanged(name, percent))
