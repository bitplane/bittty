"""Constants shared across the emulator: control characters, line attributes, erase modes, limits."""

from importlib.metadata import PackageNotFoundError, version

# The installed package's version: XTVERSION reports it, and bittty.__version__ is it.
try:
    VERSION = version("bittty")
except PackageNotFoundError:
    VERSION = "unknown"

# --- C0 Control Characters ---
ENQ = "\x05"  # Enquiry (triggers answerback)
BEL = "\x07"  # Bell
BS = "\x08"  # Backspace
HT = "\x09"  # Horizontal Tab
LF = "\x0a"  # Line Feed
VT = "\x0b"  # Vertical Tab
FF = "\x0c"  # Form Feed
CR = "\x0d"  # Carriage Return
SO = "\x0e"  # Shift Out (activate G1)
SI = "\x0f"  # Shift In (activate G0)
ESC = "\x1b"  # Escape
DEL = "\x7f"  # Delete

# --- Line attributes (DECDHL / DECDWL / DECSWL) ---
LINE_SINGLE = "single"  # DECSWL — normal single-width, single-height
LINE_DOUBLE_WIDTH = "double_width"  # DECDWL
LINE_DOUBLE_TOP = "double_top"  # DECDHL top half
LINE_DOUBLE_BOTTOM = "double_bottom"  # DECDHL bottom half

# --- Erase Modes (for ED and EL) ---
ERASE_FROM_CURSOR_TO_END = 0
ERASE_FROM_START_TO_CURSOR = 1
ERASE_ALL = 2
ERASE_SAVED_LINES = 3  # xterm: the scrollback, not the screen

# --- Mouse Button Modifiers ---
MOUSE_MOD_SHIFT = 4
MOUSE_MOD_META = 8
MOUSE_MOD_CTRL = 16

# --- Mouse Buttons (the chrome reports these to input_mouse) ---
MOUSE_BUTTON_LEFT = 0
MOUSE_BUTTON_MIDDLE = 1
MOUSE_BUTTON_RIGHT = 2
MOUSE_BUTTON_WHEEL_UP = 64
MOUSE_BUTTON_WHEEL_DOWN = 65
MOUSE_BUTTON_MOVEMENT = 35

# --- Keyboard Modifier Codes (for CSI sequences) ---
KEY_MOD_NONE = 1
KEY_MOD_SHIFT = 2
KEY_MOD_ALT = 3
KEY_MOD_SHIFT_ALT = 4
KEY_MOD_CTRL = 5
KEY_MOD_SHIFT_CTRL = 6
KEY_MOD_ALT_CTRL = 7
KEY_MOD_SHIFT_ALT_CTRL = 8
KEY_MOD_META = 9
KEY_MOD_SHIFT_META = 10
KEY_MOD_ALT_META = 11
KEY_MOD_SHIFT_ALT_META = 12
KEY_MOD_CTRL_META = 13
KEY_MOD_SHIFT_CTRL_META = 14
KEY_MOD_ALT_CTRL_META = 15
KEY_MOD_SHIFT_ALT_CTRL_META = 16

# --- PTY and System Constants ---
DEFAULT_TERMINAL_WIDTH = 80
DEFAULT_TERMINAL_HEIGHT = 24

# Ceiling on a *host-requested* resize (XTWINOPS 8, DECSLPP). No spec states a
# maximum, so this is a practical one: far beyond any real terminal, and small
# enough that `CSI 8;99999;99999 t` from a hostile child allocates a bounded
# grid instead of the host process's entire address space. Resizes reported by
# the chrome are physical facts and are not subject to it.
MAX_HOST_COLUMNS = 1000
MAX_HOST_ROWS = 1000
DEFAULT_PTY_BUFFER_SIZE = 4096
PTY_POLL_INTERVAL = 0.1
