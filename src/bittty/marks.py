"""Marks: places a shell (or any program) marks in its output, kept on the row they were made on.

FinalTerm's OSC 133 began it, the semantic-prompts spec (Per Bothner's) extends it, and VS Code's
OSC 633, iTerm2's SetMark and ConEmu's OSC 9 ; 12 say the same things. systemd's OSC 3008 marks
where each context starts and ends: the shell, a command, run0's root, a container (see
bittty.devices.contexts). A shell marks where each
command's prompt begins, where the user's input begins, where its output begins and where it
ends, with the exit status. A terminal then can jump between prompts, select a command's output,
fold it, or say which commands failed. Video keeps each mark on its row, at its column, so it
moves with the row, reflows with its cell and goes with the row into scrollback.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Mark:
    """One mark. Its kind is what it marks the start of: a prompt (OSC 133 A, N, P; ConEmu's 9;12),
    the input (B, I), the output (C); or the end of a command (D), the command line (VS Code's E),
    or a bookmark, a place to come back to (SetMark); or a context and a context's end (OSC 3008),
    whose options begin with its id. Its options are as sent, by name (aid, k, cl, err, ...); a bare
    one has the value "".

    A begins a new command and N may first end one of the same aid; I's input ends with its line.
    Those distinctions are not kept: both are prompt, both are input.
    """

    kind: str
    options: tuple[tuple[str, str], ...] = ()
    status: str | None = None  # end: the exit status as sent, None when none was (no command ran)
    command: str = ""  # output or command: the command line, when the shell said

    def option(self, name: str, default: str = "") -> str:
        """The named option's value, the last given."""
        return next((value for key, value in reversed(self.options) if key == name), default)

    @property
    def failed(self) -> bool | None:
        """An end: whether its command failed, None when unknown.

        The spec: err= wins, any value but an empty one a failure (it need not be a number); then
        OSC 3008's exit=, any but success; otherwise an exit status that is not 0.
        """
        if any(key == "err" for key, _ in self.options):
            return self.option("err") != ""
        if any(key == "exit" for key, _ in self.options):
            return self.option("exit") != "success"
        return None if self.status is None else self.status != "0"
